import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import planetary_computer
import pystac_client
import rasterio
from pyproj import Transformer
from rasterio.mask import mask as rasterio_mask
from rasterio.warp import Resampling, reproject
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform

from app.db.database import db
from app.services.aws_service import aws_service
from app.services.vegetation_index_service import (
    classify_vegetation_health,
    compute_ndmi_stats,
    compute_ndvi_stats,
)


STAC_API_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
COLLECTION_NAME = "sentinel-2-l2a"


class PlanetaryComputerService:
    """
    Retrieves actual Sentinel-2 Level-2A imagery from Microsoft Planetary Computer
    public STAC API (no API key or Copernicus account required).
    Clips COGs to parcel polygons, aligns B11/SCL (20m) to B08 (10m),
    masks clouds via SCL, and caches results in DynamoDB + local JSON.
    """

    def __init__(self):
        self.table_name = os.getenv("DYNAMODB_SATELLITE_TABLE", "fai-tce-team06-satellite-obs")
        self.cache_file = Path(__file__).resolve().parent.parent.parent / "cache" / "planetary_computer_obs.json"
        self._cache: Dict[str, List[Dict[str, Any]]] = {}
        self._load_cache()

    def _load_cache(self):
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    self._cache = json.load(f)
            except Exception as e:
                print(f"[WARN] Failed loading Planetary Computer cache: {e}")

    def _save_cache(self):
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving Planetary Computer cache: {e}")

    def _put_dynamodb_obs(self, parcel_id: str, obs: Dict[str, Any]):
        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.table_name)
                table.put_item(
                    Item=json.loads(json.dumps({"pk": parcel_id, "sk": obs["observation_date"], **obs}, default=str))
                )
            except Exception as e:
                print(f"[WARN] DynamoDB Planetary Computer obs write skipped: {e}")

    @staticmethod
    def _parcel_geom_wgs84(parcel: Any) -> Dict[str, Any]:
        if getattr(parcel, "boundary_geojson", None):
            return parcel.boundary_geojson.get("geometry", parcel.boundary_geojson)
        epsg = "EPSG:32644" if parcel.longitude >= 78.0 else "EPSG:32643"
        to_utm = Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
        to_wgs = Transformer.from_crs(epsg, "EPSG:4326", always_xy=True)
        pt = shapely_transform(to_utm.transform, Point(parcel.longitude, parcel.latitude))
        box_wgs = shapely_transform(to_wgs.transform, pt.buffer(25.0, cap_style=3))
        return json.loads(json.dumps(box_wgs.__geo_interface__))

    @staticmethod
    def _parcel_area_sqm(parcel: Any) -> Optional[float]:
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
    def _process_stac_item(item: Any, geom_wgs84: Dict[str, Any], crop_name: Optional[str], max_cloud_pct: float) -> Optional[Dict[str, Any]]:
        """Reads B04 (10m), B08 (10m), B11 (20m), SCL (20m) from signed COGs and computes NDVI & NDMI."""
        assets = item.assets
        required = ["B04", "B08", "B11", "SCL"]
        if not all(k in assets for k in required):
            return None

        geom_shape = shape(geom_wgs84)

        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif"):
            # 1. Read B08 (10m NIR) first to establish target 10m grid & transform
            with rasterio.open(assets["B08"].href) as src_b08:
                tr = Transformer.from_crs("EPSG:4326", src_b08.crs, always_xy=True)
                geom_proj = shapely_transform(tr.transform, geom_shape)
                b08_crop, b08_transform = rasterio_mask(src_b08, [geom_proj.__geo_interface__], crop=True, filled=True, nodata=0)
                b08_raw = b08_crop[0].astype(np.float64)
                dst_crs = src_b08.crs

            # 2. Read B04 (10m Red) on same 10m window or reproject to B08 grid
            b04_raw = np.zeros_like(b08_raw, dtype=np.float64)
            with rasterio.open(assets["B04"].href) as src_b04:
                reproject(
                    source=rasterio.band(src_b04, 1),
                    destination=b04_raw,
                    src_transform=src_b04.transform,
                    src_crs=src_b04.crs,
                    dst_transform=b08_transform,
                    dst_crs=dst_crs,
                    resampling=Resampling.bilinear,
                    dst_nodata=0,
                )

            # 3. Align B11 (20m SWIR) to B08 (10m) grid
            b11_raw = np.zeros_like(b08_raw, dtype=np.float64)
            with rasterio.open(assets["B11"].href) as src_b11:
                reproject(
                    source=rasterio.band(src_b11, 1),
                    destination=b11_raw,
                    src_transform=src_b11.transform,
                    src_crs=src_b11.crs,
                    dst_transform=b08_transform,
                    dst_crs=dst_crs,
                    resampling=Resampling.bilinear,
                    dst_nodata=0,
                )

            # 4. Align SCL (20m Scene Classification Layer) to B08 (10m) grid using nearest neighbor
            scl_arr = np.zeros(b08_raw.shape, dtype=np.uint8)
            with rasterio.open(assets["SCL"].href) as src_scl:
                reproject(
                    source=rasterio.band(src_scl, 1),
                    destination=scl_arr,
                    src_transform=src_scl.transform,
                    src_crs=src_scl.crs,
                    dst_transform=b08_transform,
                    dst_crs=dst_crs,
                    resampling=Resampling.nearest,
                    dst_nodata=0,
                )

        # Apply Sentinel-2 L2A reflectance scaling (DN / 10000.0)
        b04 = np.where(b04_raw > 0, b04_raw / 10000.0, np.nan)
        b08 = np.where(b08_raw > 0, b08_raw / 10000.0, np.nan)
        b11 = np.where(b11_raw > 0, b11_raw / 10000.0, np.nan)

        ndvi_stats = compute_ndvi_stats(b04, b08, scl_mask=scl_arr)
        ndmi_stats = compute_ndmi_stats(b08, b11, scl_mask=scl_arr)

        if not ndvi_stats.get("valid"):
            return None

        scene_cloud = float(item.properties.get("eo:cloud_cover", ndvi_stats.get("cloud_coverage_pct", 0.0)))
        parcel_cloud = ndvi_stats.get("cloud_coverage_pct", 0.0)
        obs_date = str(item.properties.get("datetime", ""))[:10]
        valid_pct = round((ndvi_stats["valid_pixel_count"] / max(1, ndvi_stats["total_pixel_count"])) * 100.0, 2)

        health = classify_vegetation_health(
            ndvi_stats["mean_ndvi"],
            crop_name,
            parcel_cloud,
            max_cloud_pct=max_cloud_pct,
        )

        return {
            "scene_id": item.id,
            "observation_date": obs_date,
            "collection": COLLECTION_NAME,
            "available_bands": required,
            "mean_ndvi": ndvi_stats["mean_ndvi"],
            "min_ndvi": ndvi_stats["min_ndvi"],
            "max_ndvi": ndvi_stats["max_ndvi"],
            "vegetation_coverage_pct": ndvi_stats["vegetation_coverage_pct"],
            "mean_ndmi": ndmi_stats.get("mean_ndmi") if ndmi_stats.get("valid") else None,
            "min_ndmi": ndmi_stats.get("min_ndmi") if ndmi_stats.get("valid") else None,
            "max_ndmi": ndmi_stats.get("max_ndmi") if ndmi_stats.get("valid") else None,
            "valid_pixel_count": ndvi_stats["valid_pixel_count"],
            "total_pixel_count": ndvi_stats["total_pixel_count"],
            "valid_pixel_pct": valid_pct,
            "cloud_coverage_pct": parcel_cloud,
            "scene_cloud_cover_pct": round(scene_cloud, 2),
            "health_classification": health["classification"],
            "data_quality_status": "high_quality" if valid_pct >= 70 and parcel_cloud <= 20 else "partial_cloud_or_edge",
            "processing_date": datetime.now(timezone.utc).isoformat(),
            "source": "Microsoft Planetary Computer (Sentinel-2 L2A)",
        }

    def fetch_parcel_observations(
        self,
        parcel_id: str,
        days_back: int = 45,
        max_cloud_pct: float = 40.0,
        max_scenes: int = 4,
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

        area_sqm = self._parcel_area_sqm(parcel)
        cached_list = self._cache.get(str(parcel_id), [])

        # Return fresh cache if retrieved within last 6 hours
        if cached_list:
            try:
                last_proc = datetime.fromisoformat(cached_list[0]["processing_date"])
                if (datetime.now(timezone.utc) - last_proc).total_seconds() <= 21600:
                    return {
                        "status": "success",
                        "parcel_id": str(parcel_id),
                        "survey_number": parcel.survey_number,
                        "village": parcel.village_name,
                        "district": parcel.district,
                        "crop_name": parcel.recorded_crop,
                        "parcel_area_sqm": area_sqm,
                        "source": "Microsoft Planetary Computer (Sentinel-2 L2A, Cached)",
                        "data_freshness": "cached",
                        "observations": cached_list,
                    }
            except Exception:
                pass

        geom_wgs84 = self._parcel_geom_wgs84(parcel)
        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(days=max(10, min(180, days_back)))
        date_range = f"{start_dt.strftime('%Y-%m-%d')}/{end_dt.strftime('%Y-%m-%d')}"

        items = []
        for attempt in range(2):
            try:
                catalog = pystac_client.Client.open(
                    STAC_API_URL,
                    modifier=planetary_computer.sign_inplace,
                )
                search = catalog.search(
                    collections=[COLLECTION_NAME],
                    intersects=geom_wgs84,
                    datetime=date_range,
                    query={"eo:cloud_cover": {"lt": max_cloud_pct}},
                    sortby=[{"field": "properties.datetime", "direction": "desc"}],
                    max_items=max_scenes,
                )
                items = list(search.items())
                break
            except Exception as e:
                print(f"[WARN] Planetary Computer STAC search attempt {attempt+1} error: {e}")
                time.sleep(1.0)

        if not items:
            return {
                "status": "cached" if cached_list else "unavailable",
                "parcel_id": str(parcel_id),
                "survey_number": parcel.survey_number,
                "village": parcel.village_name,
                "district": parcel.district,
                "crop_name": parcel.recorded_crop,
                "parcel_area_sqm": area_sqm,
                "source": "Microsoft Planetary Computer (Sentinel-2 L2A)",
                "data_freshness": "cached" if cached_list else "unavailable",
                "message": "No clear Sentinel-2 observations available for this parcel in the requested date range.",
                "observations": cached_list,
            }

        observations: List[Dict[str, Any]] = []
        seen_dates = set()
        for item in items:
            obs_date = str(item.properties.get("datetime", ""))[:10]
            if obs_date in seen_dates:
                continue
            try:
                obs = self._process_stac_item(item, geom_wgs84, parcel.recorded_crop, max_cloud_pct)
                if obs:
                    seen_dates.add(obs_date)
                    observations.append(obs)
                    self._put_dynamodb_obs(str(parcel_id), obs)
            except Exception as e:
                print(f"[WARN] Failed processing Sentinel-2 scene {item.id}: {e}")

        if observations:
            observations.sort(key=lambda x: x["observation_date"], reverse=True)
            self._cache[str(parcel_id)] = observations
            self._save_cache()
            return {
                "status": "success",
                "parcel_id": str(parcel_id),
                "survey_number": parcel.survey_number,
                "village": parcel.village_name,
                "district": parcel.district,
                "crop_name": parcel.recorded_crop,
                "parcel_area_sqm": area_sqm,
                "source": "Microsoft Planetary Computer (Sentinel-2 L2A)",
                "data_freshness": "live",
                "observations": observations,
            }

        return {
            "status": "cached" if cached_list else "unavailable",
            "parcel_id": str(parcel_id),
            "survey_number": parcel.survey_number,
            "village": parcel.village_name,
            "district": parcel.district,
            "crop_name": parcel.recorded_crop,
            "parcel_area_sqm": area_sqm,
            "source": "Microsoft Planetary Computer (Sentinel-2 L2A)",
            "data_freshness": "cached" if cached_list else "unavailable",
            "message": "Insufficient clear pixels after cloud masking.",
            "observations": cached_list,
        }


planetary_computer_service = PlanetaryComputerService()
