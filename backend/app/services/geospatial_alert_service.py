import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.aws_service import aws_service
from app.services.crop_health_monitor_service import crop_health_monitor_service
from app.services.water_stress_service import water_stress_service
from app.services.irrigation_advisory_service import irrigation_advisory_service


class GeospatialAlertService:
    """
    Unified Geospatial Intelligence & Deduplicated Alert Service.
    Correlates satellite crop health and water stress intelligence without fabricating
    disease or water-deficiency conclusions, and logs officer alert actions.
    """

    def __init__(self):
        self.table_name = os.getenv("DYNAMODB_GEOSPATIAL_ALERTS_TABLE", "fai-tce-team06-geospatial-alerts")
        self.store_file = Path(__file__).resolve().parent.parent.parent / "cache" / "geospatial_alerts.json"
        self.alerts: Dict[str, Dict[str, Any]] = {}
        self.audit_log: List[Dict[str, Any]] = []
        self._load_local()

    def _load_local(self):
        if self.store_file.exists():
            try:
                with open(self.store_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    self.alerts = d.get("alerts", {})
                    self.audit_log = d.get("audit_log", [])
            except Exception as e:
                print(f"[WARN] Failed loading geospatial_alerts.json: {e}")

    def _save_local(self):
        try:
            self.store_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.store_file, "w", encoding="utf-8") as f:
                json.dump({"alerts": self.alerts, "audit_log": self.audit_log}, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving geospatial_alerts.json: {e}")

    def _put_dynamodb(self, alert: Dict[str, Any]):
        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.table_name)
                table.put_item(Item=json.loads(json.dumps(alert, default=str)))
            except Exception as e:
                print(f"[WARN] DynamoDB alert write skipped: {e}")

    def create_alert_if_needed(
        self,
        *,
        parcel_id: str,
        survey_number: str,
        village: str,
        district: str,
        crop_name: Optional[str],
        alert_type: str,
        observation_date: str,
        priority: str,
        summary: str,
        evidence: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        # Deduplication key: parcel_id + observation_date + alert_type
        dedup_key = f"{parcel_id}#{observation_date}#{alert_type}"
        for existing in self.alerts.values():
            if existing.get("dedup_key") == dedup_key:
                return existing

        alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
        alert = {
            "alert_id": alert_id,
            "dedup_key": dedup_key,
            "parcel_id": parcel_id,
            "survey_number": survey_number,
            "village": village,
            "district": district,
            "crop_name": crop_name,
            "alert_type": alert_type,
            "observation_date": observation_date,
            "priority": priority,
            "status": "Pending",
            "summary": summary,
            "evidence": evidence,
            "recommended_action": "Field inspection required to verify ground conditions.",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reviewed_at": None,
            "officer_id": None,
            "officer_notes": None,
        }
        self.alerts[alert_id] = alert
        self._save_local()
        self._put_dynamodb(alert)
        return alert

    def get_unified_parcel_intelligence(self, parcel_id: str) -> Dict[str, Any]:
        sat = crop_health_monitor_service.get_parcel_health(parcel_id)
        water = water_stress_service.assess_parcel_water_stress(parcel_id)
        advisory = irrigation_advisory_service.generate_advisory(water)

        comp = sat.get("comparison", {})
        ndvi_change = comp.get("ndvi_change")
        risk = water.get("risk_classification", "Insufficient Data")

        # Correlate findings without assuming disease or water deficiency without field evidence
        correlation_notes: List[str] = []
        if ndvi_change is not None and ndvi_change <= -0.15 and "High" in risk:
            correlation_notes.append(
                "Vegetation decline and moisture-related indicators are observed alongside low rainfall. "
                "Water stress is a possible contributing factor. Field verification is recommended."
            )
        elif ndvi_change is not None and ndvi_change <= -0.15:
            correlation_notes.append(
                "Significant vegetation decline detected from satellite observations; field inspection is recommended before confirming cause."
            )
        elif "High" in risk:
            correlation_notes.append(
                "High water stress risk indicated by weather/soil/ET0 telemetry; verify field soil moisture and irrigation availability."
            )

        # Generate deduplicated alerts if warranted
        generated_alerts: List[Dict[str, Any]] = []
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if ndvi_change is not None and ndvi_change <= -0.15:
            obs_date = (sat.get("current_observation") or {}).get("observation_date", today_str)
            alt = self.create_alert_if_needed(
                parcel_id=parcel_id,
                survey_number=sat.get("survey_number") or parcel_id,
                village=sat.get("village") or "",
                district=sat.get("district") or "",
                crop_name=sat.get("crop_name"),
                alert_type="vegetation_decline",
                observation_date=obs_date,
                priority="High",
                summary=f"Significant vegetation decline (NDVI change: {ndvi_change})",
                evidence={"ndvi_change": ndvi_change, "current_ndvi": (sat.get("current_observation") or {}).get("mean_ndvi")},
            )
            if alt:
                generated_alerts.append(alt)

        if risk == "High Water Stress Risk":
            alt = self.create_alert_if_needed(
                parcel_id=parcel_id,
                survey_number=water.get("survey_number") or parcel_id,
                village=water.get("village") or "",
                district=water.get("district") or "",
                crop_name=water.get("crop_name"),
                alert_type="water_stress_high",
                observation_date=today_str,
                priority="High",
                summary=f"High Water Stress Risk (score {water.get('water_stress_score')}/100)",
                evidence={"water_stress_score": water.get("water_stress_score"), "rainfall_deficit_7d_mm": water.get("rainfall_deficit_7d_mm")},
            )
            if alt:
                generated_alerts.append(alt)

        return {
            "status": "success" if water.get("status") != "not_found" else "not_found",
            "parcel_id": parcel_id,
            "satellite_health": sat,
            "water_stress": water,
            "irrigation_advisory": advisory,
            "correlation_summary": correlation_notes,
            "alerts": generated_alerts,
        }

    def list_alerts(self, district: Optional[str] = None, status: Optional[str] = None) -> Dict[str, Any]:
        items = list(self.alerts.values())
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        if district and district != "ALL":
            items = [a for a in items if a.get("district", "").lower() == district.lower()]
        if status and status != "ALL":
            items = [a for a in items if a.get("status", "").lower() == status.lower()]
        return {"total": len(items), "alerts": items, "audit_log": self.audit_log[:30]}

    def update_alert_status(
        self,
        alert_id: str,
        *,
        status: str,
        officer_id: str = "ADMIN-OFFICER-01",
        notes: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        allowed = {"Pending", "Under Review", "Field Inspection Required", "Resolved", "False Alert"}
        if status not in allowed:
            raise ValueError(f"Invalid alert status: {status}")
        alt = self.alerts.get(alert_id)
        if not alt:
            return None
        prev = alt["status"]
        now_iso = datetime.now(timezone.utc).isoformat()
        alt["status"] = status
        alt["officer_id"] = officer_id
        alt["officer_notes"] = notes
        alt["reviewed_at"] = now_iso
        self.audit_log.insert(0, {
            "alert_id": alert_id,
            "parcel_id": alt["parcel_id"],
            "previous_status": prev,
            "new_status": status,
            "officer_id": officer_id,
            "notes": notes or "",
            "timestamp": now_iso,
        })
        self._save_local()
        self._put_dynamodb(alt)
        return alt


geospatial_alert_service = GeospatialAlertService()
