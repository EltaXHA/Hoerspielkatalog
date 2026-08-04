from fastapi.testclient import TestClient

from app.main import app


def test_dashboard_is_runnable():
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "Hörspielarchiv" in response.text


def test_openapi_is_available():
    with TestClient(app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Hörspielarchiv"
