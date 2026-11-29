import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform

from app.db.database import db
from app.services.aws_service import aws_service
from app.services.vegetation_index_service import classify_vegetation_health


class SatelliteDataService:
    """
    Sentinel-2 Satellite Data Provider via Copernicus Data Space Ecosystem (CDSE).
    - Uses OAuth2 client_credentials (COPERNICUS_CLIENT_ID / COPERNICUS_CLIENT_SECRET)
      and Sentinel Hub Statistical API (https://sh.dataspace.copernicus.eu/api/v1/statistics).
    - Caches observations in DynamoDB (fai-tce-team06-satellite-obs) + local JSON cache.
    - Never fabricates NDVI/NDMI values when credentials or clear imagery are unavailable.
    """

    TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    STATS_URL = "https://sh.dataspace.copernicus.eu/api/v1/statistics"

    def __init__(self):
        self.table_name = os.getenv("DYNAMODB_SATELLITE_TABLE", "fai-tce-team06-satellite-obs")
        self.cache_file = Path(__file__).resolve().parent.parent.parent / "cache" / "satellite_observations.json"
        self._cache: Dict[str, List[Dict[str, Any]]] = {}
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._load_cache()

    def _load_cache(self):
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    self._cache = json.load(f)
            except Exception as e:
                print(f"[WARN] Failed loading satellite cache: {e}")

    def _save_cache(self):
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving satellite cache: {e}")

    @staticmethod
    def is_configured() -> bool:
        return bool(os.getenv("COPERNICUS_CLIENT_ID", "").strip() and os.getenv("COPERNICUS_CLIENT_SECRET", "").strip())

    def _get_access_token(self) -> Optional[str]:
        if not self.is_configured():
            return None
        if self._token and time.time() < self._token_expires_at - 30:
            return self._token
        try:
            resp = requests.post(
                self.TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": os.getenv("COPERNICUS_CLIENT_ID", "").strip(),
                    "client_secret": os.getenv("COPERNICUS_CLIENT_SECRET", "").strip(),
                },
                timeout=10.0,
            )
            if resp.status_code == 200:
                d = resp.json()
                self._token = d.get("access_token")
                self._token_expires_at = time.time() + int(d.get("expires_in", 300))
                return self._token
        except Exception as e:
            print(f"[WARN] Copernicus OAuth2 error: {e}")
        return None

    @staticmethod
    def _parcel_projected_area_sqm(parcel: Any) -> Optional[float]:
        if not parcel or not getattr(parcel, "boundary_geojson", None):
            return None
        try:
            geom = shape(parcel.boundary_geojson.get("geometry", parcel.boundary_geojson))
            epsg = "EPSG:32644" if parcel.longitude >= 78.0 else "EPSG:32643"
            tr = Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
            return round(float(shapely_transform(tr.transform, geom).area), 2)
        except Exception:
            return None

    @staticmethod
    def _parcel_geometry_wgs84(parcel: Any) -> Dict[str, Any]:
        if getattr(parcel, "boundary_geojson", None):
            return parcel.boundary_geojson.get("geometry", parcel.boundary_geojson)
        # Small 30m x 30m square around centroid in UTM projected back to WGS84
        epsg = "EPSG:32644" if parcel.longitude >= 78.0 else "EPSG:32643"
        to_utm = Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
        to_wgs = Transformer.from_crs(epsg, "EPSG:4326", always_xy=True)
        pt = shapely_transform(to_utm.transform, Point(parcel.longitude, parcel.latitude))
        box_wgs = shapely_transform(to_wgs.transform, pt.buffer(15.0, cap_style=3))
        return json.loads(json.dumps(box_wgs.__geo_interface__))

    def _put_dynamodb_obs(self, parcel_id: str, obs: Dict[str, Any]):
        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.table_name)
                table.put_item(Item=json.loads(json.dumps({"pk": parcel_id, "sk": obs["observation_date"], **obs}, default=str)))
            except Exception as e:
                print(f"[WARN] DynamoDB satellite obs write skipped: {e}")

    def fetch_parcel_observations(
        self,
        parcel_id: str,
        days_back: int = 30,
        max_cloud_pct: float = 40.0,
    ) -> Dict[str, Any]:
        db.load_data()
        parcel = db.get_parcel(parcel_id)
        if not parcel:
            return {
                "status": "not_found",
                "parcel_id": parcel_id,
                "message": f"Parcel '{parcel_id}' not found in FarmWise database.",
                "observations": [],
            }

        area_sqm = self._parcel_projected_area_sqm(parcel)
        cached_list = self._cache.get(str(parcel_id), [])

        if not self.is_configured():
            if cached_list:
                return {
                    "status": "cached",
                    "parcel_id": str(parcel_id),
                    "survey_number": parcel.survey_number,
                    "village": parcel.village_name,
                    "district": parcel.district,
                    "crop_name": parcel.recorded_crop,
                    "parcel_area_sqm": area_sqm,
                    "source": "Copernicus Sentinel-2 L2A (Cached)",
                    "data_freshness": "cached",
                    "observations": cached_list,
                }
            return {
                "status": "unavailable",
                "parcel_id": str(parcel_id),
                "survey_number": parcel.survey_number,
                "village": parcel.village_name,
                "district": parcel.district,
                "crop_name": parcel.recorded_crop,
                "parcel_area_sqm": area_sqm,
                "source": "Copernicus Data Space Ecosystem (Sentinel-2 L2A)",
                "data_freshness": "unavailable",
                "requires_configuration": True,
                "message": "Satellite data currently unavailable. Configure COPERNICUS_CLIENT_ID and COPERNICUS_CLIENT_SECRET to retrieve live Sentinel-2 observations.",
                "observations": [],
            }

        token = self._get_access_token()
        if not token:
            return {
                "status": "unavailable",
                "parcel_id": str(parcel_id),
                "survey_number": parcel.survey_number,
                "village": parcel.village_name,
                "district": parcel.district,
                "crop_name": parcel.recorded_crop,
                "parcel_area_sqm": area_sqm,
                "source": "Copernicus Data Space Ecosystem (Sentinel-2 L2A)",
                "data_freshness": "unavailable",
                "message": "Copernicus authentication failed; satellite data currently unavailable.",
                "observations": cached_list,
            }

        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(days=max(7, min(180, days_back)))
        geom = self._parcel_geometry_wgs84(parcel)

        evalscript = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["B04", "B08", "B11", "SCL", "dataMask"] }],
    output: [
      { id: "ndvi", bands: 1 },
      { id: "ndmi", bands: 1 },
      { id: "dataMask", bands: 1 }
    ]
  };
}
function evaluatePixel(samples) {
  let invalidSCL = [0, 1, 3, 8, 9, 10, 11];
  let valid = samples.dataMask === 1 && !invalidSCL.includes(samples.SCL);
  let ndvi = (samples.B08 + samples.B04) !== 0 ? (samples.B08 - samples.B04) / (samples.B08 + samples.B04) : 0;
  let ndmi = (samples.B08 + samples.B11) !== 0 ? (samples.B08 - samples.B11) / (samples.B08 + samples.B11) : 0;
  return {
    ndvi: [ndvi],
    ndmi: [ndmi],
    dataMask: [valid ? 1 : 0]
  };
}"""

        payload = {
            "input": {
                "bounds": {"geometry": geom},
                "data": [{"type": "sentinel-2-l2a", "dataFilter": {"maxCloudCoverage": int(max_cloud_pct)}}]
            },
            "aggregation": {
                "timeRange": {"from": start_dt.strftime("%Y-%m-%dT00:00:00Z"), "to": end_dt.strftime("%Y-%m-%dT23:59:59Z")},
                "aggregationInterval": {"of": "P5D"},
                "evalscript": evalscript,
            },
        }

        # Exponential backoff retry for rate limits / transient errors
        raw_stats = None
        for attempt in range(3):
            try:
                resp = requests.post(
                    self.STATS_URL,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=15.0,
                )
                if resp.status_code == 200:
                    raw_stats = resp.json()
                    break
                if resp.status_code in (429, 502, 503):
                    time.sleep(2 ** attempt)
            except Exception as e:
                print(f"[WARN] Copernicus Statistical API attempt {attempt+1} error: {e}")
                time.sleep(1.0)

        if not raw_stats or not raw_stats.get("data"):
            return {
                "status": "cached" if cached_list else "unavailable",
                "parcel_id": str(parcel_id),
                "survey_number": parcel.survey_number,
                "village": parcel.village_name,
                "district": parcel.district,
                "crop_name": parcel.recorded_crop,
                "parcel_area_sqm": area_sqm,
                "source": "Copernicus Sentinel-2 L2A",
                "data_freshness": "cached" if cached_list else "unavailable",
                "message": "Insufficient clear satellite observations in the requested window.",
                "observations": cached_list,
            }

        observations: List[Dict[str, Any]] = []
        for interval in raw_stats.get("data", []):
            obs_date = interval.get("interval", {}).get("from", "")[:10]
            outputs = interval.get("outputs", {})
            ndvi_b = outputs.get("ndvi", {}).get("bands", {}).get("B0", {}).get("stats", {})
            ndmi_b = outputs.get("ndmi", {}).get("bands", {}).get("B0", {}).get("stats", {})
            mean_ndvi = ndvi_b.get("mean")
            if mean_ndvi is None:
                continue
            sample_count = ndvi_b.get("sampleCount", 0)
            no_data = ndvi_b.get("noDataCount", 0)
            cloud_est = round((no_data / sample_count * 100.0), 2) if sample_count else 0.0
            health = classify_vegetation_health(mean_ndvi, parcel.recorded_crop, cloud_est, max_cloud_pct)
            obs = {
                "observation_date": obs_date,
                "mean_ndvi": round(float(mean_ndvi), 4),
                "min_ndvi": round(float(ndvi_b.get("min", mean_ndvi)), 4),
                "max_ndvi": round(float(ndvi_b.get("max", mean_ndvi)), 4),
                "mean_ndmi": round(float(ndmi_b.get("mean", 0.0)), 4) if ndmi_b.get("mean") is not None else None,
                "valid_pixel_count": max(0, int(sample_count - no_data)),
                "cloud_coverage_pct": cloud_est,
                "health_classification": health["classification"],
                "processing_date": datetime.now(timezone.utc).isoformat(),
                "source": "Copernicus Sentinel-2 L2A",
            }
            observations.append(obs)
            self._put_dynamodb_obs(str(parcel_id), obs)

        observations.sort(key=lambda x: x["observation_date"], reverse=True)
        if observations:
            self._cache[str(parcel_id)] = observations
            self._save_cache()

        return {
            "status": "success" if observations else "unavailable",
            "parcel_id": str(parcel_id),
            "survey_number": parcel.survey_number,
            "village": parcel.village_name,
            "district": parcel.district,
            "crop_name": parcel.recorded_crop,
            "parcel_area_sqm": area_sqm,
            "source": "Copernicus Sentinel-2 L2A",
            "data_freshness": "live" if observations else "unavailable",
            "observations": observations,
        }


satellite_data_service = SatelliteDataService()
