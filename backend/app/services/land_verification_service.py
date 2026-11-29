import hashlib
import json
import math
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ExifTags
from app.db.database import db
from app.services.aws_service import aws_service
from app.services.crop_monitoring_service import FARMER_NAMES, VILLAGE_CODE_MAP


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


def point_in_polygon(lat: float, lon: float, polygon_geojson: Optional[Dict[str, Any]]) -> Optional[bool]:
    """Ray-casting point-in-polygon check against GeoJSON Polygon/MultiPolygon coordinates."""
    if not polygon_geojson:
        return None
    geom = polygon_geojson.get("geometry", polygon_geojson)
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if not coords:
        return None

    rings: List[List[List[float]]] = []
    if gtype == "Polygon":
        rings = [coords[0]]
    elif gtype == "MultiPolygon":
        rings = [poly[0] for poly in coords if poly]
    else:
        return None

    for ring in rings:
        inside = False
        n = len(ring)
        if n < 3:
            continue
        j = n - 1
        for i in range(n):
            xi, yi = ring[i][0], ring[i][1]  # GeoJSON is [lon, lat]
            xj, yj = ring[j][0], ring[j][1]
            intersect = ((yi > lat) != (yj > lat)) and (
                lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
            )
            if intersect:
                inside = not inside
            j = i
        if inside:
            return True
    return False


class LandVerificationService:
    """
    GPS-Based Farmer Land Image Verification Service.
    Persists records in DynamoDB (fai-tce-team06-land-verifications) + local JSON fallback.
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

        # Deterministic farmer identity if not provided
        h_int = int(hashlib.md5(f"{survey_number}-{village_id}".encode()).hexdigest(), 16)
        resolved_farmer_id = farmer_id or f"FARMER-{(h_int % 9000) + 1000}"
        resolved_farmer_name = farmer_name or FARMER_NAMES[h_int % len(FARMER_NAMES)]

        # 1. Server-side SHA-256 image hash & duplicate check
        sha256_hash = ""
        try:
            with open(image_path, "rb") as f:
                sha256_hash = hashlib.sha256(f.read()).hexdigest()
        except Exception:
            sha256_hash = hashlib.sha256(f"{image_url}-{datetime.now(timezone.utc).isoformat()}".encode()).hexdigest()

        duplicate_match = next(
            (r["verification_id"] for r in self.records.values() if r.get("image_hash") == sha256_hash),
            None,
        )

        # 2. Server-side EXIF extraction
        exif_meta = extract_image_exif(image_path)
        exif_lat = exif_meta.get("exif_latitude")
        exif_lon = exif_meta.get("exif_longitude")

        # 3. Validate coordinates & compute Haversine distance
        device_gps_valid = self._validate_coord(captured_latitude, captured_longitude)
        exif_gps_valid = self._validate_coord(exif_lat, exif_lon)

        distance_meters: Optional[float] = None
        if device_gps_valid:
            distance_meters = haversine_distance_meters(reg_lat, reg_lon, float(captured_latitude), float(captured_longitude))
        elif exif_gps_valid:
            distance_meters = haversine_distance_meters(reg_lat, reg_lon, float(exif_lat), float(exif_lon))

        exif_device_diff_m: Optional[float] = None
        if device_gps_valid and exif_gps_valid:
            exif_device_diff_m = haversine_distance_meters(
                float(captured_latitude), float(captured_longitude), float(exif_lat), float(exif_lon)
            )

        # 4. Parcel polygon boundary check
        boundary_match: Optional[bool] = None
        if device_gps_valid and polygon:
            boundary_match = point_in_polygon(float(captured_latitude), float(captured_longitude), polygon)
        elif exif_gps_valid and polygon:
            boundary_match = point_in_polygon(float(exif_lat), float(exif_lon), polygon)

        # 5. Transparent Rule-Based Confidence Score (0-100, normalized for missing evidence)
        missing_evidence: List[str] = []
        suspicious_indicators: List[str] = []

        # Component 1: GPS proximity (max 40)
        proximity_pts = 0
        proximity_max = 40
        if distance_meters is not None:
            if distance_meters <= 50:
                proximity_pts = 40
            elif distance_meters <= 200:
                proximity_pts = 26
            elif distance_meters <= 500:
                proximity_pts = 12
            else:
                proximity_pts = 0
                suspicious_indicators.append(f"Captured location is far ({distance_meters:.0f}m) from registered parcel.")
        else:
            missing_evidence.append("Device and EXIF GPS coordinates unavailable")
            suspicious_indicators.append("GPS unavailable or location permission denied.")

        # Component 2: Image EXIF GPS consistency (max 25)
        exif_pts = 0
        exif_max = 25
        if exif_gps_valid:
            if exif_device_diff_m is not None:
                if exif_device_diff_m <= 100:
                    exif_pts = 25
                elif exif_device_diff_m <= 300:
                    exif_pts = 14
                else:
                    exif_pts = 0
                    suspicious_indicators.append(
                        f"EXIF GPS differs significantly ({exif_device_diff_m:.0f}m) from device GPS."
                    )
            else:
                # Compare EXIF against registered parcel if device GPS missing
                exif_reg_dist = haversine_distance_meters(reg_lat, reg_lon, float(exif_lat), float(exif_lon))
                exif_pts = 22 if exif_reg_dist <= 100 else (12 if exif_reg_dist <= 300 else 0)
        else:
            missing_evidence.append("Image EXIF GPS metadata missing")
            suspicious_indicators.append("Image does not contain EXIF GPS metadata.")

        # Component 3: Device GPS accuracy (max 15)
        accuracy_pts = 0
        accuracy_max = 15
        if device_gps_valid and gps_accuracy is not None:
            acc = float(gps_accuracy)
            if acc <= 20:
                accuracy_pts = 15
            elif acc <= 50:
                accuracy_pts = 10
            elif acc <= 100:
                accuracy_pts = 5
            else:
                accuracy_pts = 2
                suspicious_indicators.append(f"Poor device GPS accuracy (±{acc:.0f}m).")
        else:
            missing_evidence.append("Device GPS accuracy unavailable")

        # Component 4: Parcel boundary match (max 20)
        boundary_pts = 0
        boundary_max = 20
        if boundary_match is True:
            boundary_pts = 20
        elif boundary_match is False:
            boundary_pts = 0
            suspicious_indicators.append("Coordinates fall outside the registered parcel boundary polygon.")
        else:
            missing_evidence.append("Parcel polygon boundary check unavailable")

        if duplicate_match:
            suspicious_indicators.append(
                f"Duplicate image hash matches previous submission ({duplicate_match})."
            )

        # Normalize score against available evidence (never award missing evidence points)
        available_max = 0
        earned = 0
        if distance_meters is not None:
            available_max += proximity_max
            earned += proximity_pts
        if exif_gps_valid:
            available_max += exif_max
            earned += exif_pts
        if device_gps_valid and gps_accuracy is not None:
            available_max += accuracy_max
            earned += accuracy_pts
        if boundary_match is not None:
            available_max += boundary_max
            earned += boundary_pts

        # Apply penalty cap if major evidence is missing so missing-GPS never scores High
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
            "captured_latitude": float(captured_latitude) if device_gps_valid else None,
            "captured_longitude": float(captured_longitude) if device_gps_valid else None,
            "gps_accuracy": float(gps_accuracy) if gps_accuracy is not None else None,
            "gps_permission_status": gps_permission_status,
            "exif_latitude": exif_lat,
            "exif_longitude": exif_lon,
            "exif_metadata": exif_meta,
            "distance_meters": distance_meters,
            "exif_device_diff_meters": exif_device_diff_m,
            "boundary_match": boundary_match,
            "confidence_score": confidence_score,
            "confidence_category": confidence_category,
            "score_breakdown": {
                "gps_proximity": {"earned": proximity_pts, "max": proximity_max},
                "exif_consistency": {"earned": exif_pts, "max": exif_max},
                "device_gps_accuracy": {"earned": accuracy_pts, "max": accuracy_max},
                "parcel_boundary_match": {"earned": boundary_pts, "max": boundary_max},
            },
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

        # Compute summary stats across all submissions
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
