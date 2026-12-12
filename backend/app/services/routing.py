from __future__ import annotations

import heapq
import math
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import rasterize
from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError
from rasterio.windows import Window
from shapely.geometry import shape
from shapely.ops import transform

from app.models import (
    GeographicPoint,
    RouteAlternativesResponse,
    RouteLineGeometry,
    RouteResponse,
)
from app.services.cost_map import (
    CostMapProcessingError,
    _cost_directory,
    _lock_for_dem,
    get_cost_map_state,
)
from app.services.constraints import ConstraintProcessingError, load_constraints
from app.services.layer_cache import LAYER_FILES, fetched_directory
from app.services.routing_acceleration import astar as accelerated_astar

ROUTE_BLOCK_SIZE = 128
ROUTE_BLOCK_CACHE_SIZE = 16
DEFAULT_ALTERNATIVE_COUNT = 3
MAX_ALTERNATIVE_COUNT = 5
ROUTE_DIVERSITY_PENALTY = 5.0
ROUTE_SIMILARITY_THRESHOLD = 0.82
MAX_ALTERNATIVE_ATTEMPTS_PER_ROUTE = 3
_DIRECTIONS = (
    (-1, -1), (-1, 0), (-1, 1),
    (0, -1),             (0, 1),
    (1, -1),  (1, 0),    (1, 1),
)


class RouteCalculationError(ValueError):
    pass


class NoRouteError(RouteCalculationError):
    pass


@dataclass(frozen=True)
class _CalculatedRoute:
    response: RouteResponse
    path: list[tuple[int, int]]


class _CostRaster:
    def __init__(
        self,
        dataset: rasterio.DatasetReader,
        hard_constraints: dict[str, np.ndarray] | None = None,
        soft_penalty: np.ndarray | None = None,
        temporary_penalty: np.ndarray | None = None,
    ) -> None:
        self.dataset = dataset
        self.blocks: OrderedDict[tuple[int, int], np.ma.MaskedArray] = OrderedDict()
        self.hard_constraints = hard_constraints or {}
        self.soft_penalty = soft_penalty
        self.temporary_penalty = temporary_penalty

    def minimum_valid_cost(self) -> float | None:
        minimum = math.inf
        for _, window in self.dataset.block_windows(1):
            values = self.dataset.read(1, window=window, masked=True)
            data = values.data
            valid = (
                ~np.ma.getmaskarray(values)
                & np.isfinite(data)
                & (data >= 0)
                & (data <= 1)
            )
            if np.any(valid):
                minimum = min(minimum, float(np.min(data[valid])))
        return minimum if math.isfinite(minimum) else None

    def cost(self, row: int, column: int) -> float | None:
        if any(mask[row, column] for mask in self.hard_constraints.values()):
            return None
        block_row, block_column = row // ROUTE_BLOCK_SIZE, column // ROUTE_BLOCK_SIZE
        key = (block_row, block_column)
        values = self.blocks.get(key)
        if values is None:
            row_start = block_row * ROUTE_BLOCK_SIZE
            column_start = block_column * ROUTE_BLOCK_SIZE
            window = Window(
                column_start,
                row_start,
                min(ROUTE_BLOCK_SIZE, self.dataset.width - column_start),
                min(ROUTE_BLOCK_SIZE, self.dataset.height - row_start),
            )
            values = self.dataset.read(1, window=window, masked=True)
            self.blocks[key] = values
            if len(self.blocks) > ROUTE_BLOCK_CACHE_SIZE:
                self.blocks.popitem(last=False)
        else:
            self.blocks.move_to_end(key)

        value = values[row % ROUTE_BLOCK_SIZE, column % ROUTE_BLOCK_SIZE]
        if np.ma.is_masked(value):
            return None
        cost = float(value)
        if not math.isfinite(cost) or not 0 <= cost <= 1:
            return None
        if self.soft_penalty is not None:
            cost += float(self.soft_penalty[row, column])
        if self.temporary_penalty is not None:
            cost += float(self.temporary_penalty[row, column])
        return cost


def _point_cell(
    point: GeographicPoint,
    dataset: rasterio.DatasetReader,
    cost_raster: _CostRaster,
    label: str,
) -> tuple[int, int]:
    try:
        transformer = Transformer.from_crs(
            CRS.from_epsg(4326), dataset.crs, always_xy=True
        )
        x, y = transformer.transform(point.longitude, point.latitude, errcheck=True)
    except (ProjError, ValueError) as error:
        raise RouteCalculationError(
            f"The {label} point cannot be transformed to the cost raster CRS."
        ) from error
    if not math.isfinite(x) or not math.isfinite(y):
        raise RouteCalculationError(
            f"The {label} point cannot be transformed to the cost raster CRS."
        )

    row, column = dataset.index(x, y)
    if not (0 <= row < dataset.height and 0 <= column < dataset.width):
        raise RouteCalculationError(
            f"The {label} point is outside the cost raster coverage. Select another location."
        )
    for name, mask in cost_raster.hard_constraints.items():
        if bool(mask[row, column]):
            raise RouteCalculationError(
                f"The {label} point falls inside enabled hard constraint '{name}'. Select another location."
            )
    if cost_raster.cost(row, column) is None:
        raise RouteCalculationError(
            f"The {label} point is in a NoData or inaccessible cell. Select another location."
        )
    return row, column


def _route_distance_function(
    dataset: rasterio.DatasetReader, crs: CRS
):
    transform = dataset.transform
    if crs.is_geographic:
        to_geographic = Transformer.from_crs(crs, CRS.from_epsg(4326), always_xy=True)
        geod = crs.get_geod()

        @lru_cache(maxsize=16384)
        def center(row: int, column: int) -> tuple[float, float]:
            x, y = transform @ (column + 0.5, row + 0.5)
            longitude, latitude = to_geographic.transform(x, y, errcheck=True)
            return longitude, latitude

        def distance(first: tuple[int, int], second: tuple[int, int]) -> float:
            lon1, lat1 = center(*first)
            lon2, lat2 = center(*second)
            _, _, metres = geod.inv(lon1, lat1, lon2, lat2)
            return abs(float(metres))

        def geographic_coordinates(path: list[tuple[int, int]]) -> list[tuple[float, float]]:
            return [center(row, column) for row, column in path]

        return distance, geographic_coordinates

    axes = crs.axis_info
    x_scale = axes[0].unit_conversion_factor if axes else 1.0
    y_scale = axes[1].unit_conversion_factor if len(axes) > 1 else x_scale
    if not x_scale or not math.isfinite(x_scale) or not y_scale or not math.isfinite(y_scale):
        raise RouteCalculationError("The cost raster CRS has unsupported linear units.")

    def distance(first: tuple[int, int], second: tuple[int, int]) -> float:
        delta_column = second[1] - first[1]
        delta_row = second[0] - first[0]
        delta_x = (transform.a * delta_column + transform.b * delta_row) * x_scale
        delta_y = (transform.d * delta_column + transform.e * delta_row) * y_scale
        return math.hypot(delta_x, delta_y)

    to_geographic = Transformer.from_crs(crs, CRS.from_epsg(4326), always_xy=True)

    def geographic_coordinates(path: list[tuple[int, int]]) -> list[tuple[float, float]]:
        positions = [
            transform @ (column + 0.5, row + 0.5)
            for row, column in path
        ]
        longitudes, latitudes = to_geographic.transform(
            [position[0] for position in positions],
            [position[1] for position in positions],
            errcheck=True,
        )
        return list(zip(longitudes, latitudes))

    return distance, geographic_coordinates


def _accelerated_costs(
    dataset: rasterio.DatasetReader,
    hard_constraints: dict[str, np.ndarray] | None = None,
    soft_penalty: np.ndarray | None = None,
    temporary_penalty: np.ndarray | None = None,
) -> tuple[np.ndarray, float]:
    raster = dataset.read(1, masked=True)
    costs = np.ascontiguousarray(raster.data)
    valid = np.isfinite(costs)
    valid &= costs >= 0
    valid &= costs <= 1
    if np.ma.is_masked(raster):
        valid &= ~np.ma.getmaskarray(raster)
    if hard_constraints:
        hard_mask = np.zeros(costs.shape, dtype=bool)
        for mask in hard_constraints.values():
            hard_mask |= mask
        valid &= ~hard_mask
    if soft_penalty is not None:
        costs = costs.astype(np.float64)
        costs[valid] += soft_penalty[valid]
    if temporary_penalty is not None:
        if costs.dtype != np.float64:
            costs = costs.astype(np.float64)
        costs[valid] += temporary_penalty[valid]
    if not np.any(valid):
        raise RouteCalculationError("The combined cost raster contains no traversable cells.")
    minimum_cost = float(np.min(costs, where=valid, initial=np.inf))
    costs[~valid] = -1
    return costs, minimum_cost


def _accelerated_heuristic(
    dataset: rasterio.DatasetReader,
    crs: CRS,
    goal: tuple[int, int],
    minimum_cost: float,
) -> np.ndarray:
    transform = dataset.transform
    heuristic = np.empty((dataset.height, dataset.width), dtype=np.float32)
    columns = np.arange(dataset.width, dtype=np.float64) + 0.5

    if crs.is_geographic:
        to_geographic = Transformer.from_crs(crs, CRS.from_epsg(4326), always_xy=True)
        geod = crs.get_geod()
        goal_x, goal_y = transform @ (goal[1] + 0.5, goal[0] + 0.5)
        goal_longitude, goal_latitude = to_geographic.transform(
            goal_x, goal_y, errcheck=True
        )
        goal_longitudes = np.full(dataset.width, goal_longitude)
        goal_latitudes = np.full(dataset.width, goal_latitude)
        for row in range(dataset.height):
            x = transform.a * columns + transform.b * (row + 0.5) + transform.c
            y = transform.d * columns + transform.e * (row + 0.5) + transform.f
            longitudes, latitudes = to_geographic.transform(x, y, errcheck=True)
            _, _, distances = geod.inv(
                longitudes,
                latitudes,
                goal_longitudes,
                goal_latitudes,
            )
            distances = np.abs(distances) * minimum_cost
            heuristic[row] = np.nextafter(
                distances.astype(np.float32), np.float32(0)
            )
        return heuristic

    axes = crs.axis_info
    x_scale = axes[0].unit_conversion_factor if axes else 1.0
    y_scale = axes[1].unit_conversion_factor if len(axes) > 1 else x_scale
    goal_x, goal_y = transform @ (goal[1] + 0.5, goal[0] + 0.5)
    for row in range(dataset.height):
        x = (
            transform.a * columns
            + transform.b * (row + 0.5)
            + transform.c
            - goal_x
        ) * x_scale
        y = (
            transform.d * columns
            + transform.e * (row + 0.5)
            + transform.f
            - goal_y
        ) * y_scale
        distances = np.hypot(x, y) * minimum_cost
        heuristic[row] = np.nextafter(
            distances.astype(np.float32), np.float32(0)
        )
    return heuristic


def _accelerated_step_distances(
    dataset: rasterio.DatasetReader,
    crs: CRS,
    distance_between,
) -> tuple[np.ndarray, bool] | None:
    if crs.is_geographic:
        transform = dataset.transform
        if abs(transform.b) > 1e-14 or abs(transform.d) > 1e-14:
            return None
        distances = np.zeros((dataset.height, len(_DIRECTIONS)), dtype=np.float64)
        center_column = dataset.width // 2
        for row in range(dataset.height):
            for index, (row_step, column_step) in enumerate(_DIRECTIONS):
                next_row = row + row_step
                if 0 <= next_row < dataset.height:
                    distances[row, index] = distance_between(
                        (row, center_column),
                        (next_row, center_column + column_step),
                    )
        return distances, True

    distances = np.array(
        [
            [
                distance_between((0, 0), (row_step, column_step))
                for row_step, column_step in _DIRECTIONS
            ]
        ],
        dtype=np.float64,
    )
    return distances, False


def _reconstruct_accelerated_path(
    parents: np.ndarray,
    start: tuple[int, int],
    goal: tuple[int, int],
    width: int,
) -> list[tuple[int, int]]:
    start_id = start[0] * width + start[1]
    current_id = goal[0] * width + goal[1]
    path = [current_id]
    while current_id != start_id:
        current_id = int(parents[current_id])
        if current_id < 0:
            raise NoRouteError("No valid path exists between the selected points.")
        path.append(current_id)
    path.reverse()
    return [(node // width, node % width) for node in path]


def _constraint_rasters(
    dataset: rasterio.DatasetReader,
    dem_directory: Path,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    hard_constraints: dict[str, np.ndarray] = {}
    soft_penalty = np.zeros((dataset.height, dataset.width), dtype=np.float64)
    try:
        constraints = load_constraints(dem_directory)
    except ConstraintProcessingError:
        constraints = []

    raster_crs = CRS.from_user_input(dataset.crs)
    transformer = Transformer.from_crs(CRS.from_epsg(4326), raster_crs, always_xy=True)
    for constraint in constraints:
        if not constraint.enabled:
            continue
        geometry = shape(constraint.geometry)
        try:
            transformed = transform(transformer.transform, geometry)
        except (ProjError, ValueError) as error:
            raise RouteCalculationError(
                f"Constraint '{constraint.name}' could not be transformed to the raster CRS."
            ) from error
        if transformed.is_empty:
            continue
        mask = rasterize(
            [(transformed.__geo_interface__, 1)],
            out_shape=(dataset.height, dataset.width),
            transform=dataset.transform,
            fill=0,
            dtype="uint8",
            all_touched=True,
        ).astype(bool)
        if constraint.constraint_type == "hard":
            hard_constraints[constraint.name] = mask
        else:
            soft_penalty = np.maximum(
                soft_penalty,
                np.where(mask, constraint.penalty, 0),
            )
    return hard_constraints, soft_penalty


def _sample_path_raster(
    raster_path: Path,
    reference: rasterio.DatasetReader,
    path: list[tuple[int, int]],
) -> list[float | None]:
    if not raster_path.is_file():
        return [None] * len(path)
    with rasterio.open(raster_path) as source:
        source_crs = CRS.from_user_input(source.crs) if source.crs else None
        reference_crs = CRS.from_user_input(reference.crs)
        transformer = (
            Transformer.from_crs(reference_crs, source_crs, always_xy=True)
            if source_crs and source_crs != reference_crs
            else None
        )
        positions = []
        for row, column in path:
            x, y = reference.transform @ (column + 0.5, row + 0.5)
            if transformer:
                x, y = transformer.transform(x, y, errcheck=True)
            positions.append((x, y))
        values: list[float | None] = []
        for sampled in source.sample(positions, indexes=1, masked=True):
            value = sampled[0]
            if np.ma.is_masked(value) or not math.isfinite(float(value)):
                values.append(None)
            else:
                values.append(float(value))
        return values


def _route_characteristics(
    dem_directory: Path,
    reference: rasterio.DatasetReader,
    path: list[tuple[int, int]],
    distance_between,
) -> dict[str, float | None]:
    dem_path = next(iter(sorted(dem_directory.glob("original.*"))), None)
    elevation = (
        _sample_path_raster(dem_path, reference, path)
        if dem_path
        else [None] * len(path)
    )
    if dem_path:
        with rasterio.open(dem_path) as dem:
            units = (dem.tags(1).get("units") or dem.tags().get("units") or "m").lower()
        vertical_scale = (
            0.3048 if units in {"ft", "foot", "feet"} else
            1200 / 3937 if units == "us survey foot" else
            1.0
        )
        elevation = [
            value * vertical_scale if value is not None else None
            for value in elevation
        ]
    valid_elevations = [value for value in elevation if value is not None]
    slopes = [
        math.degrees(math.atan(abs(second - first) / distance))
        for first, second, current, following in zip(
            elevation,
            elevation[1:],
            path,
            path[1:],
        )
        if first is not None
        and second is not None
        and (distance := distance_between(current, following)) > 0
    ]
    differences = [
        second - first
        for first, second in zip(elevation, elevation[1:])
        if first is not None and second is not None
    ]

    fetched = fetched_directory(dem_directory)
    vegetation_values = _sample_path_raster(
        fetched / LAYER_FILES["vegetation"],
        reference,
        path,
    )
    vegetation = [value for value in vegetation_values if value is not None]
    environmental_values: list[float] = []
    for factor_name in ("landcover", "vegetation"):
        factor_values = _sample_path_raster(
            _cost_directory(dem_directory) / f"{factor_name}.tif",
            reference,
            path,
        )
        environmental_values.extend(
            value for value in factor_values if value is not None
        )

    return {
        "average_slope_degrees": float(np.mean(slopes)) if slopes else None,
        "maximum_slope_degrees": max(slopes) if slopes else None,
        "average_elevation_m": float(np.mean(valid_elevations)) if valid_elevations else None,
        "minimum_elevation_m": min(valid_elevations) if valid_elevations else None,
        "maximum_elevation_m": max(valid_elevations) if valid_elevations else None,
        "elevation_gain_m": sum(max(0.0, difference) for difference in differences) if differences else None,
        "elevation_loss_m": sum(max(0.0, -difference) for difference in differences) if differences else None,
        "average_vegetation_index": float(np.mean(vegetation)) if vegetation else None,
        "average_environmental_cost": (
            float(np.mean(environmental_values)) if environmental_values else None
        ),
    }


def _path_similarity(
    first: list[tuple[int, int]],
    second: list[tuple[int, int]],
) -> float:
    first_cells = set(first)
    second_cells = set(second)
    return len(first_cells & second_cells) / max(1, min(len(first_cells), len(second_cells)))


def _astar(
    grid: _CostRaster,
    start: tuple[int, int],
    goal: tuple[int, int],
    distance_between,
    minimum_cost: float,
) -> tuple[list[tuple[int, int]], float]:
    width = grid.dataset.width
    start_id = start[0] * width + start[1]
    goal_id = goal[0] * width + goal[1]
    g_score = {start_id: 0.0}
    f_score = {start_id: minimum_cost * distance_between(start, goal)}
    open_set = [(f_score[start_id], g_score[start_id], 0, start_id)]
    sequence = 1
    closed_set: set[int] = set()
    parents: dict[int, int] = {}
    directions = (
        (-1, -1), (-1, 0), (-1, 1),
        (0, -1),             (0, 1),
        (1, -1),  (1, 0),    (1, 1),
    )

    while open_set:
        _, current_g, _, current_id = heapq.heappop(open_set)
        if current_id in closed_set or current_g != g_score.get(current_id):
            continue
        if current_id == goal_id:
            path_ids = [goal_id]
            while path_ids[-1] != start_id:
                path_ids.append(parents[path_ids[-1]])
            path_ids.reverse()
            path = [(node // width, node % width) for node in path_ids]
            return path, current_g
        closed_set.add(current_id)
        current = (current_id // width, current_id % width)
        current_cost = grid.cost(*current)
        if current_cost is None:
            continue

        for row_step, column_step in directions:
            neighbor = (current[0] + row_step, current[1] + column_step)
            if not (
                0 <= neighbor[0] < grid.dataset.height
                and 0 <= neighbor[1] < width
            ):
                continue
            neighbor_cost = grid.cost(*neighbor)
            if neighbor_cost is None:
                continue
            if row_step and column_step:
                if (
                    grid.cost(current[0] + row_step, current[1]) is None
                    or grid.cost(current[0], current[1] + column_step) is None
                ):
                    continue

            neighbor_id = neighbor[0] * width + neighbor[1]
            if neighbor_id in closed_set:
                continue
            movement_distance = distance_between(current, neighbor)
            edge_cost = movement_distance * (current_cost + neighbor_cost) / 2
            tentative_g = current_g + edge_cost
            if tentative_g >= g_score.get(neighbor_id, math.inf):
                continue
            parents[neighbor_id] = current_id
            g_score[neighbor_id] = tentative_g
            f_score[neighbor_id] = (
                tentative_g + minimum_cost * distance_between(neighbor, goal)
            )
            heapq.heappush(
                open_set, (f_score[neighbor_id], tentative_g, sequence, neighbor_id)
            )
            sequence += 1

    raise NoRouteError("No valid path exists between the selected points.")


def _calculate_route_unlocked(
    dem_directory: Path,
    dem_id: str,
    start_point: GeographicPoint,
    destination_point: GeographicPoint,
    temporary_penalty: np.ndarray | None = None,
) -> _CalculatedRoute:
    try:
        state = get_cost_map_state(dem_directory, dem_id)
    except CostMapProcessingError as error:
        raise RouteCalculationError(f"The cost map is unavailable: {error}") from error
    if not state.generated:
        raise RouteCalculationError(
            "No valid combined cost map is available. Generate or update the cost map before routing."
        )

    raster_path = dem_directory / "cost-map" / "combined.tif"
    if not raster_path.is_file():
        raise RouteCalculationError("The generated combined cost raster is unavailable.")

    try:
        with rasterio.open(raster_path) as dataset:
            if (
                dataset.count != 1
                or dataset.crs is None
                or dataset.transform.is_identity
                or not all(math.isfinite(value) for value in dataset.transform)
                or abs(
                    dataset.transform.a * dataset.transform.e
                    - dataset.transform.b * dataset.transform.d
                ) < 1e-18
                or dataset.width < 1
                or dataset.height < 1
            ):
                raise RouteCalculationError(
                    "The combined cost raster is invalid or has no usable georeferencing."
                )
            crs = CRS.from_user_input(dataset.crs)
            dem_paths = sorted(dem_directory.glob("original.*"))
            if not dem_paths:
                raise RouteCalculationError("The uploaded DEM is unavailable.")
            with rasterio.open(dem_paths[0]) as dem:
                if (
                    dem.crs is None
                    or dem.width != dataset.width
                    or dem.height != dataset.height
                    or CRS.from_user_input(dem.crs) != crs
                    or dem.transform != dataset.transform
                ):
                    raise RouteCalculationError(
                        "The combined cost raster does not match the uploaded DEM grid."
                    )
            hard_constraints, soft_penalty = _constraint_rasters(dataset, dem_directory)
            grid = _CostRaster(
                dataset,
                hard_constraints,
                soft_penalty,
                temporary_penalty,
            )
            start = _point_cell(start_point, dataset, grid, "start")
            destination = _point_cell(destination_point, dataset, grid, "destination")
            distance_between, geographic_coordinates = _route_distance_function(dataset, crs)
            accelerated_steps = None
            if dataset.width * dataset.height <= np.iinfo(np.int32).max:
                accelerated_steps = _accelerated_step_distances(
                    dataset, crs, distance_between
                )
            if accelerated_steps is None:
                minimum_cost = grid.minimum_valid_cost()
                if minimum_cost is None:
                    raise RouteCalculationError(
                        "The combined cost raster contains no traversable cells."
                    )
                path, accumulated_cost = _astar(
                    grid, start, destination, distance_between, minimum_cost
                )
            else:
                step_distances, step_distances_by_row = accelerated_steps
                costs, minimum_cost = _accelerated_costs(
                    dataset,
                    hard_constraints,
                    soft_penalty,
                    temporary_penalty,
                )
                heuristic = _accelerated_heuristic(
                    dataset, crs, destination, minimum_cost
                )
                row_steps = np.array(
                    [direction[0] for direction in _DIRECTIONS], dtype=np.int8
                )
                column_steps = np.array(
                    [direction[1] for direction in _DIRECTIONS], dtype=np.int8
                )
                parents, accumulated_cost, _ = accelerated_astar(
                    costs,
                    step_distances,
                    step_distances_by_row,
                    heuristic.ravel(),
                    row_steps,
                    column_steps,
                    start[0] * dataset.width + start[1],
                    destination[0] * dataset.width + destination[1],
                )
                if not math.isfinite(accumulated_cost):
                    raise NoRouteError(
                        "No valid path exists between the selected points."
                    )
                path = _reconstruct_accelerated_path(
                    parents, start, destination, dataset.width
                )
            distance_m = sum(
                distance_between(first, second)
                for first, second in zip(path, path[1:])
            )
            reporting_grid = _CostRaster(dataset, hard_constraints, soft_penalty)
            accumulated_cost = 0.0
            for first, second in zip(path, path[1:]):
                first_cost = reporting_grid.cost(*first)
                second_cost = reporting_grid.cost(*second)
                if first_cost is None or second_cost is None:
                    raise RouteCalculationError(
                        "A calculated route intersects an inaccessible cell."
                    )
                accumulated_cost += (
                    distance_between(first, second)
                    * (first_cost + second_cost)
                    / 2
                )
            coordinates = geographic_coordinates(path)
            if len(coordinates) == 1:
                coordinates.append(coordinates[0])
            if any(
                not math.isfinite(longitude) or not math.isfinite(latitude)
                for longitude, latitude in coordinates
            ):
                raise RouteCalculationError(
                    "The calculated route could not be transformed to geographic coordinates."
                )
            characteristics = _route_characteristics(
                dem_directory,
                dataset,
                path,
                distance_between,
            )
            response = RouteResponse(
                geometry=RouteLineGeometry(coordinates=coordinates),
                distance_m=distance_m,
                accumulated_cost=accumulated_cost,
                **characteristics,
            )
            return _CalculatedRoute(response=response, path=path)
    except (OSError, rasterio.errors.RasterioError, ProjError, ValueError) as error:
        if isinstance(error, RouteCalculationError):
            raise
        raise RouteCalculationError(
            f"The combined cost raster could not be read or routed: {error}"
        ) from error


def calculate_route(
    dem_directory: Path,
    dem_id: str,
    start: GeographicPoint,
    destination: GeographicPoint,
) -> RouteResponse:
    with _lock_for_dem(dem_directory):
        return _calculate_route_unlocked(
            dem_directory,
            dem_id,
            start,
            destination,
        ).response


def calculate_route_alternatives(
    dem_directory: Path,
    dem_id: str,
    start: GeographicPoint,
    destination: GeographicPoint,
    requested_count: int = DEFAULT_ALTERNATIVE_COUNT,
) -> RouteAlternativesResponse:
    if not 1 <= requested_count <= MAX_ALTERNATIVE_COUNT:
        raise RouteCalculationError(
            f"Requested alternatives must be between 1 and {MAX_ALTERNATIVE_COUNT}."
        )
    with _lock_for_dem(dem_directory):
        routes: list[_CalculatedRoute] = [
            _calculate_route_unlocked(dem_directory, dem_id, start, destination)
        ]
        used_penalty: np.ndarray | None = None
        attempted = 0
        attempt_limit = max(
            1,
            (requested_count - 1) * MAX_ALTERNATIVE_ATTEMPTS_PER_ROUTE,
        )
        stop_reason: str | None = None
        while len(routes) < requested_count and attempted < attempt_limit:
            attempted += 1
            previous = routes[-1].path
            if used_penalty is None:
                raster_path = dem_directory / "cost-map" / "combined.tif"
                with rasterio.open(raster_path) as dataset:
                    used_penalty = np.zeros(
                        (dataset.height, dataset.width),
                        dtype=np.float64,
                    )
            for row, column in set(previous[1:-1]):
                used_penalty[row, column] += ROUTE_DIVERSITY_PENALTY
            try:
                candidate = _calculate_route_unlocked(
                    dem_directory,
                    dem_id,
                    start,
                    destination,
                    used_penalty.copy(),
                )
            except NoRouteError:
                stop_reason = "No additional route was available without crossing inaccessible cells."
                break
            except RouteCalculationError as error:
                stop_reason = f"Stopped generating alternatives: {error}"
                break
            if any(
                _path_similarity(candidate.path, existing.path)
                >= ROUTE_SIMILARITY_THRESHOLD
                for existing in routes
            ):
                if attempted >= attempt_limit:
                    stop_reason = "Only meaningfully different routes are included."
                    break
                continue
            routes.append(candidate)
        if len(routes) < requested_count and stop_reason is None:
            stop_reason = "Only meaningfully different routes are included."

        named_routes = [
            route.response.model_copy(
                update={
                    "route_id": f"route-{index}",
                    "name": f"Route {index}",
                }
            )
            for index, route in enumerate(routes, start=1)
        ]
        return RouteAlternativesResponse(
            routes=named_routes,
            requested_count=requested_count,
            returned_count=len(named_routes),
            message=stop_reason,
        )
