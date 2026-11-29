import hashlib
import json
import math
import os
import statistics
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ExifTags
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform

from app.db.database import db
from app.services.aws_service import aws_service
from app.services.crop_monitoring_service import FARMER_NAMES


EARTH_RADIUS_METERS = 6_371_000.0


def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle distance in meters using the Haversine formula."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.asin(min(1.0, math.sqrt(a)))
    return round(EARTH_RADIUS_METERS * c, 2)


def _dms_to_decimal(dms: Any, ref: str) -> Optional[float]:
    try:
        def _to_float(v: Any) -> float:
            if isinstance(v, tuple) and len(v) == 2 and v[1] != 0:
                return float(v[0]) / float(v[1])
            return float(v)

        deg = _to_float(dms[0])
        minutes = _to_float(dms[1])
        sec = _to_float(dms[2])
        dec = deg + minutes / 60.0 + sec / 3600.0
        if ref in ("S", "W"):
            dec = -dec
        return round(dec, 6)
    except Exception:
        return None


def extract_image_exif(image_path: str) -> Dict[str, Any]:
    """Safely extracts EXIF metadata and GPS coordinates if present."""
    meta: Dict[str, Any] = {
        "has_exif": False,
        "exif_latitude": None,
        "exif_longitude": None,
        "camera_make": None,
        "camera_model": None,
        "exif_datetime": None,
        "image_width": None,
        "image_height": None,
        "image_format": None,
    }
    try:
        with Image.open(image_path) as img:
            meta["image_width"], meta["image_height"] = img.size
            meta["image_format"] = img.format
            raw_exif = img._getexif() if hasattr(img, "_getexif") else None
            if not raw_exif:
                return meta

            meta["has_exif"] = True
            tag_map = {ExifTags.TAGS.get(k, k): v for k, v in raw_exif.items()}
            meta["camera_make"] = str(tag_map.get("Make", "")).strip() or None
            meta["camera_model"] = str(tag_map.get("Model", "")).strip() or None
            meta["exif_datetime"] = str(tag_map.get("DateTimeOriginal") or tag_map.get("DateTime") or "").strip() or None

            gps_raw = tag_map.get("GPSInfo")
            if isinstance(gps_raw, dict):
                gps_tags = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps_raw.items()}
                lat_dms = gps_tags.get("GPSLatitude")
                lat_ref = gps_tags.get("GPSLatitudeRef", "N")
                lon_dms = gps_tags.get("GPSLongitude")
                lon_ref = gps_tags.get("GPSLongitudeRef", "E")
                if lat_dms and lon_dms:
                    meta["exif_latitude"] = _dms_to_decimal(lat_dms, str(lat_ref))
                    meta["exif_longitude"] = _dms_to_decimal(lon_dms, str(lon_ref))
    except Exception as e:
        meta["exif_error"] = str(e)
    return meta


def analyze_gps_readings(
    readings: List[Dict[str, Any]],
    fallback_lat: Optional[float] = None,
    fallback_lon: Optional[float] = None,
    fallback_acc: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Computes robust median coordinates and Median Absolute Deviation (MAD) outlier detection
    across multiple GPS readings. Preserves all raw readings for audit.
    """
    valid: List[Dict[str, Any]] = []
    for idx, r in enumerate(readings or []):
        try:
            lat = float(r.get("latitude"))
            lon = float(r.get("longitude"))
            acc = float(r["accuracy"]) if r.get("accuracy") is not None else None
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                valid.append({
                    "index": idx,
                    "latitude": lat,
                    "longitude": lon,
                    "accuracy": acc,
                    "timestamp": r.get("timestamp"),
                })
        except (TypeError, ValueError):
            continue

    if not valid and fallback_lat is not None and fallback_lon is not None:
        if -90.0 <= float(fallback_lat) <= 90.0 and -180.0 <= float(fallback_lon) <= 180.0:
            valid.append({
                "index": 0,
                "latitude": float(fallback_lat),
                "longitude": float(fallback_lon),
                "accuracy": float(fallback_acc) if fallback_acc is not None else None,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

    if not valid:
        return {
            "valid_count": 0,
            "median_lat": None,
            "median_lon": None,
            "median_accuracy": None,
            "mad_meters": None,
            "max_spread_meters": None,
            "outlier_indices": [],
            "suspicious_jump": False,
            "possible_manipulation": False,
            "readings": [],
        }

    raw_med_lat = statistics.median([r["latitude"] for r in valid])
    raw_med_lon = statistics.median([r["longitude"] for r in valid])
    distances = [
        haversine_distance_meters(raw_med_lat, raw_med_lon, r["latitude"], r["longitude"])
        for r in valid
    ]
    med_dist = statistics.median(distances)
    mad_m = round(statistics.median([abs(d - med_dist) for d in distances]), 2)
    threshold_m = max(50.0, med_dist + 3.0 * mad_m)

    outlier_indices = [valid[i]["index"] for i, d in enumerate(distances) if d > threshold_m]
    inliers = [valid[i] for i, d in enumerate(distances) if d <= threshold_m] or valid

    robust_lat = round(statistics.median([r["latitude"] for r in inliers]), 6)
    robust_lon = round(statistics.median([r["longitude"] for r in inliers]), 6)
    accs = [r["accuracy"] for r in inliers if r["accuracy"] is not None]
    robust_acc = round(statistics.median(accs), 2) if accs else None

    max_spread = round(max(distances), 2)
    suspicious_jump = len(outlier_indices) > 0 or max_spread > 150.0
    # Synthetic zero-variance check: >=4 readings with identical coords
    possible_manipulation = len(valid) >= 4 and max_spread == 0.0

    for i, r in enumerate(valid):
        r["distance_from_median_m"] = distances[i]
        r["is_outlier"] = r["index"] in outlier_indices

    return {
        "valid_count": len(valid),
        "median_lat": robust_lat,
        "median_lon": robust_lon,
        "median_accuracy": robust_acc,
        "mad_meters": mad_m,
        "max_spread_meters": max_spread,
        "outlier_indices": outlier_indices,
        "suspicious_jump": suspicious_jump,
        "possible_manipulation": possible_manipulation,
        "readings": valid,
    }


def evaluate_shapely_spatial(
    lat: float,
    lon: float,
    accuracy_meters: Optional[float],
    polygon_geojson: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Performs metre-unit geospatial verification using Shapely + PyProj UTM CRS:
    - Point-in-Polygon
    - GPS Uncertainty Buffer B(X, R) containment / intersection
    - Boundary distance in metres
    - Small parcel handling
    """
    if not polygon_geojson:
        return {
            "has_polygon": False,
            "point_in_parcel": None,
            "boundary_distance_meters": None,
            "parcel_area_sqm": None,
            "min_parcel_dimension_m": None,
            "insufficient_spatial_precision": False,
            "spatial_classification": "no_polygon_available",
        }

    try:
        geom_raw = polygon_geojson.get("geometry", polygon_geojson)
        geom_wgs84 = shape(geom_raw)
        if not geom_wgs84.is_valid:
            geom_wgs84 = geom_wgs84.buffer(0)

        # Select UTM zone for Tamil Nadu: 43N (<78E) or 44N (>=78E)
        epsg = "EPSG:32644" if lon >= 78.0 else "EPSG:32643"
        transformer = Transformer.from_crs("EPSG:4326", epsg, always_xy=True)

        p_proj = shapely_transform(transformer.transform, geom_wgs84)
        x_proj = shapely_transform(transformer.transform, Point(lon, lat))

        point_in_parcel = bool(p_proj.covers(x_proj))
        boundary_dist = 0.0 if point_in_parcel else round(float(p_proj.exterior.distance(x_proj)), 2)
        area_sqm = round(float(p_proj.area), 2)
        minx, miny, maxx, maxy = p_proj.bounds
        min_dim_m = round(float(min(maxx - minx, maxy - miny)), 2)

        radius_m = float(accuracy_meters) if accuracy_meters is not None else 25.0
        radius_m = max(5.0, radius_m)
        b_proj = x_proj.buffer(radius_m)

        # Small parcel handling: uncertainty radius exceeds parcel min dimension or >2x area
        insufficient_precision = (min_dim_m > 0 and radius_m > min_dim_m) or (
            area_sqm > 0 and b_proj.area > area_sqm * 2.5
        )

        if insufficient_precision:
            classification = "insufficient_spatial_precision"
        elif p_proj.covers(b_proj):
            classification = "strong_spatial_evidence"
        elif b_proj.intersects(p_proj):
            classification = "boundary_uncertainty"
        else:
            classification = "spatial_mismatch"

        return {
            "has_polygon": True,
            "crs": epsg,
            "point_in_parcel": point_in_parcel,
            "boundary_distance_meters": boundary_dist,
            "parcel_area_sqm": area_sqm,
            "min_parcel_dimension_m": min_dim_m,
            "uncertainty_radius_m": round(radius_m, 2),
            "insufficient_spatial_precision": insufficient_precision,
            "spatial_classification": classification,
        }
    except Exception as e:
        return {
            "has_polygon": False,
            "error": str(e),
            "point_in_parcel": None,
            "boundary_distance_meters": None,
            "parcel_area_sqm": None,
            "min_parcel_dimension_m": None,
            "insufficient_spatial_precision": False,
            "spatial_classification": "polygon_error",
        }


class LandVerificationService:
    """
    Advanced GPS-Based Farmer Land Image Verification Service.
    Uses Shapely projected CRS, multi-reading Median+MAD outlier detection,
    EXIF audit, SHA-256 duplicate checks, and DynamoDB/S3 persistence.
    """

    def __init__(self):
        self.table_name = os.getenv("DYNAMODB_LAND_VERIFICATION_TABLE", "fai-tce-team06-land-verifications")
        self.store_file = Path(__file__).resolve().parent.parent.parent / "cache" / "land_verifications.json"
        self.records: Dict[str, Dict[str, Any]] = {}
        self.audit_logs: List[Dict[str, Any]] = []
        self._load_local()

    def _load_local(self):
        if self.store_file.exists():
            try:
                with open(self.store_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.records = data.get("records", {})
                    self.audit_logs = data.get("audit_logs", [])
            except Exception as e:
                print(f"[WARN] Failed loading land_verifications.json: {e}")

    def _save_local(self):
        try:
            self.store_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.store_file, "w", encoding="utf-8") as f:
                json.dump({"records": self.records, "audit_logs": self.audit_logs}, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving land_verifications.json: {e}")

    def _put_dynamodb(self, record: Dict[str, Any]):
        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.table_name)
                table.put_item(Item=json.loads(json.dumps(record, default=str)))
            except Exception as e:
                print(f"[WARN] DynamoDB put_item skipped ({self.table_name}): {e}")

    @staticmethod
    def _validate_coord(lat: Optional[float], lon: Optional[float]) -> bool:
        if lat is None or lon is None:
            return False
        return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0

    @staticmethod
    def _parse_exif_age_days(exif_dt: Optional[str]) -> Optional[float]:
        if not exif_dt:
            return None
        for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                dt = datetime.strptime(exif_dt.strip(), fmt).replace(tzinfo=timezone.utc)
                return round((datetime.now(timezone.utc) - dt).total_seconds() / 86400.0, 1)
            except Exception:
                continue
        return None

    def submit_verification(
        self,
        *,
        survey_number: str,
        image_path: str,
        image_url: str,
        s3_object_key: Optional[str] = None,
        captured_latitude: Optional[float] = None,
        captured_longitude: Optional[float] = None,
        gps_accuracy: Optional[float] = None,
        gps_readings: Optional[List[Dict[str, Any]]] = None,
        gps_permission_status: str = "granted",
        farmer_id: Optional[str] = None,
        farmer_name: Optional[str] = None,
        original_filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        db.load_data()
        parcel = db.get_parcel(survey_number)

        reg_lat = parcel.latitude if parcel else 9.2463
        reg_lon = parcel.longitude if parcel else 77.3798
        village_id = str(parcel.village_code) if parcel and parcel.village_code else "933535"
        village_name = parcel.village_name if parcel else "Sivagiri"
        district_name = parcel.district if parcel else "Tenkasi"
        polygon = parcel.boundary_geojson if parcel else None

        h_int = int(hashlib.md5(f"{survey_number}-{village_id}".encode()).hexdigest(), 16)
        resolved_farmer_id = farmer_id or f"FARMER-{(h_int % 9000) + 1000}"
        resolved_farmer_name = farmer_name or FARMER_NAMES[h_int % len(FARMER_NAMES)]

        # 1. Server-side SHA-256 image hash & duplicate check
        try:
            with open(image_path, "rb") as f:
                sha256_hash = hashlib.sha256(f.read()).hexdigest()
        except Exception:
            sha256_hash = hashlib.sha256(f"{image_url}-{datetime.now(timezone.utc).isoformat()}".encode()).hexdigest()

        duplicate_match = next(
            (r["verification_id"] for r in self.records.values() if r.get("image_hash") == sha256_hash),
            None,
        )

        # 2. Multi-reading GPS Median + MAD outlier analysis
        gps_stats = analyze_gps_readings(
            gps_readings or [],
            fallback_lat=captured_latitude,
            fallback_lon=captured_longitude,
            fallback_acc=gps_accuracy,
        )
        med_lat = gps_stats["median_lat"]
        med_lon = gps_stats["median_lon"]
        med_acc = gps_stats["median_accuracy"]
        device_gps_valid = self._validate_coord(med_lat, med_lon)

        # 3. Server-side EXIF extraction
        exif_meta = extract_image_exif(image_path)
        exif_lat = exif_meta.get("exif_latitude")
        exif_lon = exif_meta.get("exif_longitude")
        exif_gps_valid = self._validate_coord(exif_lat, exif_lon)
        exif_age_days = self._parse_exif_age_days(exif_meta.get("exif_datetime"))

        # 4. Haversine centroid distance & EXIF-vs-Device distance
        eval_lat = med_lat if device_gps_valid else (exif_lat if exif_gps_valid else None)
        eval_lon = med_lon if device_gps_valid else (exif_lon if exif_gps_valid else None)

        distance_meters: Optional[float] = None
        if eval_lat is not None and eval_lon is not None:
            distance_meters = haversine_distance_meters(reg_lat, reg_lon, float(eval_lat), float(eval_lon))

        exif_device_diff_m: Optional[float] = None
        if device_gps_valid and exif_gps_valid:
            exif_device_diff_m = haversine_distance_meters(
                float(med_lat), float(med_lon), float(exif_lat), float(exif_lon)
            )

        # 5. Projected CRS Shapely Spatial Verification (Point-in-Polygon + Uncertainty Buffer B(X,R))
        spatial_eval = (
            evaluate_shapely_spatial(float(eval_lat), float(eval_lon), med_acc, polygon)
            if eval_lat is not None and eval_lon is not None
            else {
                "has_polygon": bool(polygon),
                "point_in_parcel": None,
                "boundary_distance_meters": None,
                "insufficient_spatial_precision": False,
                "spatial_classification": "gps_unavailable",
            }
        )

        # 6. Explainable 4-Component Location Evidence Score (0-100) + Separate Flags
        missing_evidence: List[str] = []
        suspicious_indicators: List[str] = []
        flags: List[str] = []

        # Component 1: Parcel spatial relationship (max 40)
        spatial_pts = 0
        spatial_max = 40
        s_class = spatial_eval.get("spatial_classification")
        b_dist = spatial_eval.get("boundary_distance_meters")
        if eval_lat is not None:
            if s_class == "strong_spatial_evidence":
                spatial_pts = 40
            elif s_class == "boundary_uncertainty":
                spatial_pts = 28 if spatial_eval.get("point_in_parcel") else 22
                flags.append("parcel_boundary_uncertainty")
                suspicious_indicators.append("GPS uncertainty circle extends outside parcel boundary.")
            elif s_class == "insufficient_spatial_precision":
                spatial_pts = 20 if spatial_eval.get("point_in_parcel") else 12
                flags.append("insufficient_spatial_precision")
                suspicious_indicators.append("GPS uncertainty radius exceeds parcel dimensions (small parcel); manual review required.")
            elif s_class == "spatial_mismatch":
                spatial_pts = 10 if (b_dist is not None and b_dist <= 150) else 0
                flags.append("parcel_boundary_uncertainty")
                suspicious_indicators.append(f"Captured point & uncertainty buffer lie {b_dist}m outside parcel boundary.")
            else:
                # Fallback if no polygon available
                if distance_meters is not None:
                    spatial_pts = 32 if distance_meters <= 50 else (20 if distance_meters <= 200 else 0)
                missing_evidence.append("Parcel polygon geometry unavailable")
        else:
            missing_evidence.append("Device and EXIF GPS coordinates unavailable")
            suspicious_indicators.append("GPS unavailable or location permission denied.")

        # Component 2: GPS accuracy & reading stability (max 25)
        stability_pts = 0
        stability_max = 25
        if device_gps_valid and med_acc is not None:
            if med_acc <= 15:
                stability_pts += 15
            elif med_acc <= 35:
                stability_pts += 11
            elif med_acc <= 75:
                stability_pts += 6
                flags.append("poor_gps_accuracy")
            else:
                stability_pts += 2
                flags.append("poor_gps_accuracy")
                suspicious_indicators.append(f"Poor device GPS accuracy (±{med_acc:.0f}m).")

            if gps_stats["valid_count"] >= 3 and (gps_stats["mad_meters"] or 0) <= 15:
                stability_pts += 10
            elif gps_stats["valid_count"] >= 2:
                stability_pts += 6
            else:
                stability_pts += 4
        else:
            missing_evidence.append("Device GPS accuracy / multi-reading stability unavailable")

        if gps_stats["suspicious_jump"]:
            flags.append("suspicious_location_changes")
            suspicious_indicators.append(
                f"GPS reading outlier/jump detected (MAD={gps_stats['mad_meters']}m, max spread={gps_stats['max_spread_meters']}m)."
            )
        if gps_stats["possible_manipulation"]:
            flags.append("possible_gps_manipulation")
            suspicious_indicators.append("Multiple GPS readings show zero variance (0.0m spread), possible mock/static GPS.")

        # Component 3: Device GPS & EXIF consistency (max 20)
        exif_pts = 0
        exif_max = 20
        if exif_gps_valid:
            if exif_device_diff_m is not None:
                if exif_device_diff_m <= 100:
                    exif_pts = 20
                elif exif_device_diff_m <= 300:
                    exif_pts = 10
                    flags.append("exif_mismatch")
                else:
                    exif_pts = 0
                    flags.append("exif_mismatch")
                    suspicious_indicators.append(
                        f"EXIF GPS differs significantly ({exif_device_diff_m:.0f}m) from device GPS."
                    )
            else:
                exif_pts = 15
        else:
            flags.append("missing_exif")
            missing_evidence.append("Image EXIF GPS metadata missing")
            suspicious_indicators.append("Image does not contain EXIF GPS metadata.")

        # Component 4: Capture freshness & evidence integrity (max 15)
        integrity_pts = 0
        integrity_max = 15
        if exif_age_days is not None:
            if exif_age_days <= 7:
                integrity_pts += 8
            else:
                flags.append("old_capture_timestamp")
                suspicious_indicators.append(f"EXIF capture timestamp is {exif_age_days:.0f} days old.")
        else:
            missing_evidence.append("EXIF capture timestamp missing")

        if duplicate_match:
            flags.append("duplicate_photograph")
            suspicious_indicators.append(f"Duplicate image hash matches previous submission ({duplicate_match}).")
        else:
            integrity_pts += 7

        # Normalize score against available evidence (never award missing evidence points)
        available_max = 0
        earned = 0
        if eval_lat is not None:
            available_max += spatial_max
            earned += spatial_pts
        if device_gps_valid and med_acc is not None:
            available_max += stability_max
            earned += stability_pts
        if exif_gps_valid:
            available_max += exif_max
            earned += exif_pts
        # Integrity always includes duplicate hash (7) + optional exif_age (8)
        available_max += 7 + (8 if exif_age_days is not None else 0)
        earned += integrity_pts

        raw_score = int(round((earned / available_max) * 100)) if available_max > 0 else 0
        if not device_gps_valid and not exif_gps_valid:
            confidence_score = 0
        elif missing_evidence and raw_score > 78:
            confidence_score = 78
        else:
            confidence_score = max(0, min(100, raw_score))

        if confidence_score >= 85:
            confidence_category = "High"
        elif confidence_score >= 60:
            confidence_category = "Medium"
        else:
            confidence_category = "Low"

        verification_id = f"VER-{uuid.uuid4().hex[:8].upper()}"
        now_iso = datetime.now(timezone.utc).isoformat()

        record = {
            "verification_id": verification_id,
            "farmer_id": resolved_farmer_id,
            "farmer_name": resolved_farmer_name,
            "parcel_number": str(survey_number),
            "village_id": village_id,
            "village_name": village_name,
            "district_id": district_name,
            "image_url": image_url,
            "s3_object_key": s3_object_key,
            "original_filename": original_filename or Path(image_path).name,
            "image_hash": sha256_hash,
            "duplicate_of": duplicate_match,
            "registered_latitude": reg_lat,
            "registered_longitude": reg_lon,
            "parcel_polygon": polygon,
            "captured_latitude": med_lat,
            "captured_longitude": med_lon,
            "gps_accuracy": med_acc,
            "gps_permission_status": gps_permission_status,
            "gps_readings": gps_stats["readings"],
            "gps_valid_readings_count": gps_stats["valid_count"],
            "gps_mad_meters": gps_stats["mad_meters"],
            "gps_outlier_indices": gps_stats["outlier_indices"],
            "exif_latitude": exif_lat,
            "exif_longitude": exif_lon,
            "exif_metadata": exif_meta,
            "distance_meters": distance_meters,
            "boundary_distance_meters": b_dist,
            "exif_device_diff_meters": exif_device_diff_m,
            "boundary_match": spatial_eval.get("point_in_parcel"),
            "spatial_classification": s_class,
            "spatial_details": spatial_eval,
            "confidence_score": confidence_score,
            "confidence_category": confidence_category,
            "evidence_label": "Location Evidence Score (not a probability of image authenticity)",
            "score_breakdown": {
                "parcel_spatial_relationship": {"earned": spatial_pts, "max": spatial_max},
                "gps_accuracy_and_stability": {"earned": stability_pts, "max": stability_max},
                "device_and_exif_consistency": {"earned": exif_pts, "max": exif_max},
                "capture_freshness_and_integrity": {"earned": integrity_pts, "max": integrity_max},
            },
            "flags": sorted(list(set(flags))),
            "missing_evidence": missing_evidence,
            "suspicious_indicators": suspicious_indicators,
            "verification_status": "Pending",
            "admin_id": None,
            "admin_remarks": None,
            "rejection_reason": None,
            "submitted_at": now_iso,
            "reviewed_at": None,
        }

        self.records[verification_id] = record
        self._save_local()
        self._put_dynamodb(record)
        return record

    def list_verifications(
        self,
        *,
        district: Optional[str] = None,
        village: Optional[str] = None,
        confidence: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        parcel_number: Optional[str] = None,
    ) -> Dict[str, Any]:
        items = list(self.records.values())
        items.sort(key=lambda x: x.get("submitted_at", ""), reverse=True)

        total = len(items)
        pending_count = sum(1 for r in items if r["verification_status"] == "Pending")
        under_review_count = sum(1 for r in items if r["verification_status"] == "Under Review")
        approved_count = sum(1 for r in items if r["verification_status"] == "Approved")
        rejected_count = sum(1 for r in items if r["verification_status"] == "Rejected")
        evidence_req_count = sum(1 for r in items if r["verification_status"] == "Requires Additional Evidence")

        conf_dist = {
            "High": sum(1 for r in items if r["confidence_category"] == "High"),
            "Medium": sum(1 for r in items if r["confidence_category"] == "Medium"),
            "Low": sum(1 for r in items if r["confidence_category"] == "Low"),
        }

        filtered = items
        if district and district != "ALL":
            filtered = [r for r in filtered if r.get("district_id", "").lower() == district.lower()]
        if village and village != "ALL":
            filtered = [r for r in filtered if r.get("village_name", "").lower() == village.lower()]
        if confidence and confidence != "ALL":
            filtered = [r for r in filtered if r.get("confidence_category", "").lower() == confidence.lower()]
        if status and status != "ALL":
            filtered = [r for r in filtered if r.get("verification_status", "").lower() == status.lower()]
        if parcel_number:
            filtered = [r for r in filtered if r.get("parcel_number", "") == str(parcel_number)]
        if search and search.strip():
            q = search.strip().lower()
            filtered = [
                r for r in filtered
                if q in r.get("farmer_name", "").lower()
                or q in r.get("farmer_id", "").lower()
                or q in r.get("parcel_number", "").lower()
                or q in r.get("verification_id", "").lower()
            ]

        return {
            "summary": {
                "total": total,
                "pending": pending_count,
                "under_review": under_review_count,
                "approved": approved_count,
                "rejected": rejected_count,
                "requires_additional_evidence": evidence_req_count,
                "confidence_distribution": conf_dist,
            },
            "records": filtered,
        }

    def get_verification(self, verification_id: str) -> Optional[Dict[str, Any]]:
        return self.records.get(verification_id)

    def get_latest_for_parcel(self, parcel_number: str) -> Optional[Dict[str, Any]]:
        matches = [r for r in self.records.values() if r.get("parcel_number") == str(parcel_number)]
        if not matches:
            return None
        matches.sort(key=lambda x: x.get("submitted_at", ""), reverse=True)
        return matches[0]

    def update_status(
        self,
        verification_id: str,
        *,
        status: str,
        admin_id: str = "ADMIN-OFFICER-01",
        admin_remarks: Optional[str] = None,
        rejection_reason: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        rec = self.records.get(verification_id)
        if not rec:
            return None

        allowed = {"Pending", "Under Review", "Approved", "Rejected", "Requires Additional Evidence"}
        if status not in allowed:
            raise ValueError(f"Invalid verification status: {status}")

        if status == "Rejected" and (not rejection_reason or not rejection_reason.strip()):
            raise ValueError("Rejection reason is required when rejecting a submission.")

        now_iso = datetime.now(timezone.utc).isoformat()
        prev_status = rec["verification_status"]
        rec["verification_status"] = status
        rec["admin_id"] = admin_id
        rec["admin_remarks"] = admin_remarks
        if status == "Rejected":
            rec["rejection_reason"] = rejection_reason.strip()
        elif status == "Approved":
            rec["rejection_reason"] = None
        rec["reviewed_at"] = now_iso

        self.audit_logs.insert(0, {
            "verification_id": verification_id,
            "parcel_number": rec["parcel_number"],
            "previous_status": prev_status,
            "new_status": status,
            "admin_id": admin_id,
            "reason": rejection_reason or admin_remarks or "",
            "timestamp": now_iso,
        })
        self._save_local()
        self._put_dynamodb(rec)
        return rec


land_verification_service = LandVerificationService()
