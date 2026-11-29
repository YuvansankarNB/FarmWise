import numpy as np
from fastapi.testclient import TestClient
from app.main import app
from app.services.vegetation_index_service import (
    compute_ndvi_stats,
    compute_ndmi_stats,
    classify_vegetation_health,
)
from app.services.crop_health_monitor_service import compare_ndvi_observations
from app.services.geospatial_alert_service import GeospatialAlertService
from app.services.irrigation_advisory_service import irrigation_advisory_service

client = TestClient(app)


def test_ndvi_and_ndmi_with_cloud_masking_and_invalid_pixels():
    # 2x2 grid: 1 valid healthy pixel, 1 cloud pixel (SCL=9), 1 NaN pixel, 1 zero-denom pixel
    b04 = np.array([[0.10, 0.20], [np.nan, 0.0]])
    b08 = np.array([[0.50, 0.25], [0.40, 0.0]])
    b11 = np.array([[0.20, 0.30], [np.nan, 0.0]])
    scl = np.array([[4, 9], [4, 4]])  # pixel (0,1) is cloud high prob (9)

    ndvi = compute_ndvi_stats(b04, b08, scl_mask=scl)
    assert ndvi["valid"] is True
    assert ndvi["valid_pixel_count"] == 1
    assert ndvi["cloud_coverage_pct"] == 25.0
    # (0.50 - 0.10) / (0.50 + 0.10) = 0.6667
    assert abs(ndvi["mean_ndvi"] - 0.6667) < 1e-3

    ndmi = compute_ndmi_stats(b08, b11, scl_mask=scl)
    assert ndmi["valid"] is True
    # (0.50 - 0.20) / (0.50 + 0.20) = 0.4286
    assert abs(ndmi["mean_ndmi"] - 0.4286) < 1e-3


def test_all_cloudy_returns_insufficient_observations():
    b04 = np.array([[0.2, 0.2], [0.2, 0.2]])
    b08 = np.array([[0.5, 0.5], [0.5, 0.5]])
    scl = np.array([[9, 9], [8, 10]])
    res = compute_ndvi_stats(b04, b08, scl_mask=scl)
    assert res["valid"] is False
    assert res["valid_pixel_count"] == 0
    assert res["cloud_coverage_pct"] == 100.0


def test_crop_specific_ndvi_classification():
    # 0.50 is Healthy for Sorghum (healthy_min=0.45) but Moderate for Rice (healthy_min=0.55)
    c_sorghum = classify_vegetation_health(0.50, "Sorghum", cloud_coverage_pct=5.0)
    c_rice = classify_vegetation_health(0.50, "Rice (Paddy)", cloud_coverage_pct=5.0)
    assert c_sorghum["classification"] == "Healthy Vegetation"
    assert c_rice["classification"] == "Moderate Vegetation"

    c_cloudy = classify_vegetation_health(0.65, "Rice (Paddy)", cloud_coverage_pct=60.0)
    assert c_cloudy["classification"] == "Insufficient Satellite Data"


def test_historical_ndvi_comparison_safe_zero():
    dec = compare_ndvi_observations(0.38, 0.72)
    assert dec["ndvi_change"] == -0.34
    assert dec["trend"] == "Sudden vegetation decline"

    zero_prev = compare_ndvi_observations(0.45, 0.0)
    assert zero_prev["ndvi_change"] == 0.45
    assert zero_prev["percentage_change"] is None


def test_duplicate_alert_prevention_and_officer_workflow(tmp_path):
    svc = GeospatialAlertService()
    svc.store_file = tmp_path / "alerts.json"
    svc.alerts = {}
    svc.audit_log = []

    a1 = svc.create_alert_if_needed(
        parcel_id="1342", survey_number="1342", village="Sivagiri", district="Tenkasi",
        crop_name="Coconut", alert_type="vegetation_decline", observation_date="2026-11-29",
        priority="High", summary="Drop", evidence={"ndvi_change": -0.34}
    )
    a2 = svc.create_alert_if_needed(
        parcel_id="1342", survey_number="1342", village="Sivagiri", district="Tenkasi",
        crop_name="Coconut", alert_type="vegetation_decline", observation_date="2026-11-29",
        priority="High", summary="Drop", evidence={"ndvi_change": -0.34}
    )
    assert a1["alert_id"] == a2["alert_id"]
    assert len(svc.alerts) == 1

    updated = svc.update_alert_status(a1["alert_id"], status="Field Inspection Required", notes="Dispatching officer")
    assert updated["status"] == "Field Inspection Required"
    assert len(svc.audit_log) == 1


def test_missing_weather_irrigation_advisory():
    adv = irrigation_advisory_service.generate_advisory({"risk_classification": "Insufficient Data"})
    assert "Insufficient" in adv["recommendation_en"]
    assert "போதுமான தரவு இல்லை" in adv["recommendation_ta"]


def test_satellite_water_and_geospatial_api_endpoints():
    r_sat = client.get("/api/satellite/parcel/1342")
    assert r_sat.status_code == 200
    assert r_sat.json()["status"] in {"unavailable", "cached", "success"}

    r_hist = client.get("/api/satellite/parcel/1342/history")
    assert r_hist.status_code == 200 and "history" in r_hist.json()

    r_map = client.get("/api/satellite/health-map?district=Tenkasi&limit=10")
    assert r_map.status_code == 200 and r_map.json()["total"] == 10

    r_ws = client.get("/api/water-stress/parcel/1342")
    assert r_ws.status_code == 200
    ws = r_ws.json()
    assert ws["risk_classification"] in {
        "Normal", "Low Water Stress Risk", "Moderate Water Stress Risk", "High Water Stress Risk", "Insufficient Data"
    }
    assert "irrigation_advisory" in ws

    r_uni = client.get("/api/geospatial/parcel/1342/intelligence")
    assert r_uni.status_code == 200 and r_uni.json()["status"] == "success"

    r_alt = client.get("/api/water-stress/alerts")
    assert r_alt.status_code == 200

    r_ana = client.get("/api/water-stress/analytics")
    assert r_ana.status_code == 200
