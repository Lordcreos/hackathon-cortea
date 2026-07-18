from typing import Any

import httpx

from app.config import Settings


class CogneeNotConfigured(RuntimeError):
    pass


class CogneeClient:
    def __init__(self, settings: Settings):
        if not settings.cognee_base_url or not settings.cognee_api_key:
            raise CogneeNotConfigured("Cognee credentials are not configured")
        self.base_url = settings.cognee_base_url.rstrip("/")
        self.headers = {"X-Api-Key": settings.cognee_api_key}

    async def recall_context(
        self,
        *,
        dataset_id: str,
        query: str,
        mode: str = "HYBRID_COMPLETION",
        top_k: int = 12,
    ) -> list[dict[str, Any]]:
        payload = {
            "searchType": mode,
            "datasetIds": [dataset_id],
            "query": query,
            "topK": top_k,
            "onlyContext": True,
            "verbose": False,
            "includeReferences": True,
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/search",
                headers=self.headers,
                json=payload,
            )
            response.raise_for_status()
            return response.json()

