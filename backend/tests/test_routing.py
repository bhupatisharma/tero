from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from pyproj import Geod, Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
from fastapi.testclient import TestClient

from app.main import app
from app.models import (
    CostFactorPreference,
    CostMapRequest,
    CostMapState,
    GeographicPoint,
)
from app.services import routing
from app.services.cost_map import FACTOR_NAMES, generate_cost_map
from app.services.dem_processing import process_dem
from app.services.routing import (
    NoRouteError,
    RouteCalculationError,
    _path_similarity,
    calculate_route,
    calculate_route_alternatives,
)
from app.models import GeographicConstraintCreate
from app.services.constraints import create_constraint

CRS = "EPSG:32610"
ORIGIN_X = 500_000.0
ORIGIN_Y = 4_200_000.0


def _write_cost_raster(
    directory: Path,
    values: np.ndarray,
    *,
    nodata: float = -9999,
    crs: str = CRS,
    transform=None,
) -> Path:
    cost_directory = directory / "cost-map"
    cost_directory.mkdir(parents=True, exist_ok=True)
    path = cost_directory / "combined.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=values.shape[1],
        height=values.shape[0],
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform or from_origin(ORIGIN_X, ORIGIN_Y, 10, 10),
        nodata=nodata,
    ) as dataset:
        dataset.write(values.astype(np.float32), 1)
    original_path = directory / "original.tif"
    if not original_path.is_file():
        with rasterio.open(
            original_path,
            "w",
            driver="GTiff",
            width=values.shape[1],
            height=values.shape[0],
            count=1,
            dtype="float32",
            crs=crs,
            transform=transform or from_origin(ORIGIN_X, ORIGIN_Y, 10, 10),
            nodata=nodata,
        ) as dataset:
            dataset.write(values.astype(np.float32), 1)
    return path


def _point_for_cell(row: int, column: int, transform=None, crs: str = CRS) -> GeographicPoint:
    affine = transform or from_origin(ORIGIN_X, ORIGIN_Y, 10, 10)
    x, y = affine @ (column + 0.5, row + 0.5)
    longitude, latitude = Transformer.from_crs(crs, 4326, always_xy=True).transform(x, y)
    return GeographicPoint(longitude=longitude, latitude=latitude)


def _activate_cost_map(monkeypatch) -> None:
    monkeypatch.setattr(
        routing,
        "get_cost_map_state",
        lambda directory, dem_id: CostMapState(
            dem_id=dem_id,
            generated=directory.is_dir(),
            factors={},
            landcover_class_costs={},
        ),
    )


def _route(
    directory: Path,
    monkeypatch,
    values: np.ndarray,
    start: tuple[int, int],
    destination: tuple[int, int],
    *,
    nodata: float = -9999,
    transform=None,
    crs: str = CRS,
):
    _activate_cost_map(monkeypatch)
    _write_cost_raster(
        directory, values, nodata=nodata, transform=transform, crs=crs
    )
    return calculate_route(
        directory,
        "dem-id",
        _point_for_cell(*start, transform=transform, crs=crs),
        _point_for_cell(*destination, transform=transform, crs=crs),
    )


def test_uniform_grid_returns_optimal_diagonal_distance_and_cost(tmp_path, monkeypatch) -> None:
    result = _route(tmp_path, monkeypatch, np.full((3, 3), 0.5), (0, 0), (2, 2))

    assert result.distance_m == pytest.approx(20 * np.sqrt(2))
    assert result.accumulated_cost == pytest.approx(result.distance_m * 0.5)
    assert result.geometry.type == "LineString"
    assert len(result.geometry.coordinates) == 3


def test_positive_cost_lower_bound_avoids_exploring_the_full_grid(
    tmp_path, monkeypatch
) -> None:
    expanded_nodes = []
    original_astar = routing.accelerated_astar

    def measured_astar(*args):
        parents, cost, expanded = original_astar(*args)
        expanded_nodes.append(expanded)
        return parents, cost, expanded

    monkeypatch.setattr(routing, "accelerated_astar", measured_astar)
    result = _route(
        tmp_path, monkeypatch, np.full((100, 100), 0.5), (0, 0), (99, 99)
    )

    assert result.distance_m == pytest.approx(99 * 10 * np.sqrt(2))
    assert result.accumulated_cost == pytest.approx(result.distance_m * 0.5)
    assert expanded_nodes[0] < 2_000


def test_astar_prefers_a_longer_lower_cost_path(tmp_path, monkeypatch) -> None:
    values = np.full((7, 7), 0.8, dtype=np.float32)
    values[0, :] = 0.05
    values[1, 0] = values[-1, -1] = 0.05
    result = _route(tmp_path, monkeypatch, values, (1, 0), (1, 6))

    assert result.distance_m > 60
    assert result.accumulated_cost < 10
    assert len(result.geometry.coordinates) > 7


def test_invalid_high_cost_cells_are_impassable(tmp_path, monkeypatch) -> None:
    values = np.full((5, 5), 0.1, dtype=np.float32)
    values[2, 1:4] = 2.0
    result = _route(tmp_path, monkeypatch, values, (2, 0), (2, 4))

    assert result.distance_m > 40
    assert result.accumulated_cost < 7


def test_nodata_region_is_avoided(tmp_path, monkeypatch) -> None:
    values = np.full((5, 5), 0.2, dtype=np.float32)
    values[2, 1:4] = -9999
    result = _route(tmp_path, monkeypatch, values, (2, 0), (2, 4))

    assert result.distance_m > 40
    assert result.accumulated_cost > 0


def test_grid_can_route_diagonally(tmp_path, monkeypatch) -> None:
    result = _route(tmp_path, monkeypatch, np.full((2, 2), 0.25), (0, 0), (1, 1))

    assert result.distance_m == pytest.approx(10 * np.sqrt(2))
    assert len(result.geometry.coordinates) == 2


def test_geographic_raster_distance_uses_geodesic_cell_dimensions(tmp_path, monkeypatch) -> None:
    transform = from_origin(-123.0, 38.0, 0.001, 0.001)
    result = _route(
        tmp_path,
        monkeypatch,
        np.full((2, 2), 0.5),
        (0, 0),
        (1, 1),
        transform=transform,
        crs="EPSG:4326",
    )
    geod = Geod(ellps="WGS84")
    _, _, expected_distance = geod.inv(-122.9995, 37.9995, -122.9985, 37.9985)

    assert result.distance_m == pytest.approx(expected_distance)
    assert result.accumulated_cost == pytest.approx(expected_distance * 0.5)


def test_diagonal_corner_cutting_is_prevented(tmp_path, monkeypatch) -> None:
    values = np.array([[0.2, -9999], [-9999, 0.2]], dtype=np.float32)
    _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)

    with pytest.raises(NoRouteError):
        calculate_route(
            tmp_path,
            "dem-id",
            _point_for_cell(0, 0),
            _point_for_cell(1, 1),
        )


@pytest.mark.parametrize(
    ("start", "destination", "message"),
    [
        (GeographicPoint(longitude=0, latitude=0), None, "start point is outside"),
        (None, GeographicPoint(longitude=0, latitude=0), "destination point is outside"),
    ],
)
def test_points_outside_coverage_are_rejected(
    tmp_path, monkeypatch, start, destination, message
) -> None:
    _write_cost_raster(tmp_path, np.full((3, 3), 0.2))
    _activate_cost_map(monkeypatch)
    valid = _point_for_cell(1, 1)

    with pytest.raises(RouteCalculationError, match=message):
        calculate_route(
            tmp_path,
            "dem-id",
            start or valid,
            destination or valid,
        )


def test_point_on_nodata_is_rejected_without_snapping(tmp_path, monkeypatch) -> None:
    values = np.full((3, 3), 0.2, dtype=np.float32)
    values[1, 1] = -9999
    _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)

    with pytest.raises(RouteCalculationError, match="NoData or inaccessible"):
        calculate_route(
            tmp_path, "dem-id", _point_for_cell(1, 1), _point_for_cell(2, 2)
        )


def test_no_path_across_inaccessible_wall(tmp_path, monkeypatch) -> None:
    values = np.full((5, 5), 0.2, dtype=np.float32)
    values[:, 2] = 2.0
    _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)

    with pytest.raises(NoRouteError, match="No valid path"):
        calculate_route(
            tmp_path, "dem-id", _point_for_cell(2, 0), _point_for_cell(2, 4)
        )


def test_geographic_output_and_updated_combined_raster_are_used(tmp_path, monkeypatch) -> None:
    values = np.full((5, 5), 0.1, dtype=np.float32)
    _activate_cost_map(monkeypatch)
    path = _write_cost_raster(tmp_path, values)
    start = _point_for_cell(2, 0)
    destination = _point_for_cell(2, 4)
    first = calculate_route(tmp_path, "dem-id", start, destination)
    first_coordinates = first.geometry.coordinates

    updated = np.full((5, 5), 2.0, dtype=np.float32)
    updated[0, :] = 0.1
    updated[1, 0] = updated[1, 4] = 0.1
    updated[2, 0] = updated[2, 4] = 0.1
    _write_cost_raster(tmp_path, updated)
    second = calculate_route(tmp_path, "dem-id", start, destination)

    assert first_coordinates[0][0] == pytest.approx(start.longitude, abs=1e-8)
    assert first_coordinates[0][1] == pytest.approx(start.latitude, abs=1e-8)
    assert first.geometry.coordinates != second.geometry.coordinates
    assert second.accumulated_cost > first.accumulated_cost
    with rasterio.open(path) as dataset:
        assert dataset.crs.to_string() == CRS


def test_route_api_returns_geojson_line_and_route_metrics(tmp_path, monkeypatch) -> None:
    dem_id = "a" * 32
    directory = tmp_path / dem_id
    directory.mkdir()
    _write_cost_raster(directory, np.full((3, 3), 0.4))
    _activate_cost_map(monkeypatch)
    app.state.dem_storage_dir = tmp_path
    start = _point_for_cell(0, 0)
    destination = _point_for_cell(2, 2)

    with TestClient(app) as client:
        response = client.post(
            f"/api/dem/{dem_id}/route",
            json={"start": start.model_dump(), "destination": destination.model_dump()},
        )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["geometry"]["type"] == "LineString"
    assert len(result["geometry"]["coordinates"]) == 3
    assert result["distance_m"] == pytest.approx(20 * np.sqrt(2))
    assert result["accumulated_cost"] == pytest.approx(result["distance_m"] * 0.4)


def test_alternative_routes_are_diverse_and_do_not_modify_combined_raster(
    tmp_path, monkeypatch
) -> None:
    values = np.full((9, 9), 0.25, dtype=np.float32)
    path = _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)
    before = path.read_bytes()

    result = calculate_route_alternatives(
        tmp_path,
        "dem-id",
        _point_for_cell(4, 0),
        _point_for_cell(4, 8),
        requested_count=3,
    )

    assert 2 <= result.returned_count <= result.requested_count
    assert len(result.routes) == result.returned_count
    for index, first in enumerate(result.routes):
        assert first.name == f"Route {index + 1}"
        assert first.distance_m > 0
        assert first.accumulated_cost == pytest.approx(first.distance_m * 0.25)
        for second in result.routes[index + 1:]:
            first_coordinates = set(first.geometry.coordinates)
            second_coordinates = set(second.geometry.coordinates)
            overlap = len(first_coordinates & second_coordinates) / min(
                len(first_coordinates),
                len(second_coordinates),
            )
            assert overlap < 0.82
    assert result.routes[0].average_slope_degrees == pytest.approx(0)
    assert result.routes[0].average_vegetation_index is None
    assert result.routes[0].average_environmental_cost is None
    assert path.read_bytes() == before


def test_alternative_routes_respect_hard_constraints(tmp_path, monkeypatch) -> None:
    values = np.full((9, 9), 0.25, dtype=np.float32)
    _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)
    geometry = _constraint_polygon_for_projected_cells(4, 5, 3, 6)
    create_constraint(
        tmp_path,
        GeographicConstraintCreate(
            name="Hard block",
            constraint_type="hard",
            kind="polygon",
            geometry=geometry,
        ),
    )

    alternatives = calculate_route_alternatives(
        tmp_path,
        "dem-id",
        _point_for_cell(4, 0),
        _point_for_cell(4, 8),
        requested_count=3,
    )
    forbidden = rasterize(
        [(geometry, 1)],
        out_shape=values.shape,
        transform=from_origin(ORIGIN_X, ORIGIN_Y, 10, 10),
        all_touched=True,
    ).astype(bool)
    inverse = Transformer.from_crs(4326, CRS, always_xy=True)

    assert alternatives.returned_count > 1
    for route in alternatives.routes:
        for longitude, latitude in route.geometry.coordinates:
            x, y = inverse.transform(longitude, latitude)
            row, column = rasterio.transform.rowcol(
                from_origin(ORIGIN_X, ORIGIN_Y, 10, 10),
                x,
                y,
            )
            assert not forbidden[row, column]


def test_alternative_generation_returns_one_route_when_only_one_exists(
    tmp_path, monkeypatch
) -> None:
    _write_cost_raster(tmp_path, np.full((3, 3), 0.4))
    _activate_cost_map(monkeypatch)
    point = _point_for_cell(1, 1)

    result = calculate_route_alternatives(
        tmp_path,
        "dem-id",
        point,
        point,
        requested_count=3,
    )

    assert result.returned_count == 1
    assert result.message is not None


def test_route_alternatives_api_returns_comparison_data(tmp_path, monkeypatch) -> None:
    dem_id = "c" * 32
    directory = tmp_path / dem_id
    directory.mkdir()
    _write_cost_raster(directory, np.full((9, 9), 0.25, dtype=np.float32))
    _activate_cost_map(monkeypatch)
    app.state.dem_storage_dir = tmp_path
    start = _point_for_cell(4, 0)
    destination = _point_for_cell(4, 8)

    with TestClient(app) as client:
        response = client.post(
            f"/api/dem/{dem_id}/routes/alternatives",
            json={
                "start": start.model_dump(),
                "destination": destination.model_dump(),
                "requested_count": 3,
            },
        )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["returned_count"] == len(result["routes"])
    assert len(result["routes"]) > 1
    first = result["routes"][0]
    assert first["name"] == "Route 1"
    assert first["average_slope_degrees"] == pytest.approx(0)
    assert first["average_vegetation_index"] is None


def test_route_similarity_rejects_near_duplicate_grid_paths() -> None:
    first = [(2, column) for column in range(10)]
    nearly_identical = [(2, column) for column in range(9)] + [(3, 9)]
    distinct = [(row, column) for row, column in zip([0, 1, 2, 3, 4], range(5))]

    assert _path_similarity(first, nearly_identical) == pytest.approx(0.9)
    assert _path_similarity(first, nearly_identical) >= 0.82
    assert _path_similarity(first, distinct) < 0.82


def test_routing_reports_when_no_current_combined_cost_map_exists(
    tmp_path, monkeypatch
) -> None:
    _write_cost_raster(tmp_path, np.full((3, 3), 0.2))

    def unavailable_cost_map(directory: Path, dem_id: str) -> CostMapState:
        assert directory.is_dir()
        return CostMapState(
            dem_id=dem_id,
            generated=False,
            factors={},
            landcover_class_costs={},
        )

    monkeypatch.setattr(
        routing,
        "get_cost_map_state",
        unavailable_cost_map,
    )

    with pytest.raises(RouteCalculationError, match="Generate or update the cost map"):
        calculate_route(
            tmp_path, "dem-id", _point_for_cell(0, 0), _point_for_cell(2, 2)
        )


def test_phase4_weighted_raster_update_changes_the_subsequent_route(tmp_path) -> None:
    dem_id = "b" * 32
    directory = tmp_path / dem_id
    directory.mkdir()
    dem_path = directory / "original.tif"
    transform = from_origin(ORIGIN_X, ORIGIN_Y, 10, 10)
    with rasterio.open(
        dem_path,
        "w",
        driver="GTiff",
        width=8,
        height=8,
        count=1,
        dtype="float32",
        crs=CRS,
        transform=transform,
    ) as dataset:
        dataset.write(np.arange(64, dtype=np.float32).reshape(8, 8), 1)
    process_dem(dem_id, "terrain.tif", dem_path, dem_path.stat().st_size, directory)

    fetched = directory / "fetched"
    fetched.mkdir()
    landcover = np.full((8, 8), 50, dtype=np.uint8)
    landcover[2, :] = 10
    with rasterio.open(
        fetched / "landcover.tif",
        "w",
        driver="GTiff",
        width=8,
        height=8,
        count=1,
        dtype="uint8",
        crs=CRS,
        transform=transform,
        nodata=0,
    ) as dataset:
        dataset.write(landcover, 1)

    def preferences(class_10: float, class_50: float) -> CostMapRequest:
        return CostMapRequest(
            factors={
                name: CostFactorPreference(
                    enabled=name == "landcover",
                    weight=100 if name == "landcover" else 1,
                )
                for name in FACTOR_NAMES
            },
            landcover_class_costs={10: class_10, 50: class_50},
        )

    assert generate_cost_map(
        directory, dem_id, preferences(0.0, 1.0)
    ).generated
    start = _point_for_cell(2, 0, transform=transform)
    destination = _point_for_cell(2, 7, transform=transform)
    first = calculate_route(directory, dem_id, start, destination)
    assert generate_cost_map(
        directory, dem_id, preferences(1.0, 0.0)
    ).generated
    second = calculate_route(directory, dem_id, start, destination)

    assert first.geometry.coordinates != second.geometry.coordinates
    assert first.distance_m < second.distance_m
    assert first.accumulated_cost < second.accumulated_cost
    assert second.accumulated_cost < 70


def _constraint_polygon_for_projected_cells(
    column_start: int,
    column_end: int,
    row_start: int,
    row_end: int,
) -> dict:
    transform = from_origin(ORIGIN_X, ORIGIN_Y, 10, 10)
    corners = [
        (column_start, row_start),
        (column_end, row_start),
        (column_end, row_end),
        (column_start, row_end),
        (column_start, row_start),
    ]
    transformer = Transformer.from_crs(CRS, 4326, always_xy=True)
    coordinates = []
    for column, row in corners:
        x = transform.c + column * transform.a
        y = transform.f + row * transform.e
        longitude, latitude = transformer.transform(x, y)
        coordinates.append([longitude, latitude])
    return {"type": "Polygon", "coordinates": [coordinates]}


def test_hard_constraint_blocks_route_and_names_conflict(tmp_path, monkeypatch) -> None:
    values = np.full((5, 5), 0.1, dtype=np.float32)
    _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)
    create_constraint(
        tmp_path,
        GeographicConstraintCreate(
            name="No crossing",
            constraint_type="hard",
            enabled=True,
            penalty=0,
            kind="polygon",
            geometry=_constraint_polygon_for_projected_cells(2, 3, 0, 5),
        ),
    )

    with pytest.raises(RouteCalculationError, match="No crossing"):
        calculate_route(
            tmp_path,
            "dem-id",
            _point_for_cell(2, 2),
            _point_for_cell(2, 4),
        )


def test_soft_constraint_changes_route_cost(tmp_path, monkeypatch) -> None:
    values = np.full((7, 7), 0.1, dtype=np.float32)
    _write_cost_raster(tmp_path, values)
    _activate_cost_map(monkeypatch)
    baseline = calculate_route(
        tmp_path,
        "dem-id",
        _point_for_cell(3, 0),
        _point_for_cell(3, 6),
    )
    create_constraint(
        tmp_path,
        GeographicConstraintCreate(
            name="Prefer avoidance",
            constraint_type="soft",
            enabled=True,
            penalty=2.0,
            kind="polygon",
            geometry=_constraint_polygon_for_projected_cells(3, 4, 2, 5),
        ),
    )
    constrained = calculate_route(
        tmp_path,
        "dem-id",
        _point_for_cell(3, 0),
        _point_for_cell(3, 6),
    )

    assert constrained.accumulated_cost > baseline.accumulated_cost
