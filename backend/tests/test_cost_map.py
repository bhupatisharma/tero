from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from fastapi.testclient import TestClient
from pyproj import Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds, from_origin
from rasterio.warp import transform_bounds
from shapely.geometry import LineString, box

from app.main import app

FACTOR_NAMES = ("slope", "landcover", "roads", "water_bodies", "rivers", "vegetation")


def _dem_bytes() -> bytes:
    rows, columns = np.indices((16, 16))
    values = (rows * 2 + columns * 8).astype(np.float32)
    values[8, 8] = -9999
    with MemoryFile() as memory_file:
        with memory_file.open(
            driver="GTiff",
            width=16,
            height=16,
            count=1,
            dtype="float32",
            crs="EPSG:32610",
            transform=from_origin(500000, 4200000, 30, 30),
            nodata=-9999,
        ) as dataset:
            dataset.write(values, 1)
        return memory_file.read()


def _client(tmp_path: Path, monkeypatch) -> tuple[TestClient, str, Path]:
    storage = tmp_path / "dems"
    storage.mkdir(parents=True)
    app.state.dem_storage_dir = storage
    app.state.dem_max_upload_size = 1024 * 1024
    monkeypatch.setattr("app.api.routes.dem.start_layer_fetches", lambda _: None)
    client = TestClient(app)
    response = client.post(
        "/api/dem/upload",
        files={"file": ("terrain.tif", _dem_bytes(), "image/tiff")},
    )
    assert response.status_code == 201
    dem_id = response.json()["dem_id"]
    return client, dem_id, storage / dem_id


def _preferences(enabled: set[str], weights: dict[str, float] | None = None) -> dict:
    weights = weights or {}
    return {
        "factors": {
            name: {"enabled": name in enabled, "weight": weights.get(name, 1.0)}
            for name in FACTOR_NAMES
        },
        "landcover_class_costs": {},
    }


def _write_worldcover(directory: Path, partial: bool = False) -> None:
    fetched = directory / "fetched"
    fetched.mkdir(exist_ok=True)
    west, south, east, north = transform_bounds(
        "EPSG:32610", "EPSG:4326", 500000, 4199520, 500480, 4200000
    )
    if partial:
        east = (west + east) / 2
    values = np.full((8, 8), 10, dtype=np.uint8)
    values[:, 4:] = 50
    if partial:
        values = values[:, :4]
    with rasterio.open(
        fetched / "landcover.tif",
        "w",
        driver="GTiff",
        width=values.shape[1],
        height=values.shape[0],
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_bounds(west, south, east, north, values.shape[1], values.shape[0]),
        nodata=0,
    ) as dataset:
        dataset.write(values, 1)


def _read_value(path: Path, row: int, column: int) -> float | None:
    with rasterio.open(path) as dataset:
        value = dataset.read(1, window=((row, row + 1), (column, column + 1)), masked=True)[0, 0]
        return None if np.ma.is_masked(value) else float(value)


def test_dem_only_generates_slope_and_combined_preview(tmp_path: Path, monkeypatch) -> None:
    client, dem_id, directory = _client(tmp_path, monkeypatch)
    with client:
        state = client.get(f"/api/dem/{dem_id}/cost-map").json()
        assert state["factors"]["slope"]["available"]
        assert not state["factors"]["landcover"]["available"]
        assert not state["factors"]["roads"]["available"]
        assert "No OpenStreetMap dataset" in state["factors"]["roads"]["reason"]
        response = client.post(
            f"/api/dem/{dem_id}/cost-map",
            json=_preferences({"slope"}),
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["generated"]
        assert result["factors"]["slope"]["generated"]
        assert _read_value(directory / "cost-map" / "combined.tif", 8, 8) is None
        assert client.get(
            f"/api/dem/{dem_id}/cost-map/preview?layer=combined"
        ).headers["content-type"] == "image/png"
        assert (directory / "original.tif").is_file()
        assert (directory / "cost-map" / "slope.tif").is_file()


def test_weight_updates_reuse_cost_layers_and_disabling_factor_removes_it(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, dem_id, directory = _client(tmp_path, monkeypatch)
    _write_worldcover(directory)
    with client:
        url = f"/api/dem/{dem_id}/cost-map"
        first = client.post(url, json=_preferences({"slope", "landcover"}))
        assert first.status_code == 200, first.text
        cost_path = directory / "cost-map" / "landcover.tif"
        cached_stamp = cost_path.stat().st_mtime_ns
        slope = _read_value(directory / "cost-map" / "slope.tif", 4, 12)
        before = _read_value(directory / "cost-map" / "combined.tif", 4, 12)
        assert np.isclose(before, (slope + 1) / 2)

        updated = client.post(
            url,
            json=_preferences({"slope", "landcover"}, {"slope": 1, "landcover": 20}),
        )
        assert updated.status_code == 200, updated.text
        after = _read_value(directory / "cost-map" / "combined.tif", 4, 12)
        assert np.isclose(after, (slope + 20) / 21)
        assert cost_path.stat().st_mtime_ns == cached_stamp

        disabled = client.post(url, json=_preferences({"slope"}))
        assert disabled.status_code == 200, disabled.text
        assert _read_value(directory / "cost-map" / "combined.tif", 4, 12) == slope

        class_preferences = _preferences({"slope", "landcover"})
        class_preferences["landcover_class_costs"] = {"50": 0.1}
        class_update = client.post(url, json=class_preferences)
        assert class_update.status_code == 200, class_update.text
        assert np.isclose(_read_value(cost_path, 4, 12), 0.1)


def test_partial_worldcover_coverage_remains_nodata_not_zero_cost(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, dem_id, directory = _client(tmp_path, monkeypatch)
    _write_worldcover(directory, partial=True)
    with client:
        response = client.post(
            f"/api/dem/{dem_id}/cost-map",
            json=_preferences({"slope", "landcover"}),
        )
        assert response.status_code == 200, response.text
        with rasterio.open(directory / "original.tif") as dem, rasterio.open(
            directory / "cost-map" / "landcover.tif"
        ) as aligned_cost:
            assert aligned_cost.crs == dem.crs
            assert aligned_cost.transform == dem.transform
            assert (aligned_cost.width, aligned_cost.height) == (dem.width, dem.height)
        landcover = _read_value(directory / "cost-map" / "landcover.tif", 5, 12)
        slope = _read_value(directory / "cost-map" / "slope.tif", 5, 12)
        combined = _read_value(directory / "cost-map" / "combined.tif", 5, 12)
        assert landcover is None
        assert combined == slope
        x, y = from_origin(500000, 4200000, 30, 30) @ (12.5, 5.5)
        longitude, latitude = Transformer.from_crs(32610, 4326, always_xy=True).transform(x, y)
        inspected = client.get(
            f"/api/dem/{dem_id}/cost-map/inspect",
            params={"longitude": longitude, "latitude": latitude},
        )
        assert inspected.status_code == 200, inspected.text
        assert inspected.json()["factors"]["landcover"] is None
        assert inspected.json()["combined_cost"] == slope


def test_empty_worldcover_is_unavailable_without_blocking_slope(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, dem_id, directory = _client(tmp_path, monkeypatch)
    _write_worldcover(directory)
    with rasterio.open(directory / "fetched" / "landcover.tif", "r+") as dataset:
        dataset.write(np.zeros((dataset.height, dataset.width), dtype=np.uint8), 1)

    with client:
        state = client.get(f"/api/dem/{dem_id}/cost-map").json()
        assert state["factors"]["landcover"]["available"] is False
        assert "no valid supported pixels" in state["factors"]["landcover"]["reason"]
        response = client.post(
            f"/api/dem/{dem_id}/cost-map",
            json=_preferences({"slope"}),
        )
        assert response.status_code == 200, response.text


def test_invalid_weights_and_no_enabled_factor_return_validation_errors(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, dem_id, _ = _client(tmp_path, monkeypatch)
    with client:
        url = f"/api/dem/{dem_id}/cost-map"
        no_factors = client.post(url, json=_preferences(set()))
        assert no_factors.status_code == 422
        assert "at least one available cost factor" in no_factors.json()["detail"]

        invalid = _preferences({"slope"})
        invalid["factors"]["slope"]["weight"] = 101
        response = client.post(url, json=invalid)
        assert response.status_code == 422


def test_vector_factors_are_soft_and_road_cost_increases_with_distance(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, dem_id, directory = _client(tmp_path, monkeypatch)
    fetched = directory / "fetched"
    fetched.mkdir(exist_ok=True)
    roads = gpd.GeoDataFrame(
        {"highway": ["residential"], "geometry": [LineString([(500015, 4199805), (500465, 4199805)])]},
        crs="EPSG:32610",
    )
    roads.to_file(fetched / "roads.geojson", driver="GeoJSON")
    water = gpd.GeoDataFrame(
        {"natural": ["water"], "geometry": [box(500180, 4199750, 500240, 4199850)]},
        crs="EPSG:32610",
    )
    water.to_file(fetched / "water_bodies.geojson", driver="GeoJSON")
    with client:
        response = client.post(
            f"/api/dem/{dem_id}/cost-map",
            json=_preferences({"slope", "roads", "water_bodies"}),
        )
        assert response.status_code == 200, response.text
        road_cost = directory / "cost-map" / "roads.tif"
        assert _read_value(road_cost, 6, 8) < _read_value(road_cost, 12, 8)
        water_cost = _read_value(directory / "cost-map" / "water_bodies.tif", 5, 6)
        assert water_cost == 1
        assert _read_value(directory / "cost-map" / "combined.tif", 5, 6) is not None
