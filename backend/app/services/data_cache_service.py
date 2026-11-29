import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from app.services.aws_service import aws_service


class DataCacheService:
    """
    Hybrid DynamoDB + local JSON cache for external government agricultural data.
    Uses key-based lookup (pk = '<district>#<category>') — never scans DynamoDB.
    """

    def __init__(self):
        self.cache_dir = Path(__file__).resolve().parent.parent.parent / "cache"
        self.cache_file = self.cache_dir / "external_data_cache.json"
        self.table_name = os.getenv("DYNAMODB_EXTERNAL_CACHE_TABLE", "fai-tce-team06-external-cache")
        self._memory_cache: Dict[str, Dict[str, Any]] = {}
        self._load_local()

    def _load_local(self):
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    self._memory_cache = json.load(f)
            except Exception as e:
                print(f"[WARN] Failed loading external cache file: {e}")
                self._memory_cache = {}

    def _save_local(self):
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self._memory_cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Failed saving external cache file: {e}")

    @staticmethod
    def _make_key(district: str, category: str) -> str:
        return f"{district.strip().lower()}#{category.strip().lower()}"

    def get_cached(self, district: str, category: str, max_age_seconds: int = 86400) -> Optional[Dict[str, Any]]:
        key = self._make_key(district, category)

        # 1. Check DynamoDB by partition key if configured
        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.table_name)
                resp = table.get_item(Key={"pk": key})
                item = resp.get("Item")
                if item and item.get("payload"):
                    payload = dict(item["payload"])
                    payload["freshness"] = "cached"
                    payload["verification_status"] = "cached_validated"
                    return payload
            except Exception as e:
                print(f"[WARN] DynamoDB cache get fallback ({key}): {e}")

        # 2. Check local cache
        entry = self._memory_cache.get(key)
        if not entry:
            return None

        try:
            cached_ts = datetime.fromisoformat(entry.get("retrieved_at", ""))
            age = (datetime.now(timezone.utc) - cached_ts).total_seconds()
            payload = dict(entry)
            payload["freshness"] = "cached" if age <= max_age_seconds else "historical"
            payload["verification_status"] = "cached_validated"
            return payload
        except Exception:
            return None

    def put_cached(self, district: str, category: str, payload: Dict[str, Any]) -> None:
        key = self._make_key(district, category)
        self._memory_cache[key] = payload
        self._save_local()

        if aws_service._dynamodb:
            try:
                table = aws_service._dynamodb.Table(self.table_name)
                table.put_item(Item={"pk": key, "payload": payload})
            except Exception as e:
                print(f"[WARN] DynamoDB cache put skipped ({key}): {e}")


data_cache_service = DataCacheService()
