from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, RLock
from typing import Iterator
from typing import Any

import geopandas as gpd
import numpy as np
import rasterio
from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, transform as window_transform
from shapely import STRtree, points
from shapely.errors import GEOSException
from shapely.geometry import Polygon

from app.models import (
    CostFactorPreference,
    CostFactorState,
    CostMapInspection,
    CostMapRequest,
    CostMapState,
)
from app.services.layer_cache import LAYER_FILES, fetched_directory, load_status, status_path
from app.services.dem_processing import load_metadata

NODATA = -9999.0
TILE_SIZE = 256
ROAD_DISTANCE_METRES = 1000.0
FACTOR_NAMES = ("slope", "landcover", "roads", "water_bodies", "rivers", "vegetation")
RASTER_FACTORS = {"landcover": ("landcover", "nearest"), "vegetation": ("vegetation", "continuous")}
VECTOR_FACTORS = {
    "roads": "roads",
    "water_bodies": "water_bodies",
    "rivers": "rivers",
}
SOURCES = {
    "slope": "Uploaded DEM",
    "landcover": "ESA WorldCover",
    "roads": "OpenStreetMap",
    "water_bodies": "OpenStreetMap",
    "rivers": "OpenStreetMap",
    "vegetation": "Sentinel-2 L2A",
}
DEFAULT_WEIGHTS = {
    "slope": 1.0,
    "landcover": 1.0,
    "roads": 1.0,
    "water_bodies": 1.0,
    "rivers": 0.8,
    "vegetation": 0.8,
}
DEFAULT_LANDCOVER_COSTS = {
    10: 0.75,   # Tree cover
    20: 0.55,   # Shrubland
    30: 0.30,   # Grassland
    40: 0.45,   # Cropland
    50: 1.00,   # Built-up
    60: 0.15,   # Bare / sparse vegetation
    70: 0.85,   # Snow and ice
    80: 0.95,   # Permanent water bodies
    90: 0.90,   # Herbaceous wetland
    95: 1.00,   # Mangroves
    100: 0.65,  # Moss and lichen
}
_DEM_LOCKS_GUARD = Lock()
_DEM_LOCKS: dict[Path, Any] = {}


class CostMapProcessingError(ValueError):
    pass


def _lock_for_dem(dem_directory: Path) -> RLock:
    key = dem_directory.resolve()
    with _DEM_LOCKS_GUARD:
        return _DEM_LOCKS.setdefault(key, RLock())


def _cost_directory(dem_directory: Path) -> Path:
    return dem_directory / "cost-map"


def _manifest_path(dem_directory: Path) -> Path:
    return _cost_directory(dem_directory) / "manifest.json"


def _load_manifest(dem_directory: Path) -> dict:
    path = _manifest_path(dem_directory)
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CostMapProcessingError("The saved cost-map configuration is invalid.") from error
    if not isinstance(value, dict):
        raise CostMapProcessingError("The saved cost-map configuration is invalid.")
    return value


def _save_manifest(dem_directory: Path, manifest: dict) -> None:
    path = _manifest_path(dem_directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def _source_path(dem_directory: Path, factor: str) -> Path | None:
    if factor == "slope":
        candidates = sorted(dem_directory.glob("original.*"))
        return candidates[0] if candidates else None
    if factor in RASTER_FACTORS:
        layer_name, _ = RASTER_FACTORS[factor]
        return fetched_directory(dem_directory) / LAYER_FILES[layer_name]
    if factor in VECTOR_FACTORS:
        layer_name = VECTOR_FACTORS[factor]
        return fetched_directory(dem_directory) / LAYER_FILES[layer_name]
    return None


def _signature(path: Path | None) -> str:
    if path is None or not path.is_file():
        return "missing"
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def _dem_is_georeferenced(dataset: rasterio.DatasetReader) -> bool:
    return (
        dataset.crs is not None
        and not dataset.transform.is_identity
        and all(math.isfinite(value) for value in dataset.transform)
        and dataset.width >= 2
        and dataset.height >= 2
    )


def _has_valid_pixels(
    dataset: rasterio.DatasetReader,
    allowed_classes: tuple[int, ...] | None = None,
) -> bool:
    for _, window in dataset.block_windows(1):
        values = dataset.read(1, window=window, masked=True)
        valid = ~np.ma.getmaskarray(values) & np.isfinite(values.data)
        if allowed_classes is not None:
            valid &= np.isin(values.data, allowed_classes)
        if np.any(valid):
            return True
    return False


def _valid_geospatial_file(
    path: Path,
    factor: str,
    dem_path: Path | None,
) -> tuple[bool, str | None]:
    try:
        if factor in RASTER_FACTORS:
            if dem_path is None:
                return False, "The uploaded DEM is unavailable."
            with rasterio.open(path) as source, rasterio.open(dem_path) as dem:
                if source.count != 1:
                    return False, "The raster must contain exactly one band."
                if source.crs is None or source.transform.is_identity:
                    return False, "The raster has no usable CRS or geotransform."
                if dem.crs is None or dem.transform.is_identity:
                    return False, "The DEM has no CRS or usable geotransform for alignment."
                source_bounds = transform_bounds(
                    source.crs,
                    dem.crs,
                    *source.bounds,
                    densify_pts=21,
                )
                if (
                    source_bounds[2] <= dem.bounds.left
                    or source_bounds[0] >= dem.bounds.right
                    or source_bounds[3] <= dem.bounds.bottom
                    or source_bounds[1] >= dem.bounds.top
                ):
                    return False, "The raster does not overlap the DEM footprint."
                allowed_classes = (
                    tuple(DEFAULT_LANDCOVER_COSTS)
                    if factor == "landcover"
                    else None
                )
                if not _has_valid_pixels(source, allowed_classes):
                    return False, "The raster contains no valid supported pixels."
                return True, None
        if dem_path is None:
            return False, "The DEM is unavailable for vector alignment."
        with rasterio.open(dem_path) as dem:
            _read_vector_geometries(path, dem)
        return True, None
    except (
        CostMapProcessingError,
        OSError,
        ValueError,
        RuntimeError,
        ProjError,
        GEOSException,
        rasterio.errors.RasterioError,
    ) as error:
        return False, f"{type(error).__name__}: {error}"


def _availability(
    dem_directory: Path,
    manifest: dict | None = None,
) -> dict[str, tuple[bool, str | None]]:
    if manifest is None:
        manifest = _load_manifest(dem_directory)
    signatures = {
        factor: _signature(_source_path(dem_directory, factor))
        for factor in FACTOR_NAMES
    }
    signatures["supporting_status"] = _signature(status_path(dem_directory))
    cached = manifest.get("availability", {})
    if cached.get("signatures") == signatures and isinstance(cached.get("factors"), dict):
        return {
            factor: (
                bool(cached["factors"][factor]["available"]),
                cached["factors"][factor].get("reason"),
            )
            for factor in FACTOR_NAMES
        }

    result: dict[str, tuple[bool, str | None]] = {}
    dem_path = _source_path(dem_directory, "slope")
    if dem_path is None:
        result["slope"] = (False, "No uploaded DEM is available.")
    else:
        try:
            with rasterio.open(dem_path) as dem:
                if not _dem_is_georeferenced(dem):
                    result["slope"] = (
                        False,
                        "A georeferenced DEM at least 2 by 2 pixels is required.",
                    )
                elif not _has_valid_pixels(dem):
                    result["slope"] = (False, "The DEM contains no valid elevation pixels.")
                else:
                    result["slope"] = (True, None)
        except (OSError, rasterio.errors.RasterioError) as error:
            result["slope"] = (False, f"DEM is unreadable: {error}")

    layer_status = load_status(dem_directory)
    for factor in FACTOR_NAMES[1:]:
        path = _source_path(dem_directory, factor)
        if path is None or not path.is_file():
            state = layer_status.get(factor, {})
            error = state.get("error")
            reason = (
                f"Source unavailable: {error}"
                if error
                else f"No {SOURCES[factor]} dataset is available yet."
            )
            result[factor] = (False, reason)
            continue
        result[factor] = _valid_geospatial_file(path, factor, dem_path)
    manifest["availability"] = {
        "signatures": signatures,
        "factors": {
            factor: {"available": available, "reason": reason}
            for factor, (available, reason) in result.items()
        },
    }
    _save_manifest(dem_directory, manifest)
    return result


def _preference_data(
    manifest: dict,
    availability: dict[str, tuple[bool, str | None]],
) -> tuple[dict[str, dict], dict[int, float]]:
    saved_factors = manifest.get("preferences", {}).get("factors", {})
    preferences = {}
    for factor in FACTOR_NAMES:
        available, _ = availability[factor]
        saved = saved_factors.get(factor, {})
        preferences[factor] = {
            "enabled": bool(saved.get("enabled", available)),
            "weight": float(saved.get("weight", DEFAULT_WEIGHTS[factor])),
        }

    saved_costs = manifest.get("preferences", {}).get("landcover_class_costs", {})
    class_costs = dict(DEFAULT_LANDCOVER_COSTS)
    for class_id, cost in saved_costs.items():
        class_costs[int(class_id)] = float(cost)
    return preferences, class_costs


def _factor_generated(
    dem_directory: Path, factor: str, signature: str, factor_manifest: dict
) -> bool:
    factor_path = _cost_directory(dem_directory) / f"{factor}.tif"
    return (
        factor_manifest.get("signature") == signature
        and factor_manifest.get("status") == "available"
        and factor_path.is_file()
    )


def _get_cost_map_state_unlocked(dem_directory: Path, dem_id: str) -> CostMapState:
    manifest = _load_manifest(dem_directory)
    availability = _availability(dem_directory, manifest)
    preferences, class_costs = _preference_data(manifest, availability)
    factor_manifest = manifest.get("factors", {})
    states = {}
    for factor in FACTOR_NAMES:
        available, reason = availability[factor]
        signature = _signature(_source_path(dem_directory, factor))
        cached = factor_manifest.get(factor, {})
        generated = _factor_generated(dem_directory, factor, signature, cached)
        if cached.get("signature") == signature and cached.get("status") == "unavailable":
            available = False
            reason = cached.get("reason") or "No valid pixels or features cover the DEM."
        states[factor] = CostFactorState(
            name=factor,
            available=available,
            status="available" if available else "unavailable",
            source=SOURCES[factor],
            reason=reason,
            generated=generated,
            enabled=preferences[factor]["enabled"],
            weight=preferences[factor]["weight"],
        )
    combined_preview = _cost_directory(dem_directory) / "combined.png"
    combined_raster = _cost_directory(dem_directory) / "combined.tif"
    combined_manifest = manifest.get("combined", {})
    expected_factors = {
        name
        for name in FACTOR_NAMES
        if states[name].available
        and states[name].enabled
        and states[name].weight > 0
        and states[name].generated
    }
    used_factors = set(combined_manifest.get("factors", []))
    signatures_match = all(
        combined_manifest.get("source_signatures", {}).get(name)
        == _signature(_source_path(dem_directory, name))
        for name in used_factors
    )
    weights_match = combined_manifest.get("weights", {}) == {
        name: preferences[name]["weight"] for name in used_factors
    }
    classes_match = (
        "landcover" not in used_factors
        or {
            int(class_id): float(score)
            for class_id, score in combined_manifest.get("landcover_class_costs", {}).items()
        }
        == class_costs
    )
    generated = (
        combined_preview.is_file()
        and combined_raster.is_file()
        and expected_factors == used_factors
        and signatures_match
        and weights_match
        and classes_match
    )
    updated_at = manifest.get("updated_at")
    return CostMapState(
        dem_id=dem_id,
        generated=generated,
        factors=states,
        landcover_class_costs=class_costs,
        updated_at=updated_at,
    )


def get_cost_map_state(dem_directory: Path, dem_id: str) -> CostMapState:
    with _lock_for_dem(dem_directory):
        return _get_cost_map_state_unlocked(dem_directory, dem_id)


def _windows(width: int, height: int) -> Iterator[Window]:
    for row in range(0, height, TILE_SIZE):
        for column in range(0, width, TILE_SIZE):
            yield Window(
                column,
                row,
                min(TILE_SIZE, width - column),
                min(TILE_SIZE, height - row),
            )


def _grid_profile(dem: rasterio.DatasetReader, dtype: str, nodata: int | float) -> dict:
    profile = dem.profile.copy()
    profile.update(
        driver="GTiff",
        count=1,
        dtype=dtype,
        nodata=nodata,
        compress="deflate",
        tiled=True,
        blockxsize=TILE_SIZE,
        blockysize=TILE_SIZE,
    )
    profile.pop("blockxsize", None)
    profile.pop("blockysize", None)
    profile.pop("tiled", None)
    return profile


def _write_aligned_raster(
    source_path: Path,
    output_path: Path,
    dem: rasterio.DatasetReader,
    categorical: bool,
) -> int:
    with rasterio.open(source_path) as source:
        if source.crs is None or source.transform.is_identity:
            raise CostMapProcessingError("Supporting raster has no usable georeferencing.")
        is_integer = np.dtype(source.dtypes[0]).kind in "iu"
        dtype = source.dtypes[0] if categorical and is_integer else "float32"
        nodata = 0 if categorical and is_integer else NODATA
        profile = _grid_profile(dem, dtype, nodata)
        profile.update(width=dem.width, height=dem.height, transform=dem.transform, crs=dem.crs)
        temporary_path = output_path.with_suffix(".tmp.tif")
        valid_count = 0
        with rasterio.open(temporary_path, "w", **profile) as output:
            output.set_band_description(1, source.descriptions[0] or source_path.stem)
            for window in _windows(dem.width, dem.height):
                shape = (int(window.height), int(window.width))
                destination = np.full(shape, nodata, dtype=np.dtype(dtype))
                reproject(
                    source=rasterio.band(source, 1),
                    destination=destination,
                    src_transform=source.transform,
                    src_crs=source.crs,
                    src_nodata=source.nodata if source.nodata is not None else (0 if categorical else None),
                    dst_transform=window_transform(window, dem.transform),
                    dst_crs=dem.crs,
                    dst_nodata=nodata,
                    resampling=Resampling.nearest if categorical else Resampling.bilinear,
                    init_dest_nodata=True,
                )
                if not categorical:
                    destination[~np.isfinite(destination)] = nodata
                valid_count += int(np.count_nonzero(destination != nodata))
                output.write(destination, 1, window=window)
        temporary_path.replace(output_path)
        return valid_count


def _write_slope(dem: rasterio.DatasetReader, output_path: Path) -> int:
    crs = CRS.from_user_input(dem.crs)
    if crs.is_geographic:
        center_x, center_y = dem.transform * (dem.width / 2, dem.height / 2)
        latitude = Transformer.from_crs(crs, 4326, always_xy=True).transform(center_x, center_y)[1]
        x_scale = 111320.0 * max(abs(math.cos(math.radians(latitude))), 1e-6)
        y_scale = 110574.0
    else:
        axes = crs.axis_info
        x_scale = axes[0].unit_conversion_factor if axes else 1.0
        y_scale = axes[1].unit_conversion_factor if len(axes) > 1 else x_scale
        x_scale = x_scale or 1.0
        y_scale = y_scale or x_scale

    transform = dem.transform
    a, b = transform.a * x_scale, transform.b * x_scale
    d, e = transform.d * y_scale, transform.e * y_scale
    determinant = a * e - b * d
    if abs(determinant) < 1e-12:
        raise CostMapProcessingError("The DEM geotransform is degenerate.")
    units = (dem.tags(1).get("units") or dem.tags().get("units") or "m").lower()
    elevation_scale = 0.3048 if units in {"ft", "foot", "feet", "us survey foot"} else 1.0

    profile = _grid_profile(dem, "float32", NODATA)
    profile.update(width=dem.width, height=dem.height, transform=dem.transform, crs=dem.crs)
    temporary_path = output_path.with_suffix(".tmp.tif")
    valid_count = 0
    with rasterio.open(temporary_path, "w", **profile) as output:
        output.set_band_description(1, "Normalized slope traversal cost")
        for window in _windows(dem.width, dem.height):
            row, column = int(window.row_off), int(window.col_off)
            height, width = int(window.height), int(window.width)
            row_start, column_start = max(0, row - 1), max(0, column - 1)
            row_end, column_end = min(dem.height, row + height + 1), min(dem.width, column + width + 1)
            expanded = Window(column_start, row_start, column_end - column_start, row_end - row_start)
            elevation = dem.read(1, window=expanded, masked=True).astype(np.float64)
            data = np.ma.filled(elevation, 0) * elevation_scale
            invalid = np.ma.getmaskarray(elevation) | ~np.isfinite(data)
            if data.shape[0] < 2 or data.shape[1] < 2:
                continue
            dz_drow, dz_dcolumn = np.gradient(data)
            dz_dx = (e * dz_dcolumn - d * dz_drow) / determinant
            dz_dy = (-b * dz_dcolumn + a * dz_drow) / determinant
            slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
            local_row, local_column = row - row_start, column - column_start
            slope = slope[local_row:local_row + height, local_column:local_column + width]
            invalid = invalid[local_row:local_row + height, local_column:local_column + width]
            # A 3x3 neighbourhood avoids inventing gradients across NoData holes.
            invalid_neighbours = np.zeros_like(invalid)
            expanded_invalid = np.pad(
                np.ma.getmaskarray(elevation) | ~np.isfinite(np.ma.filled(elevation, 0)),
                1,
                constant_values=False,
            )
            for row_shift in range(3):
                for column_shift in range(3):
                    invalid_neighbours |= expanded_invalid[
                        local_row + row_shift:local_row + row_shift + height,
                        local_column + column_shift:local_column + column_shift + width,
                    ]
            invalid |= invalid_neighbours
            cost = np.clip(slope / 60.0, 0, 1).astype(np.float32)
            cost[invalid] = NODATA
            valid_count += int(np.count_nonzero(~invalid))
            output.write(cost, 1, window=window)
    temporary_path.replace(output_path)
    return valid_count


def _read_vector_geometries(path: Path, dem: rasterio.DatasetReader) -> list:
    features = gpd.read_file(path)
    if features.crs is None:
        raise CostMapProcessingError("Vector source has no CRS.")
    features = features[features.geometry.notna() & ~features.geometry.is_empty]
    if features.empty:
        raise CostMapProcessingError("Vector source contains no usable geometries.")
    projected = features.to_crs(dem.crs)
    footprint = Polygon(
        [
            dem.transform @ (0, 0),
            dem.transform @ (dem.width, 0),
            dem.transform @ (dem.width, dem.height),
            dem.transform @ (0, dem.height),
        ]
    )
    geometries = [
        geometry
        for geometry in projected.geometry
        if geometry is not None and not geometry.is_empty and geometry.intersects(footprint)
    ]
    if not geometries:
        raise CostMapProcessingError("Vector source has no features within the DEM footprint.")
    return geometries


def _distance_scale_metres(crs: CRS, dem: rasterio.DatasetReader) -> float:
    if crs.is_geographic:
        center_x, center_y = dem.transform * (dem.width / 2, dem.height / 2)
        latitude = Transformer.from_crs(crs, 4326, always_xy=True).transform(center_x, center_y)[1]
        x_scale = 111320.0 * max(abs(math.cos(math.radians(latitude))), 1e-6)
        return math.sqrt(x_scale * 110574.0)
    axes = crs.axis_info
    return (axes[0].unit_conversion_factor if axes else 1.0) or 1.0


def _write_vector_factor(
    factor: str,
    geometries: list,
    dem: rasterio.DatasetReader,
    output_path: Path,
) -> int:
    profile = _grid_profile(dem, "float32", NODATA)
    profile.update(width=dem.width, height=dem.height, transform=dem.transform, crs=dem.crs)
    temporary_path = output_path.with_suffix(".tmp.tif")
    valid_count = 0
    tree = STRtree(geometries) if factor == "roads" else None
    distance_scale = _distance_scale_metres(CRS.from_user_input(dem.crs), dem)
    with rasterio.open(temporary_path, "w", **profile) as output:
        output.set_band_description(
            1,
            "Normalized distance-from-road cost" if factor == "roads" else "Soft mapped-feature cost",
        )
        for window in _windows(dem.width, dem.height):
            height, width = int(window.height), int(window.width)
            if factor == "roads":
                rows = np.arange(int(window.row_off), int(window.row_off) + height, dtype=np.float64) + 0.5
                columns = np.arange(int(window.col_off), int(window.col_off) + width, dtype=np.float64) + 0.5
                column_grid, row_grid = np.meshgrid(columns, rows)
                transform = dem.transform
                xs = transform.c + transform.a * column_grid + transform.b * row_grid
                ys = transform.f + transform.d * column_grid + transform.e * row_grid
                point_array = points(xs.ravel(), ys.ravel())
                _, distances = tree.query_nearest(point_array, return_distance=True, all_matches=False)
                costs = np.clip(
                    distances.reshape(height, width) * distance_scale / ROAD_DISTANCE_METRES,
                    0,
                    1,
                ).astype(np.float32)
            else:
                burned = rasterize(
                    ((geometry, 1) for geometry in geometries),
                    out_shape=(height, width),
                    transform=window_transform(window, dem.transform),
                    fill=0,
                    all_touched=True,
                    dtype="uint8",
                )
                costs = burned.astype(np.float32)
            dem_values = dem.read(1, window=window, masked=True)
            valid = ~np.ma.getmaskarray(dem_values) & np.isfinite(dem_values.data)
            costs[~valid] = NODATA
            valid_count += int(np.count_nonzero(valid))
            output.write(costs, 1, window=window)
    temporary_path.replace(output_path)
    return valid_count


def _write_raster_factor(
    factor: str,
    aligned_path: Path,
    output_path: Path,
    dem: rasterio.DatasetReader,
    class_costs: dict[int, float],
) -> int:
    valid_count = 0
    profile = _grid_profile(dem, "float32", NODATA)
    profile.update(width=dem.width, height=dem.height, transform=dem.transform, crs=dem.crs)
    temporary_path = output_path.with_suffix(".tmp.tif")
    with rasterio.open(aligned_path) as aligned, rasterio.open(temporary_path, "w", **profile) as output:
        output.set_band_description(
            1,
            "ESA WorldCover class traversal cost" if factor == "landcover" else "NDVI environmental cost",
        )
        for window in _windows(dem.width, dem.height):
            values = aligned.read(1, window=window, masked=True)
            valid = ~np.ma.getmaskarray(values) & np.isfinite(values.data)
            cost = np.full(values.shape, NODATA, dtype=np.float32)
            if factor == "landcover":
                for class_id, score in class_costs.items():
                    selected = valid & (values.data == class_id)
                    cost[selected] = score
                valid &= cost != NODATA
            else:
                cost[valid] = ((np.clip(values.data[valid], -1, 1) + 1) / 2).astype(np.float32)
            valid_count += int(np.count_nonzero(valid))
            output.write(cost, 1, window=window)
    temporary_path.replace(output_path)
    return valid_count


def _write_preview(
    source_path: Path,
    output_path: Path,
    geographic_bounds: tuple[float, float, float, float],
) -> None:
    with rasterio.open(source_path) as source:
        west, south, east, north = geographic_bounds
        scale = min(1.0, 1024 / max(source.width, source.height))
        width, height = max(1, round(source.width * scale)), max(1, round(source.height * scale))
        destination_transform = from_bounds(west, south, east, north, width, height)
        values = np.full((height, width), np.nan, dtype=np.float32)
        reproject(
            source=rasterio.band(source, 1),
            destination=values,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source.nodata,
            dst_transform=destination_transform,
            dst_crs="EPSG:4326",
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
    valid = np.isfinite(values)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    safe_values = np.nan_to_num(values, nan=0.0)
    rgba[:, :, 0] = np.interp(safe_values, [0, 0.5, 1], [47, 241, 217]).astype(np.uint8)
    rgba[:, :, 1] = np.interp(safe_values, [0, 0.5, 1], [158, 206, 65]).astype(np.uint8)
    rgba[:, :, 2] = np.interp(safe_values, [0, 0.5, 1], [102, 83, 51]).astype(np.uint8)
    rgba[:, :, 3] = valid.astype(np.uint8) * 220
    from PIL import Image

    Image.fromarray(rgba, mode="RGBA").save(output_path, format="PNG", optimize=True)


def _write_combined(
    dem_directory: Path,
    dem: rasterio.DatasetReader,
    preferences: dict[str, CostFactorPreference],
    geographic_bounds: tuple[float, float, float, float],
) -> int:
    active = [
        name for name, preference in preferences.items()
        if preference.enabled and preference.weight > 0
    ]
    if not active:
        raise CostMapProcessingError("Enable at least one available cost factor with a weight above zero.")
    paths = {name: _cost_directory(dem_directory) / f"{name}.tif" for name in active}
    if not any(path.is_file() for path in paths.values()):
        raise CostMapProcessingError("No enabled cost factors have generated data.")

    output_path = _cost_directory(dem_directory) / "combined.tif"
    temporary_path = output_path.with_suffix(".tmp.tif")
    profile = _grid_profile(dem, "float32", NODATA)
    profile.update(width=dem.width, height=dem.height, transform=dem.transform, crs=dem.crs)
    valid_count = 0
    with rasterio.open(temporary_path, "w", **profile) as output:
        output.set_band_description(1, "Normalized weighted traversal cost")
        with rasterio.open(dem.name) as dem_source:
            factor_datasets = {
                name: rasterio.open(path)
                for name, path in paths.items()
                if path.is_file()
            }
            try:
                for window in _windows(dem.width, dem.height):
                    dem_values = dem_source.read(1, window=window, masked=True)
                    dem_valid = ~np.ma.getmaskarray(dem_values) & np.isfinite(dem_values.data)
                    weighted_sum = np.zeros(dem_valid.shape, dtype=np.float64)
                    weight_sum = np.zeros(dem_valid.shape, dtype=np.float64)
                    for name, dataset in factor_datasets.items():
                        weight = preferences[name].weight
                        values = dataset.read(1, window=window, masked=True)
                        valid = (
                            dem_valid
                            & ~np.ma.getmaskarray(values)
                            & np.isfinite(values.data)
                        )
                        weighted_sum[valid] += values.data[valid] * weight
                        weight_sum[valid] += weight
                    valid = dem_valid & (weight_sum > 0)
                    combined = np.full(dem_valid.shape, NODATA, dtype=np.float32)
                    combined[valid] = (weighted_sum[valid] / weight_sum[valid]).astype(np.float32)
                    valid_count += int(np.count_nonzero(valid))
                    output.write(combined, 1, window=window)
            finally:
                for dataset in factor_datasets.values():
                    dataset.close()
    temporary_path.replace(output_path)
    if valid_count == 0:
        raise CostMapProcessingError("Enabled factors have no valid coverage over the DEM.")
    _write_preview(
        output_path,
        _cost_directory(dem_directory) / "combined.png",
        geographic_bounds,
    )
    return valid_count


def _generate_cost_map_unlocked(
    dem_directory: Path,
    dem_id: str,
    request: CostMapRequest,
) -> CostMapState:
    unknown_factors = set(request.factors) - set(FACTOR_NAMES)
    if unknown_factors:
        raise CostMapProcessingError(f"Unknown cost factor(s): {', '.join(sorted(unknown_factors))}.")
    missing_factors = set(FACTOR_NAMES) - set(request.factors)
    if missing_factors:
        raise CostMapProcessingError("A preference is required for every cost factor.")
    invalid_classes = set(request.landcover_class_costs) - set(DEFAULT_LANDCOVER_COSTS)
    if invalid_classes:
        raise CostMapProcessingError(
            f"Unsupported ESA WorldCover class value(s): {', '.join(map(str, sorted(invalid_classes)))}."
        )
    if any(not math.isfinite(value) or not 0 <= value <= 1 for value in request.landcover_class_costs.values()):
        raise CostMapProcessingError("Land-cover class costs must be numbers from 0 to 1.")

    availability = _availability(dem_directory)
    manifest = _load_manifest(dem_directory)
    _, default_class_costs = _preference_data({}, availability)
    class_costs = dict(default_class_costs)
    class_costs.update(request.landcover_class_costs)
    preferences = request.factors
    active = [
        name for name in FACTOR_NAMES
        if availability[name][0] and preferences[name].enabled and preferences[name].weight > 0
    ]
    if not active:
        raise CostMapProcessingError("Enable at least one available cost factor with a weight above zero.")

    cost_directory = _cost_directory(dem_directory)
    cost_directory.mkdir(parents=True, exist_ok=True)
    factor_manifest = manifest.get("factors", {})
    try:
        dem_path = _source_path(dem_directory, "slope")
        if dem_path is None:
            raise CostMapProcessingError("The uploaded DEM is unavailable.")
        with rasterio.open(dem_path) as dem:
            if not _dem_is_georeferenced(dem):
                raise CostMapProcessingError(
                    "Cost-map generation requires a georeferenced DEM at least 2 by 2 pixels."
                )
            geographic = load_metadata(dem_directory).geographic_bounds
            if geographic is None:
                raise CostMapProcessingError("The DEM cannot be transformed to WGS84 for map display.")
            preview_bounds = (geographic.west, geographic.south, geographic.east, geographic.north)
            for factor in FACTOR_NAMES:
                available, reason = availability[factor]
                if not available:
                    continue
                source_path = _source_path(dem_directory, factor)
                signature = _signature(source_path)
                cached = factor_manifest.get(factor, {})
                output_path = cost_directory / f"{factor}.tif"
                saved_class_costs = {
                    int(class_id): float(score)
                    for class_id, score in (cached.get("class_costs") or {}).items()
                }
                if (
                    _factor_generated(dem_directory, factor, signature, cached)
                    and not (factor == "landcover" and saved_class_costs != class_costs)
                ):
                    continue
                try:
                    if factor == "slope":
                        valid_count = _write_slope(dem, output_path)
                    elif factor in RASTER_FACTORS:
                        layer_name, kind = RASTER_FACTORS[factor]
                        aligned_path = cost_directory / f"aligned-{layer_name}.tif"
                        aligned_signature = cached.get("aligned_signature")
                        if aligned_signature != signature or not aligned_path.is_file():
                            valid_count = _write_aligned_raster(
                                source_path, aligned_path, dem, categorical=kind == "nearest"
                            )
                            factor_manifest[factor] = {
                                **cached,
                                "aligned_signature": signature,
                                "aligned_valid_count": valid_count,
                            }
                        valid_count = _write_raster_factor(
                            factor, aligned_path, output_path, dem, class_costs
                        )
                    else:
                        geometries = _read_vector_geometries(source_path, dem)
                        valid_count = _write_vector_factor(factor, geometries, dem, output_path)
                    if not valid_count:
                        factor_manifest[factor] = {
                            "signature": signature,
                            "status": "unavailable",
                            "reason": "The dataset has no valid coverage over the DEM.",
                        }
                        continue
                    _write_preview(
                        output_path,
                        cost_directory / f"{factor}.png",
                        preview_bounds,
                    )
                    factor_manifest[factor] = {
                        **factor_manifest.get(factor, {}),
                        "signature": signature,
                        "status": "available",
                        "valid_pixel_count": valid_count,
                        "class_costs": class_costs if factor == "landcover" else None,
                    }
                except (
                    CostMapProcessingError,
                    OSError,
                    ValueError,
                    RuntimeError,
                    ProjError,
                    GEOSException,
                    rasterio.errors.RasterioError,
                ) as error:
                    factor_manifest[factor] = {
                        "signature": signature,
                        "status": "unavailable",
                        "reason": f"{type(error).__name__}: {error}",
                    }

            effective_preferences = {
                name: preference
                for name, preference in preferences.items()
                if availability[name][0]
                and preference.enabled
                and preference.weight > 0
                and _factor_generated(
                    dem_directory,
                    name,
                    _signature(_source_path(dem_directory, name)),
                    factor_manifest.get(name, {}),
                )
            }
            if not effective_preferences:
                unavailable = [
                    factor_manifest.get(name, {}).get("reason")
                    for name in active
                    if factor_manifest.get(name, {}).get("status") == "unavailable"
                ]
                detail = f" {unavailable[0]}" if unavailable else ""
                manifest.update(factors=factor_manifest)
                _save_manifest(dem_directory, manifest)
                raise CostMapProcessingError(
                    "No enabled factors produced usable data; the cost map was not generated."
                    + detail
                )
            _write_combined(dem_directory, dem, effective_preferences, preview_bounds)
    except CostMapProcessingError:
        raise

    saved_preferences = {
        "factors": {
            name: {"enabled": preference.enabled, "weight": preference.weight}
            for name, preference in preferences.items()
        },
        "landcover_class_costs": {str(name): cost for name, cost in class_costs.items()},
    }
    manifest.update(
        preferences=saved_preferences,
        factors=factor_manifest,
        combined={
            "factors": list(effective_preferences),
            "weights": {
                name: preference.weight
                for name, preference in effective_preferences.items()
            },
            "source_signatures": {
                name: _signature(_source_path(dem_directory, name))
                for name in effective_preferences
            },
            "landcover_class_costs": (
                {str(name): cost for name, cost in class_costs.items()}
                if "landcover" in effective_preferences
                else {}
            ),
        },
        updated_at=datetime.now(timezone.utc).isoformat(),
    )
    _save_manifest(dem_directory, manifest)
    return get_cost_map_state(dem_directory, dem_id)


def generate_cost_map(
    dem_directory: Path,
    dem_id: str,
    request: CostMapRequest,
) -> CostMapState:
    with _lock_for_dem(dem_directory):
        return _generate_cost_map_unlocked(dem_directory, dem_id, request)


def _inspect_cost_map_unlocked(
    dem_directory: Path,
    dem_id: str,
    longitude: float,
    latitude: float,
) -> CostMapInspection:
    if not math.isfinite(longitude) or not math.isfinite(latitude):
        raise CostMapProcessingError("Inspection coordinates must be finite numbers.")
    dem_path = _source_path(dem_directory, "slope")
    if dem_path is None:
        raise CostMapProcessingError("The uploaded DEM is unavailable.")
    with rasterio.open(dem_path) as dem:
        if dem.crs is None:
            raise CostMapProcessingError("The DEM has no CRS, so map coordinates cannot be inspected.")
        x, y = Transformer.from_crs(4326, dem.crs, always_xy=True).transform(
            longitude,
            latitude,
            errcheck=True,
        )
        if not math.isfinite(x) or not math.isfinite(y):
            return CostMapInspection(
                longitude=longitude,
                latitude=latitude,
                inside_dem=False,
                factors={name: None for name in FACTOR_NAMES},
            )
        row, column = dem.index(x, y)
        inside = 0 <= row < dem.height and 0 <= column < dem.width
        if not inside:
            return CostMapInspection(
                longitude=longitude,
                latitude=latitude,
                inside_dem=False,
                factors={name: None for name in FACTOR_NAMES},
            )
        dem_value = dem.read(1, window=Window(column, row, 1, 1), masked=True)[0, 0]
        if np.ma.is_masked(dem_value) or not np.isfinite(dem_value):
            return CostMapInspection(
                longitude=longitude,
                latitude=latitude,
                inside_dem=True,
                factors={name: None for name in FACTOR_NAMES},
            )
        values: dict[str, float | None] = {}
        for factor in FACTOR_NAMES:
            path = _cost_directory(dem_directory) / f"{factor}.tif"
            if not path.is_file():
                values[factor] = None
                continue
            with rasterio.open(path) as layer:
                value = layer.read(1, window=Window(column, row, 1, 1), masked=True)[0, 0]
                values[factor] = None if np.ma.is_masked(value) or not np.isfinite(value) else float(value)
        combined_path = _cost_directory(dem_directory) / "combined.tif"
        combined = None
        if combined_path.is_file():
            with rasterio.open(combined_path) as layer:
                value = layer.read(1, window=Window(column, row, 1, 1), masked=True)[0, 0]
                if not np.ma.is_masked(value) and np.isfinite(value):
                    combined = float(value)
        return CostMapInspection(
            longitude=longitude,
            latitude=latitude,
            inside_dem=True,
            combined_cost=combined,
            factors=values,
        )


def inspect_cost_map(
    dem_directory: Path,
    dem_id: str,
    longitude: float,
    latitude: float,
) -> CostMapInspection:
    with _lock_for_dem(dem_directory):
        return _inspect_cost_map_unlocked(
            dem_directory,
            dem_id,
            longitude,
            latitude,
        )
