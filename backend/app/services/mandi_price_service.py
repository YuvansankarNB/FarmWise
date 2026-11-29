"""
Modular Mandi Price Service.
Primary Source: CEDA Ashoka AgMarkNet API (https://agmarknet.ceda.ashoka.edu.in/api/)
Secondary Source: e-NAM (https://www.enam.gov.in/web/dashboard/live_price) - checked safely with strict TLS
Tertiary Portal: Official Agmarknet Portal (https://agmarknet.gov.in/)
Fallback: Farmer-entered manually verified price ("Farmer-entered price – not independently verified")

Never uses data.gov.in. Never fabricates prices.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import requests
from app.services.aws_service import aws_service
from app.services.mandi_directory import VERIFIED_TN_MANDIS, resolve_ceda_district_id


CEDA_BASE_URL = "https://agmarknet.ceda.ashoka.edu.in/api"
ENAM_LIVE_PRICE_URL = "https://www.enam.gov.in/web/dashboard/live_price"
ENAM_TRADING_URL = "https://www.enam.gov.in/web/trading-details"
AGMARKNET_PORTAL_URL = "https://agmarknet.gov.in/"
TN_CEDA_STATE_ID = 33

# FarmWise crop name -> CEDA commodity_id & display name
DEFAULT_CROP_TO_CEDA: Dict[str, Tuple[int, str]] = {
    "rice (paddy)": (2, "Paddy(Dhan)(Common)"),
    "paddy": (2, "Paddy(Dhan)(Common)"),
    "rice": (3, "Rice"),
    "maize": (4, "Maize"),
    "sorghum": (5, "Jowar (Sorghum)"),
    "groundnut": (10, "Groundnut"),
    "cotton": (15, "Cotton"),
    "diploid cotton (paruththi)": (15, "Cotton"),
    "banana": (19, "Banana"),
    "coconut": (138, "Coconut"),
    "onion": (23, "Onion"),
    "tomato": (78, "Tomato"),
    "turmeric": (39, "Turmeric"),
}


class MandiPriceService:
    def __init__(self):
        self.prices_table_name = os.getenv("DYNAMODB_MANDI_PRICES_TABLE", "fai-tce-team06-mandi-prices")
        self.cache_dir = Path(__file__).resolve().parent.parent.parent / "cache"
        self.cache_file = self.cache_dir / "mandi_prices_cache.json"
        self._cache: Dict[str, Any] = {"commodities": [], "districts": [], "prices": {}}
        self._load_cache()

    def _load_cache(self):
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        self._cache.update(data)
            except Exception as e:
                print(f"[WARN] Failed loading mandi price cache: {e}")

    def _save_cache(self):
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving mandi price cache: {e}")

    def _store_price_dynamodb(self, record: Dict[str, Any]):
        if not aws_service._dynamodb:
            return
        try:
            table = aws_service._dynamodb.Table(self.prices_table_name)
            pk = f"{record['district']}#{record['commodity']}".lower()
            sk = f"{record['arrival_date']}#{record['market']}#{record.get('variety') or 'default'}".lower()
            item = json.loads(json.dumps({"pk": pk, "sk": sk, **record}, default=str))
            table.put_item(Item=item)
        except Exception:
            # DynamoDB table may not be provisioned in all environments; local JSON cache remains active
            pass

    def get_ceda_commodities(self) -> List[Dict[str, Any]]:
        if self._cache.get("commodities"):
            return self._cache["commodities"]
        try:
            resp = requests.get(
                f"{CEDA_BASE_URL}/commodities",
                headers={"User-Agent": "FarmWise-AI/1.0"},
                timeout=12.0,
            )
            if resp.status_code == 200:
                rows = resp.json().get("data", [])
                if rows:
                    self._cache["commodities"] = rows
                    self._save_cache()
                return rows
        except Exception as e:
            print(f"[WARN] CEDA /commodities error: {e}")
        return []

    def resolve_commodity(self, crop_name: str) -> Optional[Tuple[int, str]]:
        key = (crop_name or "").strip().lower()
        if key in DEFAULT_CROP_TO_CEDA:
            return DEFAULT_CROP_TO_CEDA[key]
        for k, val in DEFAULT_CROP_TO_CEDA.items():
            if k in key or key in k:
                return val
        # Dynamic lookup in CEDA commodities list
        for item in self.get_ceda_commodities():
            disp = str(item.get("commodity_disp_name", ""))
            if key and (key in disp.lower() or disp.lower() in key):
                return (int(item["commodity_id"]), disp)
        return None

    @staticmethod
    def _classify_freshness(arrival_date_str: str) -> Dict[str, Any]:
        if not arrival_date_str:
            return {"freshness": "unknown", "label": "Observation date unavailable", "age_days": None, "is_stale": True}
        try:
            obs_date = datetime.strptime(arrival_date_str[:10], "%Y-%m-%d").date()
            today = datetime.now(timezone.utc).date()
            age_days = (today - obs_date).days
            if age_days <= 0:
                return {"freshness": "today", "label": "Today's report", "age_days": 0, "is_stale": False}
            if age_days == 1:
                return {"freshness": "yesterday", "label": "Previous day's report", "age_days": 1, "is_stale": False}
            if age_days <= 7:
                return {"freshness": "recent_7d", "label": f"Recent ({age_days} days old)", "age_days": age_days, "is_stale": False}
            return {
                "freshness": "stale",
                "label": f"Historical / Stale observation ({age_days} days old, {arrival_date_str[:10]})",
                "age_days": age_days,
                "is_stale": True,
            }
        except Exception:
            return {"freshness": "unknown", "label": f"Date: {arrival_date_str}", "age_days": None, "is_stale": True}

    @staticmethod
    def _normalize_record(
        raw: Dict[str, Any],
        market_name: str,
        district_name: str,
        commodity_name: str,
        source_label: str,
        variety: str = "",
        grade: str = "",
    ) -> Optional[Dict[str, Any]]:
        p_min = float(raw.get("p_min") or raw.get("min_price") or 0)
        p_max = float(raw.get("p_max") or raw.get("max_price") or 0)
        p_modal = float(raw.get("p_modal") or raw.get("modal_price") or 0)

        if p_modal <= 0:
            if p_min > 0 and p_max > 0:
                p_modal = round((p_min + p_max) / 2.0, 2)
            elif p_max > 0:
                p_modal = p_max
            elif p_min > 0:
                p_modal = p_min
            else:
                return None

        if p_min <= 0:
            p_min = p_modal
        if p_max <= 0:
            p_max = p_modal

        arrival_date = str(raw.get("t") or raw.get("arrival_date") or "")[:10]
        freshness_info = MandiPriceService._classify_freshness(arrival_date)

        return {
            "state": "Tamil Nadu",
            "district": district_name,
            "market": market_name,
            "commodity": commodity_name,
            "variety": variety or "General / Fair Average",
            "grade": grade or "FAQ",
            "min_price": round(p_min, 2),
            "max_price": round(p_max, 2),
            "modal_price": round(p_modal, 2),
            "unit": "INR/quintal",
            "arrival_date": arrival_date,
            "source": source_label,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "price_freshness": freshness_info["freshness"],
            "price_freshness_label": freshness_info["label"],
            "age_days": freshness_info["age_days"],
            "is_stale": freshness_info["is_stale"],
        }

    def check_enam_status(self) -> Dict[str, Any]:
        """Checks e-NAM safely without bypassing SSL verification."""
        try:
            resp = requests.get(
                ENAM_LIVE_PRICE_URL,
                headers={"User-Agent": "FarmWise-AI/1.0"},
                timeout=6.0,
            )
            return {
                "source": "e-NAM",
                "url": ENAM_LIVE_PRICE_URL,
                "status": "reachable_html" if resp.status_code == 200 else f"http_{resp.status_code}",
                "programmatic_api": False,
                "note": "Public portal returns HTML dashboard; check official link for live e-NAM auction rates.",
            }
        except Exception as e:
            return {
                "source": "e-NAM",
                "url": ENAM_LIVE_PRICE_URL,
                "status": "unavailable",
                "programmatic_api": False,
                "note": f"e-NAM programmatic access unavailable ({type(e).__name__}); verify manually on official portal.",
            }

    def fetch_district_prices_ceda(
        self,
        crop_name: str,
        district_name: str,
        days_back: int = 420,
    ) -> Dict[str, Any]:
        """
        Fetches actual Agmarknet district-level prices from CEDA Ashoka AgMarkNet API
        via POST /api/prices.
        """
        resolved = self.resolve_commodity(crop_name)
        if not resolved:
            return {
                "status": "unsupported_commodity",
                "message": f"Commodity '{crop_name}' not mapped in CEDA AgMarkNet catalog.",
                "records": [],
                "official_links": {
                    "agmarknet": AGMARKNET_PORTAL_URL,
                    "enam": ENAM_LIVE_PRICE_URL,
                    "enam_trading": ENAM_TRADING_URL,
                },
            }

        commodity_id, ceda_commodity_name = resolved
        district_id = resolve_ceda_district_id(district_name)
        if not district_id:
            return {
                "status": "unsupported_district",
                "message": f"District '{district_name}' not mapped to a CEDA Tamil Nadu district ID.",
                "records": [],
                "official_links": {
                    "agmarknet": AGMARKNET_PORTAL_URL,
                    "enam": ENAM_LIVE_PRICE_URL,
                },
            }

        cache_key = f"{district_id}:{commodity_id}"
        cached = self._cache.get("prices", {}).get(cache_key)
        if cached:
            try:
                age_sec = (datetime.now(timezone.utc) - datetime.fromisoformat(cached["cached_at"])).total_seconds()
                if age_sec <= 3600 and cached.get("records"):  # 1 hour cache
                    return {
                        "status": "success",
                        "source": "CEDA Ashoka AgMarkNet API (Cached)",
                        "ceda_commodity": ceda_commodity_name,
                        "district_id": district_id,
                        "records": cached["records"],
                    }
            except Exception:
                pass

        end_dt = datetime.now(timezone.utc).date()
        start_dt = end_dt - timedelta(days=max(60, days_back))
        payload = {
            "commodity_id": commodity_id,
            "state_id": TN_CEDA_STATE_ID,
            "district_id": district_id,
            "calculation_type": "d",
            "start_date": start_dt.isoformat(),
            "end_date": end_dt.isoformat(),
        }

        try:
            resp = requests.post(
                f"{CEDA_BASE_URL}/prices",
                json=payload,
                headers={"User-Agent": "FarmWise-AI/1.0"},
                timeout=20.0,
            )
            if resp.status_code != 200:
                return {
                    "status": "unavailable",
                    "message": f"CEDA AgMarkNet returned HTTP {resp.status_code}.",
                    "records": cached.get("records", []) if cached else [],
                }
            raw_rows = resp.json().get("data", [])
            # Deduplicate by arrival_date and sort descending
            seen_dates = set()
            cleaned: List[Dict[str, Any]] = []
            for r in sorted(raw_rows, key=lambda x: str(x.get("t", "")), reverse=True):
                dt_str = str(r.get("t", ""))[:10]
                if not dt_str or dt_str in seen_dates:
                    continue
                seen_dates.add(dt_str)
                cleaned.append(r)

            if cleaned:
                self._cache.setdefault("prices", {})[cache_key] = {
                    "cached_at": datetime.now(timezone.utc).isoformat(),
                    "records": cleaned[:60],
                }
                self._save_cache()

            return {
                "status": "success" if cleaned else "no_data",
                "source": "CEDA Ashoka AgMarkNet API (agmarknet.ceda.ashoka.edu.in)",
                "ceda_commodity": ceda_commodity_name,
                "district_id": district_id,
                "records": cleaned[:60],
            }
        except Exception as e:
            if cached and cached.get("records"):
                return {
                    "status": "success",
                    "source": "CEDA Ashoka AgMarkNet API (Cached fallback)",
                    "ceda_commodity": ceda_commodity_name,
                    "district_id": district_id,
                    "records": cached["records"],
                }
            return {
                "status": "unavailable",
                "message": f"CEDA AgMarkNet request failed: {str(e)}",
                "records": [],
            }

    def get_mandi_prices_for_crop(
        self,
        crop_name: str,
        district: Optional[str] = None,
        variety: Optional[str] = None,
        grade: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Retrieves normalized mandi price records across verified Tamil Nadu mandis.
        """
        mandis = VERIFIED_TN_MANDIS
        if district:
            d_low = district.strip().lower()
            filtered = [m for m in mandis if m["district"].lower() == d_low or m["ceda_district_name"].lower() == d_low]
            if filtered:
                mandis = filtered

        # Fetch once per unique ceda_district_id
        by_ceda_dist: Dict[int, Dict[str, Any]] = {}
        for m in mandis:
            cid = m["ceda_district_id"]
            if cid not in by_ceda_dist:
                by_ceda_dist[cid] = self.fetch_district_prices_ceda(crop_name, m["district"])

        normalized: List[Dict[str, Any]] = []
        for m in mandis:
            res = by_ceda_dist.get(m["ceda_district_id"], {})
            rows = res.get("records", [])
            if not rows:
                continue
            latest = rows[0]
            norm = self._normalize_record(
                raw=latest,
                market_name=m["market_name"],
                district_name=m["district"],
                commodity_name=res.get("ceda_commodity") or crop_name,
                source_label=f"{res.get('source', 'CEDA Ashoka AgMarkNet')} [District-level aggregate mapped to {m['ceda_district_name']}]",
                variety=variety or "",
                grade=grade or "",
            )
            if norm:
                norm["mandi_id"] = m["mandi_id"]
                norm["latitude"] = m["latitude"]
                norm["longitude"] = m["longitude"]
                self._store_price_dynamodb(norm)
                normalized.append(norm)

        return {
            "status": "success" if normalized else "unavailable",
            "crop": crop_name,
            "count": len(normalized),
            "records": normalized,
            "official_portals": {
                "ceda_agmarknet": "https://agmarknet.ceda.ashoka.edu.in/",
                "agmarknet": AGMARKNET_PORTAL_URL,
                "enam_live_price": ENAM_LIVE_PRICE_URL,
                "enam_trading_details": ENAM_TRADING_URL,
            },
        }

    def get_price_history(
        self,
        crop_name: str,
        district: str = "Tenkasi",
        limit: int = 30,
    ) -> Dict[str, Any]:
        res = self.fetch_district_prices_ceda(crop_name, district)
        rows = res.get("records", [])[:limit]
        history = []
        for r in reversed(rows):
            norm = self._normalize_record(
                raw=r,
                market_name=f"{district} APMC",
                district_name=district,
                commodity_name=res.get("ceda_commodity") or crop_name,
                source_label=res.get("source", "CEDA Ashoka AgMarkNet API"),
            )
            if norm:
                history.append(norm)
        return {
            "status": res.get("status"),
            "crop": crop_name,
            "district": district,
            "source": res.get("source"),
            "history": history,
        }


mandi_price_service = MandiPriceService()
