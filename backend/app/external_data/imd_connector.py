import os
from typing import Any, Dict
from app.external_data.base_connector import BaseExternalConnector
from app.services.data_normalization_service import normalize_record
from app.services.data_cache_service import data_cache_service
from app.services.weather_service import weather_service
from app.services.tn_districts_registry import resolve_tn_district


class IMDWeatherConnector(BaseExternalConnector):
    """
    Weather Connector:
    - Checks IMD authorized endpoint if IMD_API_URL & IMD_API_KEY are configured.
    - Falls back to live Open-Meteo API using the district's official centroid coordinates
      (explicitly labeled as Open-Meteo, never misrepresented as IMD).
    """
    source_name = "Open-Meteo Agro-Met API (IMD Fallback)"
    source_url = "https://mausam.imd.gov.in/"
    category = "weather"

    def fetch_district_weather(self, district: str) -> Dict[str, Any]:
        dist_info = resolve_tn_district(district)
        if not dist_info:
            return self.unavailable_response(district, f"Unknown Tamil Nadu district: {district}")

        # 1. Check authorized IMD API if configured
        imd_url = os.getenv("IMD_API_URL", "").strip()
        imd_key = os.getenv("IMD_API_KEY", "").strip()
        if imd_url and imd_key:
            raw = self._http_get_json(
                imd_url,
                params={"district": dist_info["district"]},
                headers={"Authorization": f"Bearer {imd_key}"},
                timeout=5.0,
            )
            if raw and isinstance(raw, dict):
                res = normalize_record(
                    district=dist_info["district"],
                    category="weather",
                    data=raw,
                    source="IMD (India Meteorological Department)",
                    source_url="https://mausam.imd.gov.in/",
                    data_period="Current 7-day forecast",
                    geographic_coverage="district",
                    freshness="live",
                    verification_status="source_validated",
                )
                data_cache_service.put_cached(dist_info["district"], "weather", res)
                return res

        # 2. Live Open-Meteo API for district centroid (verified public API, no key required)
        try:
            w = weather_service.get_weather(dist_info["lat"], dist_info["lon"])
            res = normalize_record(
                district=dist_info["district"],
                category="weather",
                data={
                    "temperature_c": w.temperature,
                    "humidity_pct": w.humidity,
                    "wind_speed_kmh": w.wind_speed,
                    "precipitation_mm": w.precipitation_mm,
                    "condition": w.weather_condition,
                    "spray_recommendation": w.spray_recommendation,
                    "irrigation_urgency": w.irrigation_urgency,
                    "forecast_7d": [f.model_dump() for f in w.forecast_7d[:5]],
                    "imd_note": "IMD Mausam official JSON API requires institutional authorization; live telemetry retrieved from Open-Meteo."
                },
                source="Open-Meteo Agro-Met API (IMD API unauthorized)",
                source_url="https://api.open-meteo.com/v1/forecast",
                data_period="Live + 5-day forecast",
                geographic_coverage="district",
                freshness="live" if "Fallback" not in w.weather_condition else "cached",
                verification_status="source_validated",
            )
            data_cache_service.put_cached(dist_info["district"], "weather", res)
            return res
        except Exception as e:
            return self.unavailable_response(
                district=dist_info["district"],
                reason=f"Weather service unavailable for {dist_info['district']}: {e}",
            )
