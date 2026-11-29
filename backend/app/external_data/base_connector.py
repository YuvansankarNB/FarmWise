from __future__ import annotations
import requests
from typing import Any, Dict, Optional
from app.services.data_normalization_service import normalize_record
from app.services.data_cache_service import data_cache_service


class BaseExternalConnector:
    source_name: str = "External Source"
    source_url: str = ""
    category: str = "general"

    def _http_get_json(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 5.0,
        retries: int = 1,
    ) -> Optional[Dict[str, Any]]:
        req_headers = {"User-Agent": "FarmWise-AI-Platform/1.0"}
        if headers:
            req_headers.update(headers)
        for attempt in range(retries + 1):
            try:
                resp = requests.get(url, params=params, headers=req_headers, timeout=timeout)
                if resp.status_code == 200:
                    return resp.json()
            except Exception as e:
                if attempt == retries:
                    print(f"[WARN] {self.source_name} HTTP error: {e}")
        return None

    def unavailable_response(
        self,
        district: str,
        reason: str,
        requires_auth: bool = False,
        geographic_coverage: str = "district",
    ) -> Dict[str, Any]:
        # Check verified cache before returning unavailable
        cached = data_cache_service.get_cached(district, self.category)
        if cached:
            return cached

        return normalize_record(
            district=district,
            category=self.category,
            data={"available": False, "message": reason},
            source=self.source_name,
            source_url=self.source_url,
            data_period=None,
            geographic_coverage=geographic_coverage,
            freshness="unavailable",
            verification_status="requires_authorization" if requires_auth else "unavailable",
            error_reason=reason,
        )
