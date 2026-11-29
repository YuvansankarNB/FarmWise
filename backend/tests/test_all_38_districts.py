import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.services.tn_districts_registry import TN_38_DISTRICTS

client = TestClient(app)

INTERNAL_DISTRICTS = {"Tenkasi", "Thoothukudi"}


def test_all_38_districts_registered():
    resp = client.get("/api/admin/districts")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_districts"] == 38
    names = {d["district"] for d in data["districts"]}
    expected = {d["district"] for d in TN_38_DISTRICTS}
    assert names == expected

    for d in data["districts"]:
        if d["district"] in INTERNAL_DISTRICTS:
            assert d["has_internal_dataset"] is True
            assert d["internal_record_count"] > 0
        else:
            assert d["has_internal_dataset"] is False
            assert d["internal_record_count"] == 0


@pytest.mark.parametrize("district_obj", TN_38_DISTRICTS, ids=[d["district"] for d in TN_38_DISTRICTS])
def test_every_district_gis_layers_and_paddy_filter(district_obj):
    district = district_obj["district"]

    # 1. Parcel markers query with paddy filter must never crash even if 0 parcels exist
    m_resp = client.get(
        "/api/admin/crop-monitoring/markers",
        params={"district": district, "crop": "Rice (Paddy)", "limit": 50},
    )
    assert m_resp.status_code == 200
    m_data = m_resp.json()
    if district in INTERNAL_DISTRICTS:
        assert m_data["total_matches"] > 0
    else:
        assert m_data["total_matches"] == 0
        assert m_data["markers"] == []

    # 2. District intelligence GIS layers must resolve every district centroid
    i_resp = client.get(
        f"/api/admin/districts/{district}/intelligence",
        params={"categories": "gis_layers", "crop": "Rice (Paddy)"},
    )
    assert i_resp.status_code == 200
    i_data = i_resp.json()
    assert i_data["status"] == "success"
    assert i_data["district_info"]["district"] == district
    gis = i_data["categories"]["gis_layers"]
    assert gis["verification_status"] == "source_validated"
    assert gis["data"]["has_internal_cadastral"] is (district in INTERNAL_DISTRICTS)


def test_tiruvallur_missing_paddy_parcels_honest_fallback():
    # Specific check for Tiruvallur where no internal paddy parcels exist
    m_resp = client.get(
        "/api/admin/crop-monitoring/markers",
        params={"district": "Tiruvallur", "crop": "Rice (Paddy)"},
    )
    assert m_resp.status_code == 200
    assert m_resp.json()["total_matches"] == 0
    assert m_resp.json()["markers"] == []

    # Intelligence endpoint checks DB first, then external without fabricating paddy parcels
    i_resp = client.get(
        "/api/admin/districts/Tiruvallur/intelligence",
        params={"categories": "crop_statistics,weather,soil,disease_reports,land_records", "crop": "Rice (Paddy)"},
    )
    assert i_resp.status_code == 200
    cats = i_resp.json()["categories"]
    assert cats["weather"]["freshness"] in {"live", "cached", "unavailable"}
    assert cats["soil"]["freshness"] == "unavailable"
    assert cats["disease_reports"]["freshness"] == "unavailable"
    assert cats["land_records"]["verification_status"] == "requires_authorization"

    # Chatbot query for Tiruvallur paddy
    c_resp = client.post(
        "/api/admin/gis-chat",
        json={"command": "Show paddy cultivation in Tiruvallur", "language": "en"},
    )
    assert c_resp.status_code == 200
    c_data = c_resp.json()
    assert c_data["action"] == "district_intelligence"
    assert "Tiruvallur" in c_data["reply"]
