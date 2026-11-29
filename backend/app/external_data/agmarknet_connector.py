import os
from typing import Any, Dict, Optional
from app.external_data.base_connector import BaseExternalConnector
from app.services.data_normalization_service import normalize_record
from app.services.data_cache_service import data_cache_service
from app.rag.knowledge_base import rag_engine


class AgmarknetConnector(BaseExternalConnector):
    """
    Connector for Agmarknet Market Prices via official data.gov.in resource
    (9ef84268-d588-465a-a308-a864a43d0070), with historical APMC RAG fallback.
    """
    source_name = "Agmarknet (via data.gov.in)"
    source_url = "https://agmarknet.gov.in/"
    category = "market_prices"
    AGMARKNET_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"

    def fetch_market_prices(self, district: str, crop: Optional[str] = None) -> Dict[str, Any]:
        api_key = os.getenv("DATA_GOV_IN_API_KEY", "").strip()
        if api_key:
            url = f"https://api.data.gov.in/resource/{self.AGMARKNET_RESOURCE_ID}"
            params: Dict[str, Any] = {
                "api-key": api_key,
                "format": "json",
                "limit": 15,
                "filters[state]": "Tamil Nadu",
                "filters[district]": district,
            }
            if crop:
                params["filters[commodity]"] = crop

            raw = self._http_get_json(url, params=params, timeout=12.0, retries=1)
            if raw and isinstance(raw.get("records"), list) and len(raw["records"]) > 0:
                recs = raw["records"]
                res = normalize_record(
                    district=district,
                    category=self.category,
                    data={
                        "markets": [
                            {
                                "market": r.get("market"),
                                "commodity": r.get("commodity"),
                                "variety": r.get("variety"),
                                "min_price": r.get("min_price"),
                                "max_price": r.get("max_price"),
                                "modal_price": r.get("modal_price"),
                                "arrival_date": r.get("arrival_date"),
                            }
                            for r in recs[:8]
                        ]
                    },
                    source="Agmarknet / data.gov.in",
                    source_url=f"https://data.gov.in/resource/{self.AGMARKNET_RESOURCE_ID}",
                    data_period=str(recs[0].get("arrival_date", "Latest arrival")),
                    last_updated=str(recs[0].get("arrival_date", "")),
                    geographic_coverage="district",
                    freshness="live",
                    verification_status="source_validated",
                )
                data_cache_service.put_cached(district, self.category, res)
                return res

        # Check verified cache before historical APMC RAG fallback
        cached = data_cache_service.get_cached(district, self.category)
        if cached:
            return cached

        # Historical / regional APMC RAG fallback (only if a crop is specified, and clearly labeled historical)
        if crop:
            rag_mkt = rag_engine.get_market_price(crop)
            return normalize_record(
                district=district,
                category=self.category,
                data={
                    "commodity": crop,
                    "reference_market": rag_mkt.get("market", "Tamil Nadu APMC Reference"),
                    "modal_price": rag_mkt.get("modal_price"),
                    "price_range": rag_mkt.get("price_range"),
                    "trend": rag_mkt.get("trend"),
                    "note": "Live Agmarknet API requires DATA_GOV_IN_API_KEY; showing historical APMC reference benchmark."
                },
                source="FarmWise APMC Historical Reference (Agmarknet API key not set)",
                source_url="https://agmarknet.gov.in/",
                data_period="Historical APMC Benchmark (2024)",
                geographic_coverage="regional",
                freshness="historical",
                verification_status="cached_validated",
            )

        return self.unavailable_response(
            district=district,
            requires_auth=True,
            reason=(
                f"Live Agmarknet market prices for {district} require DATA_GOV_IN_API_KEY. "
                f"Specify a crop to view historical APMC reference rates or configure DATA_GOV_IN_API_KEY."
            ),
        )
