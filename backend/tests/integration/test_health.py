"""Integration test for the health endpoint.

DE: Integrationstest für den Health-Endpunkt.
"""


def test_health_returns_ok(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "version" in body
