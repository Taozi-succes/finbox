"""健康检查、就绪探针与元数据 API 测试。"""

from httpx import AsyncClient


async def test_healthz_ok(api_client: AsyncClient) -> None:
    resp = await api_client.get("/api/v1/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == "OK"
    assert body["data"]["service"] == "FinBox"
    assert body["data"]["deployment_mode"] in ("SAAS", "ON_PREMISE")
    assert "X-Request-ID" in resp.headers


async def test_readyz_reports_all_dependencies_up(api_client: AsyncClient) -> None:
    resp = await api_client.get("/api/v1/readyz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == "OK"
    assert body["data"]["components"]["postgres"]["status"] == "up"
    assert body["data"]["components"]["redis"]["status"] == "up"
    assert body["data"]["components"]["storage"]["status"] == "up"


async def test_meta_standards_ok(api_client: AsyncClient) -> None:
    resp = await api_client.get("/api/v1/meta/standards")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == "OK"
    standards = {s["code"]: s for s in body["data"]["accounting_standards"]}
    assert standards["SMALL_ENTERPRISE"]["total_accounts"] >= 85
    assert standards["ENTERPRISE"]["total_accounts"] >= 95
    assert len(body["data"]["tax_policies"]) == 6
    assert len(body["data"]["report_templates"]) == 4
