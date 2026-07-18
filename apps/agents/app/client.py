from typing import Any

import httpx


class AuditDataClient:
    """HTTP client for the audit data backend's tool API.

    Any backend implementing this contract can serve this microservice.
    """

    def __init__(self, base_url: str, timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.AsyncClient(timeout=timeout)

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        response = await self._client.get(f"{self.base_url}{path}", params=params)
        response.raise_for_status()
        return response.json()

    async def _post(self, path: str, payload: dict[str, Any]) -> Any:
        response = await self._client.post(f"{self.base_url}{path}", json=payload)
        response.raise_for_status()
        return response.json()

    async def run_audit_test(
        self, test_name: str, dossier_id: str, parameters: dict[str, Any]
    ) -> Any:
        return await self._post(
            "/api/tools/run_audit_test",
            {"test_name": test_name, "dossier_id": dossier_id, "parameters": parameters},
        )

    async def get_candidate(self, candidate_id: str) -> Any:
        return await self._get(f"/api/tools/candidates/{candidate_id}")

    async def get_source(self, source_id: str) -> Any:
        return await self._get(f"/api/tools/sources/{source_id}")

    async def get_related_transactions(self, entity_id: str, dossier_id: str) -> Any:
        return await self._get(
            f"/api/tools/entities/{entity_id}/transactions", params={"dossier_id": dossier_id}
        )

    async def submit_finding(self, draft: dict[str, Any]) -> httpx.Response:
        return await self._client.post(f"{self.base_url}/api/findings", json=draft)

    async def aclose(self) -> None:
        await self._client.aclose()
