from pathlib import Path

from fastapi.testclient import TestClient

from app.main import DEFAULT_DEM_STORAGE_DIR, app

client = TestClient(app)


def test_default_dem_storage_directory_is_independent_of_working_directory() -> None:
    assert DEFAULT_DEM_STORAGE_DIR == (
        Path(__file__).resolve().parents[1] / "data" / "dems"
    )


def test_health_endpoint_returns_structured_status() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "application": "TERO",
        "api_version": "1.0.0",
    }


def test_root_endpoint_returns_api_information() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["docs_url"] == "/docs"