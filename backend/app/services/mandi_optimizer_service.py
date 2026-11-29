"""
Smart Mandi Price & Road Transport Optimizer ("Where Should I Sell?").
Combines:
- Normalized mandi price observations (CEDA Ashoka AgMarkNet + optional farmer-verified override)
- Real road distance & travel duration (OSRM)
- Vehicle-specific transport cost calculation (Mode A quotation / Mode B distance * rate + fixed)
- Net Realization ranking (Gross Revenue - Total Expenses)
- Radius expansion until >= 3 suitable mandis are found
- DynamoDB + local JSON persistence for calculations and voluntary transport sharing
"""
import json
import math
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from app.db.database import db
from app.services.aws_service import aws_service
from app.services.mandi_directory import VERIFIED_TN_MANDIS
from app.services.mandi_price_service import (
    mandi_price_service,
    AGMARKNET_PORTAL_URL,
    ENAM_LIVE_PRICE_URL,
)
from app.services.osrm_routing_service import osrm_routing_service


# Configurable vehicle-specific cost defaults (INR/km and fixed loading/dispatch base)
# Farmers can always override rate_per_km or provide Mode A total quotation.
VEHICLE_RATE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "mini_truck": {
        "label_en": "Mini Truck (Tata Ace / Dost)",
        "label_ta": "மினி லாரி (டாட்டா ஏஸ்)",
        "default_rate_per_km": 22.0,
        "default_fixed_charge_inr": 350.0,
        "capacity_quintals": 15.0,
    },
    "tractor": {
        "label_en": "Tractor with Trailer",
        "label_ta": "டிராக்டர் & டிரெய்லர்",
        "default_rate_per_km": 28.0,
        "default_fixed_charge_inr": 300.0,
        "capacity_quintals": 40.0,
    },
    "truck": {
        "label_en": "Medium / Heavy Truck (Lorry)",
        "label_ta": "பெரிய லாரி",
        "default_rate_per_km": 38.0,
        "default_fixed_charge_inr": 700.0,
        "capacity_quintals": 100.0,
    },
    "other": {
        "label_en": "Other / Shared Pickup",
        "label_ta": "பிற வாகனம் / பகிர்வு",
        "default_rate_per_km": 20.0,
        "default_fixed_charge_inr": 250.0,
        "capacity_quintals": 12.0,
    },
}


class MandiOptimizerService:
    def __init__(self):
        self.calc_table_name = os.getenv("DYNAMODB_MANDI_CALC_TABLE", "fai-tce-team06-mandi-calculations")
        self.share_table_name = os.getenv("DYNAMODB_TRANSPORT_SHARE_TABLE", "fai-tce-team06-transport-sharing")
        self.cache_dir = Path(__file__).resolve().parent.parent.parent / "cache"
        self.calc_file = self.cache_dir / "mandi_calculations.json"
        self.share_file = self.cache_dir / "transport_sharing_pool.json"

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        r = 6371.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return round(2 * r * math.asin(math.sqrt(a)), 2)

    @staticmethod
    def calculate_transport_cost(
        road_distance_km: Optional[float],
        vehicle_type: str = "mini_truck",
        transport_mode: str = "distance_rate",
        total_quotation_inr: Optional[float] = None,
        rate_per_km: Optional[float] = None,
        fixed_charges_inr: Optional[float] = None,
        include_return_journey: bool = True,
        loading_unloading_inr: float = 0.0,
        weighbridge_fee_inr: float = 0.0,
        market_fee_inr: float = 0.0,
        other_expenses_inr: float = 0.0,
    ) -> Dict[str, Any]:
        preset = VEHICLE_RATE_DEFAULTS.get(vehicle_type, VEHICLE_RATE_DEFAULTS["mini_truck"])
        eff_rate = float(rate_per_km) if (rate_per_km is not None and rate_per_km > 0) else preset["default_rate_per_km"]
        eff_fixed = float(fixed_charges_inr) if (fixed_charges_inr is not None and fixed_charges_inr >= 0) else preset["default_fixed_charge_inr"]

        if transport_mode == "quotation" and total_quotation_inr is not None and total_quotation_inr >= 0:
            freight_cost = round(float(total_quotation_inr), 2)
            cost_basis = "Farmer-provided transport quotation (Mode A)"
        else:
            if road_distance_km is None:
                return {
                    "status": "unavailable",
                    "freight_cost_inr": None,
                    "total_expenses_inr": None,
                    "cost_basis": "Road distance unavailable; enter a manual quotation (Mode A).",
                }
            trip_multiplier = 2.0 if include_return_journey else 1.0
            freight_cost = round(road_distance_km * eff_rate * trip_multiplier + eff_fixed, 2)
            cost_basis = (
                f"{road_distance_km} km × ₹{eff_rate}/km × {'2 (round-trip)' if include_return_journey else '1 (one-way)'} + ₹{eff_fixed} fixed"
            )

        total_other = round(
            float(loading_unloading_inr or 0.0)
            + float(weighbridge_fee_inr or 0.0)
            + float(market_fee_inr or 0.0)
            + float(other_expenses_inr or 0.0),
            2,
        )
        total_expenses = round(freight_cost + total_other, 2)
        return {
            "status": "ok",
            "vehicle_type": vehicle_type,
            "vehicle_label": preset["label_en"],
            "rate_per_km_used": eff_rate,
            "fixed_charges_inr": eff_fixed,
            "include_return_journey": include_return_journey,
            "freight_cost_inr": freight_cost,
            "loading_unloading_inr": round(float(loading_unloading_inr or 0.0), 2),
            "weighbridge_fee_inr": round(float(weighbridge_fee_inr or 0.0), 2),
            "market_fee_inr": round(float(market_fee_inr or 0.0), 2),
            "other_expenses_inr": round(float(other_expenses_inr or 0.0), 2),
            "total_other_expenses_inr": total_other,
            "total_expenses_inr": total_expenses,
            "cost_basis": cost_basis,
        }

    def _save_calculation(self, record: Dict[str, Any]):
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            existing: List[Dict[str, Any]] = []
            if self.calc_file.exists():
                with open(self.calc_file, "r", encoding="utf-8") as f:
                    existing = json.load(f)
            existing.insert(0, record)
            with open(self.calc_file, "w", encoding="utf-8") as f:
                json.dump(existing[:100], f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving mandi calculation JSON: {e}")

        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.calc_table_name)
                item = json.loads(json.dumps({
                    "pk": str(record.get("survey_number") or "custom"),
                    "sk": record["calculation_id"],
                    **record,
                }, default=str))
                table.put_item(Item=item)
            except Exception:
                pass

    def recommend_mandis(
        self,
        crop_name: str,
        quantity_quintals: float,
        origin_lat: float,
        origin_lon: float,
        survey_number: Optional[str] = None,
        farmer_district: Optional[str] = None,
        variety: Optional[str] = None,
        grade: Optional[str] = None,
        vehicle_type: str = "mini_truck",
        transport_mode: str = "distance_rate",
        total_quotation_inr: Optional[float] = None,
        rate_per_km: Optional[float] = None,
        fixed_charges_inr: Optional[float] = None,
        include_return_journey: bool = True,
        loading_unloading_inr: float = 0.0,
        other_expenses_inr: float = 0.0,
        search_radius_km: float = 120.0,
        manual_prices: Optional[Dict[str, float]] = None,
        include_route_geometry: bool = True,
    ) -> Dict[str, Any]:
        db.load_data()
        if survey_number and (not origin_lat or not origin_lon):
            parcel = db.get_parcel(survey_number)
            if parcel:
                origin_lat = parcel.latitude
                origin_lon = parcel.longitude
                farmer_district = farmer_district or parcel.district

        if quantity_quintals <= 0:
            return {"status": "error", "message": "Quantity in quintals must be greater than 0."}

        # Sort verified mandis by proximity and expand radius if < 3 candidates
        mandis_with_prox = []
        for m in VERIFIED_TN_MANDIS:
            prox_km = self._haversine_km(origin_lat, origin_lon, m["latitude"], m["longitude"])
            mandis_with_prox.append({**m, "_prox_km": prox_km})
        mandis_with_prox.sort(key=lambda x: x["_prox_km"])

        radius_used = search_radius_km
        candidates = [m for m in mandis_with_prox if m["_prox_km"] <= radius_used]
        if len(candidates) < 3:
            radius_used = max(search_radius_km, 250.0)
            candidates = [m for m in mandis_with_prox if m["_prox_km"] <= radius_used]
        if len(candidates) < 3:
            candidates = mandis_with_prox[:6]
            radius_used = candidates[-1]["_prox_km"] if candidates else search_radius_km

        # Fetch CEDA prices per unique CEDA district ID (fast, deduplicated)
        ceda_cache_by_dist: Dict[int, Dict[str, Any]] = {}
        for m in candidates[:6]:
            cid = m["ceda_district_id"]
            if cid not in ceda_cache_by_dist:
                ceda_cache_by_dist[cid] = mandi_price_service.fetch_district_prices_ceda(crop_name, m["district"])

        manual_prices = manual_prices or {}
        evaluated: List[Dict[str, Any]] = []

        for m in candidates[:6]:
            mandi_id = m["mandi_id"]
            ceda_res = ceda_cache_by_dist.get(m["ceda_district_id"], {})
            ceda_rows = ceda_res.get("records", [])

            manual_override = manual_prices.get(mandi_id)
            if manual_override and float(manual_override) > 0:
                price_rec = {
                    "state": "Tamil Nadu",
                    "district": m["district"],
                    "market": m["market_name"],
                    "commodity": crop_name,
                    "variety": variety or "Farmer Specified",
                    "grade": grade or "Farmer Specified",
                    "min_price": float(manual_override),
                    "max_price": float(manual_override),
                    "modal_price": float(manual_override),
                    "unit": "INR/quintal",
                    "arrival_date": datetime.now(timezone.utc).date().isoformat(),
                    "source": "Farmer-entered price – not independently verified",
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "price_freshness": "farmer_entered",
                    "price_freshness_label": "Farmer-entered price – not independently verified",
                    "age_days": 0,
                    "is_stale": False,
                    "is_manual": True,
                }
            elif ceda_rows:
                price_rec = mandi_price_service._normalize_record(
                    raw=ceda_rows[0],
                    market_name=m["market_name"],
                    district_name=m["district"],
                    commodity_name=ceda_res.get("ceda_commodity") or crop_name,
                    source_label=f"{ceda_res.get('source', 'CEDA Ashoka AgMarkNet')} (District: {m['ceda_district_name']})",
                    variety=variety or "",
                    grade=grade or "",
                )
                if price_rec:
                    price_rec["is_manual"] = False
            else:
                price_rec = None

            if not price_rec:
                continue

            # OSRM real road route
            route = osrm_routing_service.get_driving_route(
                origin_lat=origin_lat,
                origin_lon=origin_lon,
                dest_lat=m["latitude"],
                dest_lon=m["longitude"],
                include_geometry=include_route_geometry,
            )

            road_km = route.get("road_distance_km")
            gross_revenue = round(float(quantity_quintals) * price_rec["modal_price"], 2)
            market_fee_inr = round(gross_revenue * (float(m.get("market_fee_pct", 1.0)) / 100.0), 2)
            weighbridge_fee_inr = float(m.get("weighbridge_fee_inr", 60.0))

            cost_info = self.calculate_transport_cost(
                road_distance_km=road_km,
                vehicle_type=vehicle_type,
                transport_mode=transport_mode,
                total_quotation_inr=total_quotation_inr,
                rate_per_km=rate_per_km,
                fixed_charges_inr=fixed_charges_inr,
                include_return_journey=include_return_journey,
                loading_unloading_inr=loading_unloading_inr,
                weighbridge_fee_inr=weighbridge_fee_inr,
                market_fee_inr=market_fee_inr,
                other_expenses_inr=other_expenses_inr,
            )

            if cost_info["status"] != "ok":
                net_realization = None
                net_price_per_qtl = None
            else:
                net_realization = round(gross_revenue - cost_info["total_expenses_inr"], 2)
                net_price_per_qtl = round(net_realization / float(quantity_quintals), 2)

            evaluated.append({
                "mandi_id": mandi_id,
                "market_name": m["market_name"],
                "district": m["district"],
                "state": "Tamil Nadu",
                "latitude": m["latitude"],
                "longitude": m["longitude"],
                "coordinate_source": m["coordinate_source"],
                "price": price_rec,
                "route": route,
                "transport_and_expenses": cost_info,
                "gross_revenue_inr": gross_revenue,
                "estimated_net_realization_inr": net_realization,
                "estimated_net_price_per_quintal": net_price_per_qtl,
                "is_verified_fresh": (not price_rec["is_stale"]) and (not price_rec.get("is_manual", False)),
            })

        # Rank by highest estimated net realization (with computable realization first)
        evaluated.sort(
            key=lambda x: (
                x["estimated_net_realization_inr"] is not None,
                x["estimated_net_realization_inr"] if x["estimated_net_realization_inr"] is not None else -1e9,
            ),
            reverse=True,
        )

        top_mandis = evaluated[:5]
        recommended = top_mandis[0] if top_mandis and top_mandis[0]["estimated_net_realization_inr"] is not None else None

        recommendation_reason_en = None
        recommendation_reason_ta = None
        if recommended:
            second = top_mandis[1] if len(top_mandis) > 1 and top_mandis[1]["estimated_net_realization_inr"] is not None else None
            diff_str = ""
            diff_str_ta = ""
            if second:
                diff = round(recommended["estimated_net_realization_inr"] - second["estimated_net_realization_inr"], 2)
                diff_str = f" (+₹{diff:,.0f} higher net realization than {second['market_name']})"
                diff_str_ta = f" ({second['market_name']}-ஐ விட ₹{diff:,.0f} கூடுதல் நிகர வருமானம்)"
            stale_note = (
                f" Note: Latest available Agmarknet observation is from {recommended['price']['arrival_date']} ({recommended['price']['price_freshness_label']})."
                if recommended["price"]["is_stale"]
                else ""
            )
            recommendation_reason_en = (
                f"{recommended['market_name']} gives the highest estimated net realization of "
                f"₹{recommended['estimated_net_realization_inr']:,.0f} "
                f"(₹{recommended['estimated_net_price_per_quintal']:,.0f}/quintal net after "
                f"{recommended['route'].get('road_distance_km')} km road transport & market expenses){diff_str}.{stale_note}"
            )
            recommendation_reason_ta = (
                f"{recommended['market_name']} ({recommended['route'].get('road_distance_km')} கி.மீ சாலை தூரம்) "
                f"போக்குவரத்து மற்றும் சந்தை செலவுகளுக்குப் பிறகு அதிகபட்ச நிகர வருமானமாக "
                f"₹{recommended['estimated_net_realization_inr']:,.0f} தருகிறது{diff_str_ta}."
            )

        calc_id = f"calc_{uuid.uuid4().hex[:10]}"
        result = {
            "status": "success" if top_mandis else "unavailable",
            "calculation_id": calc_id,
            "crop_name": crop_name,
            "variety": variety or "General",
            "grade": grade or "FAQ",
            "quantity_quintals": float(quantity_quintals),
            "origin": {
                "survey_number": survey_number,
                "district": farmer_district,
                "latitude": origin_lat,
                "longitude": origin_lon,
            },
            "search_radius_km_used": radius_used,
            "disclaimer": "Estimated net realization is calculated from reported modal prices and user/OSRM transport parameters — not guaranteed sale profit.",
            "variety_warning": (
                "CEDA AgMarkNet provides district-level modal prices without sub-variety splits; verify exact variety/grade rate at the mandi before dispatch."
                if not manual_prices
                else None
            ),
            "recommended_mandi": recommended,
            "recommendation_reason_en": recommendation_reason_en,
            "recommendation_reason_ta": recommendation_reason_ta,
            "mandis": top_mandis,
            "official_portals": {
                "ceda_agmarknet": "https://agmarknet.ceda.ashoka.edu.in/",
                "agmarknet": AGMARKNET_PORTAL_URL,
                "enam_live_price": ENAM_LIVE_PRICE_URL,
            },
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

        if top_mandis:
            self._save_calculation({
                "calculation_id": calc_id,
                "survey_number": survey_number,
                "crop_name": crop_name,
                "quantity_quintals": float(quantity_quintals),
                "selected_mandi_id": recommended["mandi_id"] if recommended else None,
                "selected_mandi_name": recommended["market_name"] if recommended else None,
                "estimated_net_realization_inr": recommended["estimated_net_realization_inr"] if recommended else None,
                "generated_at": result["generated_at"],
            })

        return result

    def register_transport_share(
        self,
        survey_number: str,
        district: str,
        crop_name: str,
        quantity_quintals: float,
        destination_mandi_id: str,
        vehicle_type: str,
        preferred_date: str,
        consent_to_share: bool = False,
    ) -> Dict[str, Any]:
        """
        Voluntary transport sharing pool. Never exposes personal contact info without consent.
        """
        if not consent_to_share:
            return {
                "status": "consent_required",
                "message": "Explicit farmer consent is required before joining the transport sharing pool.",
            }
        preset = VEHICLE_RATE_DEFAULTS.get(vehicle_type, VEHICLE_RATE_DEFAULTS["mini_truck"])
        entry = {
            "share_id": f"share_{uuid.uuid4().hex[:8]}",
            "survey_prefix": f"Survey #{survey_number[:2]}**" if len(survey_number) >= 2 else "Survey #**",
            "district": district,
            "crop_name": crop_name,
            "quantity_quintals": float(quantity_quintals),
            "destination_mandi_id": destination_mandi_id,
            "vehicle_type": vehicle_type,
            "vehicle_capacity_quintals": preset["capacity_quintals"],
            "remaining_capacity_quintals": max(0.0, round(preset["capacity_quintals"] - float(quantity_quintals), 1)),
            "preferred_date": preferred_date,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        pool: List[Dict[str, Any]] = []
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            if self.share_file.exists():
                with open(self.share_file, "r", encoding="utf-8") as f:
                    pool = json.load(f)
            pool.insert(0, entry)
            with open(self.share_file, "w", encoding="utf-8") as f:
                json.dump(pool[:100], f, ensure_ascii=False, indent=2)
        except Exception:
            pass

        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.share_table_name)
                table.put_item(Item=json.loads(json.dumps({
                    "pk": destination_mandi_id,
                    "sk": entry["share_id"],
                    **entry,
                }, default=str)))
            except Exception:
                pass

        matches = [
            p for p in pool[1:]
            if p.get("destination_mandi_id") == destination_mandi_id
            and p.get("preferred_date") == preferred_date
            and (p.get("remaining_capacity_quintals", 0) >= float(quantity_quintals) or entry["remaining_capacity_quintals"] >= p.get("quantity_quintals", 0))
        ]
        return {
            "status": "registered",
            "entry": entry,
            "compatible_matches": matches[:5],
            "privacy_note": "Personal contact details are never exposed; coordinate via local FPO / Agricultural Officer.",
        }


mandi_optimizer_service = MandiOptimizerService()
