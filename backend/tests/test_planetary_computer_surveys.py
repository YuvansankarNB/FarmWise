import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


@pytest.mark.parametrize("survey_no", ["1342", "1112", "386"])
def test_planetary_computer_and_water_stress_across_surveys(survey_no):
    r = client.get(f"/api/geospatial/parcel/{survey_no}/intelligence")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "success"

    sat = data["satellite_health"]
    assert "Copernicus" not in (sat.get("source") or ""), f"Old Copernicus source returned: {sat}"
    assert "Planetary Computer" in (sat.get("source") or "")
    assert sat["status"] == "success"
    assert len(sat["history"]) >= 1
    cur = sat["current_observation"]
    assert cur["mean_ndvi"] is not None
    assert cur["mean_ndmi"] is not None

    ws = data["water_stress"]
    assert ws["status"] == "success"
    assert ws["risk_classification"] in {
        "Normal", "Low Water Stress Risk", "Moderate Water Stress Risk", "High Water Stress Risk"
    }
    assert ws["weather"]["mean_daily_et0_mm"] is not None
    assert ws["satellite_indices"]["ndmi"] is not None
    assert data["irrigation_advisory"]["recommendation_en"]
    assert data["irrigation_advisory"]["recommendation_ta"]
