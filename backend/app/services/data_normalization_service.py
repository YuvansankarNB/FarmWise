from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, Field


FreshnessType = Literal[
    "live",
    "recently_retrieved",
    "historical",
    "cached",
    "estimated",
    "unavailable"
]

VerificationType = Literal[
    "internal_db_verified",
    "source_validated",
    "cached_validated",
    "requires_authorization",
    "unavailable"
]


class NormalizedDataRecord(BaseModel):
    district: str
    category: str
    data: Dict[str, Any] = Field(default_factory=dict)
    source: str
    source_url: Optional[str] = None
    retrieved_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    data_period: Optional[str] = None
    last_updated: Optional[str] = None
    geographic_coverage: str = "district"
    freshness: FreshnessType = "unavailable"
    verification_status: VerificationType = "unavailable"
    error_reason: Optional[str] = None


def normalize_record(
    *,
    district: str,
    category: str,
    data: Dict[str, Any],
    source: str,
    source_url: Optional[str] = None,
    data_period: Optional[str] = None,
    last_updated: Optional[str] = None,
    geographic_coverage: str = "district",
    freshness: FreshnessType = "live",
    verification_status: VerificationType = "source_validated",
    error_reason: Optional[str] = None,
) -> Dict[str, Any]:
    return NormalizedDataRecord(
        district=district,
        category=category,
        data=data,
        source=source,
        source_url=source_url,
        data_period=data_period,
        last_updated=last_updated,
        geographic_coverage=geographic_coverage,
        freshness=freshness,
        verification_status=verification_status,
        error_reason=error_reason,
    ).model_dump()
