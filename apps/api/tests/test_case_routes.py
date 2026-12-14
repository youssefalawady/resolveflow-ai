from fastapi.testclient import TestClient

from resolveflow_api.main import app


def test_complaint_routes_publish_their_request_contracts() -> None:
    with TestClient(app) as client:
        reply = client.get("/openapi.json")
    assert reply.status_code == 200
    paths = reply.json()["paths"]
    assert "requestBody" in paths["/complaints"]["post"]
    assert "get" in paths["/complaints/{case_id}"]
    continued = paths["/complaints/{case_id}/continue"]["post"]
    assert "requestBody" in continued
    assert any(item["name"] == "X-Demo-Customer-Ref" for item in continued["parameters"])
