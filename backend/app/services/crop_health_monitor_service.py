from typing import Any, Dict, List, Optional
from app.services.satellite_data_service import satellite_data_service
from app.services.vegetation_index_service import classify_vegetation_health


def compare_ndvi_observations(
    current_ndvi: Optional[float],
    previous_ndvi: Optional[float],
) -> Dict[str, Any]:
    """
    Computes NDVI Change and Percentage Change safely, classifying vegetation trend.
    Never treats a single NDVI decline as confirmed crop disease.
    """
    if current_ndvi is None or previous_ndvi is None:
        return {
            "ndvi_change": None,
            "percentage_change": None,
            "trend": "Insufficient Satellite Data",
        }

    change = round(float(current_ndvi) - float(previous_ndvi), 4)
    if abs(float(previous_ndvi)) < 1e-6:
        pct_change = None
    else:
        pct_change = round((change / abs(float(previous_ndvi))) * 100.0, 2)

    if change <= -0.15:
        trend = "Sudden vegetation decline"
    elif change <= -0.05:
        trend = "Gradual vegetation decline"
    elif change >= 0.08:
        trend = "Vegetation improvement"
    else:
        trend = "Stable vegetation"

    return {
        "ndvi_change": change,
        "percentage_change": pct_change,
        "trend": trend,
    }


class CropHealthMonitorService:
    """Parcel-level Satellite Crop Health Monitoring & Historical Comparison Service."""

    def get_parcel_health(self, parcel_id: str, days_back: int = 30) -> Dict[str, Any]:
        sat = satellite_data_service.fetch_parcel_observations(parcel_id, days_back=days_back)
        obs = sat.get("observations", [])
        if not obs:
            return {
                "status": sat.get("status", "unavailable"),
                "parcel_id": parcel_id,
                "survey_number": sat.get("survey_number"),
                "village": sat.get("village"),
                "district": sat.get("district"),
                "crop_name": sat.get("crop_name"),
                "parcel_area_sqm": sat.get("parcel_area_sqm"),
                "source": sat.get("source"),
                "data_freshness": sat.get("data_freshness", "unavailable"),
                "requires_configuration": sat.get("requires_configuration", False),
                "message": sat.get("message", "Satellite data currently unavailable."),
                "current_observation": None,
                "previous_observation": None,
                "comparison": compare_ndvi_observations(None, None),
                "health_classification": "Insufficient Satellite Data",
                "history": [],
            }

        latest = obs[0]
        prev = obs[1] if len(obs) > 1 else None
        comp = compare_ndvi_observations(
            latest.get("mean_ndvi"),
            prev.get("mean_ndvi") if prev else None,
        )
        health = classify_vegetation_health(
            latest.get("mean_ndvi"),
            sat.get("crop_name"),
            latest.get("cloud_coverage_pct"),
        )

        return {
            "status": "success",
            "parcel_id": parcel_id,
            "survey_number": sat.get("survey_number"),
            "village": sat.get("village"),
            "district": sat.get("district"),
            "crop_name": sat.get("crop_name"),
            "parcel_area_sqm": sat.get("parcel_area_sqm"),
            "source": sat.get("source"),
            "data_freshness": sat.get("data_freshness"),
            "current_observation": latest,
            "previous_observation": prev,
            "comparison": comp,
            "health_classification": health["classification"],
            "thresholds_used": health.get("thresholds_used"),
            "history": obs,
        }

    def get_health_map(self, district: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
        from app.services.crop_monitoring_service import crop_monitoring_service
        from app.services.planetary_computer_service import planetary_computer_service
        records = crop_monitoring_service.filter_records(district=district)[:limit]
        items = []
        for r in records:
            s_no = r["survey_number"]
            cached = planetary_computer_service._cache.get(s_no) or satellite_data_service._cache.get(s_no, [])
            latest = cached[0] if cached else None
            items.append({
                "survey_number": s_no,
                "village": r["village_name"],
                "district": r["district"],
                "crop_name": r["crop_name"],
                "lat": r["latitude"],
                "lng": r["longitude"],
                "latest_ndvi": latest["mean_ndvi"] if latest else None,
                "latest_ndmi": latest.get("mean_ndmi") if latest else None,
                "observation_date": latest["observation_date"] if latest else None,
                "health_classification": latest["health_classification"] if latest else "Insufficient Satellite Data",
            })
        return {
            "total": len(items),
            "provider": "Microsoft Planetary Computer (Sentinel-2 L2A)",
            "items": items,
        }


crop_health_monitor_service = CropHealthMonitorService()
