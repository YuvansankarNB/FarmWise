import os
from typing import Any, Dict, Optional
from app.external_data.base_connector import BaseExternalConnector
from app.services.data_normalization_service import normalize_record
from app.services.data_cache_service import data_cache_service


class DataGovConnector(BaseExternalConnector):
    """
    Connector for data.gov.in Open Government Data (OGD) Platform India.
    Official API requires DATA_GOV_IN_API_KEY.
    """
    source_name = "data.gov.in (OGD India)"
    source_url = "https://data.gov.in/"
    category = "crop_statistics"
    # Official District-wise Season-wise Crop Production Statistics resource ID on data.gov.in
    CROP_PROD_RESOURCE_ID = "35985678-0d79-46b4-9ed6-6f13308a1d24"

    def fetch_district_crop_stats(self, district: str, crop: Optional[str] = None) -> Dict[str, Any]:
        api_key = os.getenv("DATA_GOV_IN_API_KEY", "").strip()
        if not api_key:
            return self.unavailable_response(
                district=district,
                requires_auth=True,
                reason=(
                    f"data.gov.in API key (DATA_GOV_IN_API_KEY) is not configured on the server. "
                    f"Cannot retrieve live external crop production statistics for {district}."
                ),
            )

        url = f"https://api.data.gov.in/resource/{self.CROP_PROD_RESOURCE_ID}"
        params: Dict[str, Any] = {
            "api-key": api_key,
            "format": "json",
            "limit": 25,
            "filters[state_name]": "Tamil Nadu",
            "filters[district_name]": district,
        }
        if crop:
            params["filters[crop]"] = crop

        raw = self._http_get_json(url, params=params, timeout=12.0, retries=1)
        if not raw or not isinstance(raw.get("records"), list):
            return self.unavailable_response(
                district=district,
                reason=f"data.gov.in timed out or did not return valid crop production statistics (1997+) for {district}.",
            )

        records = raw.get("records", [])
        if not records:
            return self.unavailable_response(
                district=district,
                reason=f"No matching records found on data.gov.in for {district}.",
            )

        normalized = normalize_record(
            district=district,
            category=self.category,
            data={
                "dataset_title": raw.get("title", "District-wise, Season-wise Crop Production Statistics"),
                "records_count": len(records),
                "records": records[:10],
            },
            source=self.source_name,
            source_url=f"https://data.gov.in/resource/{self.CROP_PROD_RESOURCE_ID}",
            data_period=str(records[0].get("crop_year", "Government Dataset Period")),
            last_updated=raw.get("updated_date"),
            geographic_coverage="district",
            freshness="recently_retrieved",
            verification_status="source_validated",
        )
        data_cache_service.put_cached(district, self.category, normalized)
        return normalized
