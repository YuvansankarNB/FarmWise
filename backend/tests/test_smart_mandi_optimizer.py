import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.services.mandi_optimizer_service import mandi_optimizer_service
from app.services.mandi_price_service import mandi_price_service

client = TestClient(app)


def test_unit_transport_cost_mode_a_and_mode_b():
    # Mode B: distance_rate (round trip)
    res_b = mandi_optimizer_service.calculate_transport_cost(
        road_distance_km=50.0,
        vehicle_type="mini_truck",
        transport_mode="distance_rate",
        rate_per_km=22.0,
        fixed_charges_inr=350.0,
        include_return_journey=True,
        loading_unloading_inr=400.0,
        weighbridge_fee_inr=60.0,
        market_fee_inr=460.0,
        other_expenses_inr=150.0,
    )
    assert res_b["status"] == "ok"
    assert res_b["freight_cost_inr"] == 2550.0  # 50 * 22 * 2 + 350
    assert res_b["total_expenses_inr"] == 3620.0  # 2550 + 400 + 60 + 460 + 150

    # Mode A: total quotation
    res_a = mandi_optimizer_service.calculate_transport_cost(
        road_distance_km=50.0,
        vehicle_type="truck",
        transport_mode="quotation",
        total_quotation_inr=1800.0,
        loading_unloading_inr=300.0,
    )
    assert res_a["status"] == "ok"
    assert res_a["freight_cost_inr"] == 1800.0
    assert res_a["total_expenses_inr"] == 2100.0

    # Missing road distance in Mode B must NOT silently fabricate cost
    res_missing = mandi_optimizer_service.calculate_transport_cost(
        road_distance_km=None,
        transport_mode="distance_rate",
    )
    assert res_missing["status"] == "unavailable"
    assert res_missing["freight_cost_inr"] is None


def test_unit_price_normalization_and_freshness():
    # Missing modal_price should compute midpoint of min & max
    norm = mandi_price_service._normalize_record(
        raw={"t": "2025-10-30", "p_min": 2000, "p_max": 2600, "p_modal": 0},
        market_name="Tenkasi Regulated Market (APMC)",
        district_name="Tenkasi",
        commodity_name="Paddy(Dhan)(Common)",
        source_label="CEDA Ashoka AgMarkNet API",
    )
    assert norm is not None
    assert norm["modal_price"] == 2300.0
    assert norm["unit"] == "INR/quintal"
    assert norm["arrival_date"] == "2025-10-30"
    assert norm["is_stale"] is True


def test_integration_real_parcel_1112_recommendations_and_osrm():
    # 1. Verified mandis
    r_mandis = client.get("/api/market/mandis")
    assert r_mandis.status_code == 200
    assert r_mandis.json()["count"] >= 5

    # 2. Live recommendations for Survey #1112 (Tenkasi, Rice (Paddy), 20 quintals)
    payload = {
        "crop_name": "Rice (Paddy)",
        "quantity_quintals": 20,
        "origin_lat": 8.98,
        "origin_lon": 77.31,
        "survey_number": "1112",
        "farmer_district": "Tenkasi",
        "vehicle_type": "mini_truck",
        "transport_mode": "distance_rate",
        "include_return_journey": True,
        "loading_unloading_inr": 400,
        "other_expenses_inr": 150,
    }
    r_rec = client.post("/api/market/recommendations", json=payload)
    assert r_rec.status_code == 200
    data = r_rec.json()
    assert data["status"] == "success"
    assert len(data["mandis"]) >= 3
    rec = data["recommended_mandi"]
    assert rec is not None
    assert rec["price"]["modal_price"] > 0
    assert rec["price"]["arrival_date"]
    assert "CEDA" in rec["price"]["source"]
    assert rec["route"]["route_status"] == "ok"
    assert rec["route"]["road_distance_km"] > 0
    assert len(rec["route"]["geometry_latlng"]) >= 2
    assert rec["estimated_net_realization_inr"] is not None

    # Verify ranked descending by estimated_net_realization_inr
    nets = [m["estimated_net_realization_inr"] for m in data["mandis"] if m["estimated_net_realization_inr"] is not None]
    assert nets == sorted(nets, reverse=True)

    # 3. Print sample real output for verification log
    print(f"\n[LIVE MANDI] Top: {rec['market_name']} ({rec['district']}) | Modal: INR {rec['price']['modal_price']} ({rec['price']['arrival_date']}) | Road: {rec['route']['road_distance_km']} km ({rec['route']['duration_text']}) | Net: INR {rec['estimated_net_realization_inr']}")

    # 4. Manual override check
    payload_manual = {**payload, "manual_prices": {data["mandis"][1]["mandi_id"]: 3500}}
    r_manual = client.post("/api/market/recommendations", json=payload_manual)
    assert r_manual.status_code == 200
    m_top = r_manual.json()["recommended_mandi"]
    assert m_top["mandi_id"] == data["mandis"][1]["mandi_id"]
    assert "not independently verified" in m_top["price"]["source"]

    # 5. Price history & transport sharing consent gate
    r_hist = client.get("/api/market/price-history", params={"crop": "Rice (Paddy)", "district": "Tenkasi"})
    assert r_hist.status_code == 200
    assert len(r_hist.json()["history"]) >= 1

    r_share_no = client.post("/api/market/transport-sharing", json={
        "survey_number": "1112", "district": "Tenkasi", "crop_name": "Rice (Paddy)",
        "quantity_quintals": 20, "destination_mandi_id": rec["mandi_id"],
        "vehicle_type": "mini_truck", "preferred_date": "2026-12-01", "consent_to_share": False,
    })
    assert r_share_no.json()["status"] == "consent_required"
