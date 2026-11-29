import json
import math
import requests
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from app.db.database import db
from app.services.soil_service import soil_service
from app.services.crop_health_monitor_service import crop_health_monitor_service
from app.services.weather_service import weather_service


# FAO-56 / TNAU reference Crop Coefficients (Kc) by crop & growth stage
CROP_KC_TABLE: Dict[str, Dict[str, float]] = {
    "Rice (Paddy)": {"initial": 1.05, "vegetation": 1.15, "tillering": 1.15, "flowering": 1.20, "harvest": 0.90},
    "Maize": {"initial": 0.40, "vegetation": 0.85, "flowering": 1.20, "harvest": 0.60},
    "Banana": {"initial": 0.50, "vegetation": 0.85, "flowering": 1.10, "full growth": 1.10},
    "Sugarcane": {"initial": 0.45, "vegetation": 0.95, "full growth": 1.25, "harvest": 0.75},
    "Coconut": {"initial": 0.80, "vegetation": 0.90, "full growth": 0.95},
    "Groundnut": {"initial": 0.45, "vegetation": 0.75, "flowering": 1.15, "harvest": 0.60},
    "Diploid Cotton (Paruththi)": {"initial": 0.35, "vegetation": 0.75, "flowering": 1.15, "harvest": 0.65},
    "Sorghum": {"initial": 0.35, "vegetation": 0.70, "flowering": 1.05, "harvest": 0.55},
}

# Configurable initial indicator weights (documented assumptions, not claimed as universal calibrated models)
DEFAULT_STRESS_WEIGHTS = {
    "rainfall_deficit": 0.35,
    "forecast_dryness": 0.20,
    "et0_heat_stress": 0.20,
    "soil_retention": 0.15,
    "satellite_moisture": 0.10,
}


class WaterStressService:
    """
    Parcel-level Intelligent Water Stress Assessment Engine.
    Combines live Open-Meteo (historical rainfall + ET0 + 7d forecast), Soil Health Card,
    crop stage Kc, and Sentinel-2 NDMI/NDVI (when available).
    """

    _water_cache: Dict[str, Dict[str, Any]] = {}
    _cache_file = Path(__file__).resolve().parent.parent.parent / "cache" / "water_telemetry_cache.json"

    @classmethod
    def _load_cache(cls):
        if not cls._water_cache and cls._cache_file.exists():
            try:
                with open(cls._cache_file, "r", encoding="utf-8") as f:
                    cls._water_cache = json.load(f)
            except Exception:
                pass

    @classmethod
    def _save_cache(cls):
        try:
            cls._cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(cls._cache_file, "w", encoding="utf-8") as f:
                json.dump(cls._water_cache, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @classmethod
    def _fetch_open_meteo_water_telemetry(cls, lat: float, lon: float) -> Optional[Dict[str, Any]]:
        cls._load_cache()
        cell_key = f"{round(float(lat), 2)}:{round(float(lon), 2)}"
        cached_entry = cls._water_cache.get(cell_key)
        if cached_entry:
            try:
                age_sec = (datetime.now(timezone.utc) - datetime.fromisoformat(cached_entry["retrieved_at"])).total_seconds()
                if age_sec <= 1800:  # 30-min fresh cache
                    return cached_entry
            except Exception:
                pass

        headers = {"User-Agent": "FarmWise-AI-Platform/1.0 (Agriculture-Intelligence; Contact: admin@farmwise.ai)"}
        for attempt in range(2):
            try:
                resp = requests.get(
                    "https://api.open-meteo.com/v1/forecast",
                    headers=headers,
                    params={
                        "latitude": round(float(lat), 4),
                        "longitude": round(float(lon), 4),
                        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
                        "daily": "precipitation_sum,et0_fao_evapotranspiration,temperature_2m_max,temperature_2m_min",
                        "past_days": 14,
                        "forecast_days": 7,
                        "timezone": "auto",
                    },
                    timeout=15.0,
                )
                if resp.status_code != 200:
                    print(f"[WARN] Open-Meteo water telemetry HTTP {resp.status_code} on attempt {attempt+1}")
                    time.sleep(0.8 * (attempt + 1))
                    continue
                data = resp.json()
                daily = data.get("daily", {})
                times = daily.get("time", [])
                precips = daily.get("precipitation_sum", [])
                et0s = daily.get("et0_fao_evapotranspiration", [])
                tmax = daily.get("temperature_2m_max", [])

                past_count = max(0, len(times) - 7)
                past_7d_rain = round(sum(float(x or 0) for x in precips[max(0, past_count - 7):past_count]), 2)
                past_14d_rain = round(sum(float(x or 0) for x in precips[:past_count]), 2)
                forecast_7d_rain = round(sum(float(x or 0) for x in precips[past_count:]), 2)

                valid_et0 = [float(x) for x in et0s[:past_count] if x is not None]
                if not valid_et0:
                    valid_et0 = [float(x) for x in et0s if x is not None]
                mean_et0 = round(sum(valid_et0) / len(valid_et0), 2) if valid_et0 else None
                recent_et0_7d = round(sum(float(x or 0) for x in et0s[max(0, past_count - 7):past_count]), 2)

                cur = data.get("current", {})
                result = {
                    "available": True,
                    "source": "Open-Meteo Agro-Met API (Live)",
                    "temperature_c": cur.get("temperature_2m"),
                    "humidity_pct": cur.get("relative_humidity_2m"),
                    "wind_speed_kmh": cur.get("wind_speed_10m"),
                    "recent_7d_rainfall_mm": past_7d_rain,
                    "recent_14d_rainfall_mm": past_14d_rain,
                    "forecast_7d_rainfall_mm": forecast_7d_rain,
                    "mean_daily_et0_mm": mean_et0,
                    "recent_7d_et0_mm": recent_et0_7d,
                    "max_temp_7d_c": max([float(x) for x in tmax[past_count:] if x is not None], default=None),
                    "daily_series": [
                        {
                            "date": times[i],
                            "rain_mm": precips[i] if i < len(precips) else 0.0,
                            "et0_mm": et0s[i] if i < len(et0s) else None,
                        }
                        for i in range(len(times))
                    ],
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                }
                cls._water_cache[cell_key] = result
                cls._save_cache()
                return result
            except Exception as e:
                print(f"[WARN] Open-Meteo water telemetry attempt {attempt+1} error: {e}")
                time.sleep(0.8 * (attempt + 1))

        # Fallback 1: Lighter Open-Meteo forecast-only request (no past_days archive query)
        try:
            resp = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                headers=headers,
                params={
                    "latitude": round(float(lat), 4),
                    "longitude": round(float(lon), 4),
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
                    "daily": "precipitation_sum,et0_fao_evapotranspiration,temperature_2m_max,temperature_2m_min",
                    "forecast_days": 7,
                    "timezone": "auto",
                },
                timeout=12.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                daily = data.get("daily", {})
                times = daily.get("time", [])
                precips = daily.get("precipitation_sum", [])
                et0s = daily.get("et0_fao_evapotranspiration", [])
                tmax = daily.get("temperature_2m_max", [])
                valid_et0 = [float(x) for x in et0s if x is not None]
                mean_et0 = round(sum(valid_et0) / len(valid_et0), 2) if valid_et0 else None
                forecast_7d_rain = round(sum(float(x or 0) for x in precips), 2)
                cur = data.get("current", {})
                result = {
                    "available": True,
                    "source": "Open-Meteo Forecast API (Live)",
                    "temperature_c": cur.get("temperature_2m"),
                    "humidity_pct": cur.get("relative_humidity_2m"),
                    "wind_speed_kmh": cur.get("wind_speed_10m"),
                    "recent_7d_rainfall_mm": float(cur.get("precipitation") or 0.0),
                    "recent_14d_rainfall_mm": float(cur.get("precipitation") or 0.0),
                    "forecast_7d_rainfall_mm": forecast_7d_rain,
                    "mean_daily_et0_mm": mean_et0,
                    "recent_7d_et0_mm": round(mean_et0 * 7.0, 2) if mean_et0 is not None else None,
                    "max_temp_7d_c": max([float(x) for x in tmax if x is not None], default=None),
                    "daily_series": [
                        {
                            "date": times[i],
                            "rain_mm": precips[i] if i < len(precips) else 0.0,
                            "et0_mm": et0s[i] if i < len(et0s) else None,
                        }
                        for i in range(len(times))
                    ],
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                }
                cls._water_cache[cell_key] = result
                cls._save_cache()
                return result
        except Exception as e:
            print(f"[WARN] Open-Meteo forecast-only fallback error: {e}")

        # Fallback 2: Use live WeatherService + FAO-56 Hargreaves-Samani ET0 estimation
        try:
            w = weather_service.get_weather(lat, lon)
            if w and w.forecast_7d:
                doy = datetime.now(timezone.utc).timetuple().tm_yday
                lat_rad = math.radians(float(lat))
                dr = 1.0 + 0.033 * math.cos(2.0 * math.pi * doy / 365.0)
                delta = 0.409 * math.sin(2.0 * math.pi * doy / 365.0 - 1.39)
                ws = math.acos(max(-1.0, min(1.0, -math.tan(lat_rad) * math.tan(delta))))
                ra_mj = (24.0 * 60.0 / math.pi) * 0.0820 * dr * (
                    ws * math.sin(lat_rad) * math.sin(delta) + math.cos(lat_rad) * math.cos(delta) * math.sin(ws)
                )
                ra_mm = ra_mj * 0.408
                daily_et0s: List[float] = []
                series = []
                for day in w.forecast_7d:
                    tdiff = max(0.5, float(day.max_temp) - float(day.min_temp))
                    tmean = (float(day.max_temp) + float(day.min_temp)) / 2.0
                    et0_d = round(0.0023 * (tmean + 17.8) * math.sqrt(tdiff) * ra_mm, 2)
                    daily_et0s.append(et0_d)
                    series.append({"date": day.date, "rain_mm": float(day.rain_mm or 0.0), "et0_mm": et0_d})
                mean_et0 = round(sum(daily_et0s) / len(daily_et0s), 2) if daily_et0s else 4.5
                forecast_7d_rain = round(sum(float(d.rain_mm or 0.0) for d in w.forecast_7d), 2)
                result = {
                    "available": True,
                    "source": "Open-Meteo Live Weather + FAO-56 Hargreaves ET0",
                    "temperature_c": float(w.temperature),
                    "humidity_pct": int(w.humidity),
                    "wind_speed_kmh": float(w.wind_speed),
                    "recent_7d_rainfall_mm": float(w.precipitation_mm or 0.0),
                    "recent_14d_rainfall_mm": float(w.precipitation_mm or 0.0),
                    "forecast_7d_rainfall_mm": forecast_7d_rain,
                    "mean_daily_et0_mm": mean_et0,
                    "recent_7d_et0_mm": round(mean_et0 * 7.0, 2),
                    "max_temp_7d_c": max(float(d.max_temp) for d in w.forecast_7d),
                    "daily_series": series,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                }
                cls._water_cache[cell_key] = result
                cls._save_cache()
                return result
        except Exception as e:
            print(f"[WARN] WeatherService Hargreaves ET0 fallback error: {e}")

        if cached_entry:
            fallback = dict(cached_entry)
            fallback["source"] = "Open-Meteo Agro-Met API (Cached)"
            return fallback
        return None

    @staticmethod
    def _lookup_kc(crop_name: Optional[str], stage: Optional[str]) -> Optional[float]:
        if not crop_name or crop_name not in CROP_KC_TABLE:
            return None
        stage_map = CROP_KC_TABLE[crop_name]
        s_low = (stage or "").strip().lower()
        for k, v in stage_map.items():
            if k in s_low or s_low in k:
                return v
        return stage_map.get("vegetation") or list(stage_map.values())[0]

    def assess_parcel_water_stress(
        self,
        parcel_id: str,
        weights: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        db.load_data()
        parcel = db.get_parcel(parcel_id)
        if not parcel:
            return {
                "status": "not_found",
                "parcel_id": parcel_id,
                "risk_classification": "Insufficient Data",
                "message": f"Parcel '{parcel_id}' not found.",
            }

        active_weights = weights or DEFAULT_STRESS_WEIGHTS
        weather = self._fetch_open_meteo_water_telemetry(parcel.latitude, parcel.longitude)
        soil = parcel.soil_profile or soil_service.get_soil_profile(parcel.survey_number, parcel.district or "Tenkasi", parcel.recorded_crop)
        sat_health = crop_health_monitor_service.get_parcel_health(parcel_id)

        if not weather:
            return {
                "status": "unavailable",
                "parcel_id": parcel_id,
                "survey_number": parcel.survey_number,
                "village": parcel.village_name,
                "district": parcel.district,
                "risk_classification": "Insufficient Data",
                "message": "Live weather & evapotranspiration data currently unavailable.",
                "missing_indicators": ["Open-Meteo weather & ET0"],
            }

        kc = self._lookup_kc(parcel.recorded_crop, parcel.recorded_stage)
        etc_daily_mm = round(weather["mean_daily_et0_mm"] * kc, 2) if (weather["mean_daily_et0_mm"] and kc) else None

        # Soil water-holding heuristic from Soil Health Card texture
        texture = (getattr(soil, "soil_texture", "") or getattr(soil, "soil_type", "")).lower()
        if "sand" in texture or "laterite" in texture or "gravel" in texture:
            soil_retention_risk = 75
            soil_retention_label = "Low water-holding capacity (Sandy/Laterite)"
        elif "clay" in texture or "black" in texture:
            soil_retention_risk = 30
            soil_retention_label = "High water-holding capacity (Clayey/Black)"
        else:
            soil_retention_risk = 50
            soil_retention_label = "Moderate water-holding capacity (Loam)"

        # Rainfall deficit vs 7-day ET0 (or ETc) demand
        demand_7d = (etc_daily_mm * 7.0) if etc_daily_mm else weather["recent_7d_et0_mm"]
        rain_7d = weather["recent_7d_rainfall_mm"]
        rainfall_deficit_mm = round(max(0.0, demand_7d - rain_7d), 2) if demand_7d is not None else None

        rain_deficit_score = (
            min(100, int((rainfall_deficit_mm / max(10.0, demand_7d)) * 100))
            if (rainfall_deficit_mm is not None and demand_7d)
            else 50
        )
        forecast_dry_score = 85 if weather["forecast_7d_rainfall_mm"] < 5.0 else (45 if weather["forecast_7d_rainfall_mm"] < 20.0 else 10)
        temp_c = weather.get("temperature_c") or 29.0
        et0_heat_score = min(100, max(15, int((temp_c - 22.0) * 6.0)))

        # Satellite NDMI integration (optional, never fabricated)
        latest_sat = sat_health.get("current_observation")
        ndmi_val = latest_sat.get("mean_ndmi") if latest_sat else None
        ndvi_val = latest_sat.get("mean_ndvi") if latest_sat else None
        missing_indicators: List[str] = []

        if ndmi_val is not None:
            sat_moisture_score = 85 if ndmi_val < 0.05 else (55 if ndmi_val < 0.20 else 20)
            used_weights = active_weights
        else:
            missing_indicators.append("Sentinel-2 NDMI/NDVI (satellite credentials or clear scene unavailable)")
            # Re-normalize remaining weights without fabricating NDMI
            rem = 1.0 - active_weights["satellite_moisture"]
            used_weights = {k: (v / rem if k != "satellite_moisture" else 0.0) for k, v in active_weights.items()}
            sat_moisture_score = 0

        risk_score = int(round(
            rain_deficit_score * used_weights["rainfall_deficit"]
            + forecast_dry_score * used_weights["forecast_dryness"]
            + et0_heat_score * used_weights["et0_heat_stress"]
            + soil_retention_risk * used_weights["soil_retention"]
            + sat_moisture_score * used_weights["satellite_moisture"]
        ))

        if risk_score >= 70:
            risk_class = "High Water Stress Risk"
        elif risk_score >= 48:
            risk_class = "Moderate Water Stress Risk"
        elif risk_score >= 25:
            risk_class = "Low Water Stress Risk"
        else:
            risk_class = "Normal"

        contributing_indicators = [
            f"Recent 7-day rainfall: {rain_7d} mm vs estimated 7-day ET demand ({round(demand_7d, 1) if demand_7d else 'N/A'} mm)",
            f"7-day forecast rainfall: {weather['forecast_7d_rainfall_mm']} mm",
            f"Ambient temperature: {temp_c}°C, Humidity: {weather.get('humidity_pct')}%",
            f"Soil retention: {soil_retention_label}",
        ]
        if ndmi_val is not None:
            contributing_indicators.append(f"Sentinel-2 NDMI: {ndmi_val} (vegetation moisture-related indicator, not direct soil moisture)")

        return {
            "status": "success",
            "parcel_id": parcel_id,
            "survey_number": parcel.survey_number,
            "village": parcel.village_name,
            "district": parcel.district,
            "crop_name": parcel.recorded_crop,
            "crop_stage": parcel.recorded_stage,
            "kc_used": kc,
            "etc_daily_mm": etc_daily_mm,
            "weather": weather,
            "soil_summary": {
                "soil_type": soil.soil_type,
                "soil_texture": soil.soil_texture,
                "ph": soil.ph,
                "retention_profile": soil_retention_label,
            },
            "satellite_indices": {
                "ndmi": ndmi_val,
                "ndvi": ndvi_val,
                "observation_date": latest_sat.get("observation_date") if latest_sat else None,
                "cloud_coverage_pct": latest_sat.get("cloud_coverage_pct") if latest_sat else None,
                "data_freshness": sat_health.get("data_freshness", "unavailable"),
            },
            "rainfall_deficit_7d_mm": rainfall_deficit_mm,
            "water_stress_score": risk_score,
            "risk_classification": risk_class,
            "weights_used": used_weights,
            "contributing_indicators": contributing_indicators,
            "missing_indicators": missing_indicators,
            "data_sources": [weather["source"], "FarmWise Soil Health Card", sat_health.get("source") or "Sentinel-2 (Unavailable)"],
        }


water_stress_service = WaterStressService()
