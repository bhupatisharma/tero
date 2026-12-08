from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import planetary_computer
import rasterio
from affine import Affine
from pystac import Item
from pystac_client import Client
from pystac_client.stac_api_io import StacApiIO
from rasterio.enums import Resampling
from rasterio.errors import WindowError
from rasterio.features import geometry_window
from rasterio.windows import Window
from rasterio.warp import reproject, transform_geom
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry


STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
MAX_CANDIDATE_SCENES = 100
MAX_SCENES_PER_TILE = 1
NDVI_BLOCK_ROWS = 256
SCL_CLEAR_VALUES = {4, 5, 6, 7}


def _select_best_scene_per_tile(
    items: list[Item],
    footprint: BaseGeometry,
) -> list[Item]:
    scenes_by_tile = {}
    for item in items:
        properties = getattr(item, "properties", {}) or {}
        tile = properties.get("s2:mgrs_tile") or item.id
        geometry = getattr(item, "geometry", None)
        coverage = shape(geometry).intersection(footprint).area if geometry else 0.0
        cloud_cover = properties.get("eo:cloud_cover")
        try:
            cloud_cover = float(cloud_cover) if cloud_cover is not None else 100.0
        except (TypeError, ValueError):
            cloud_cover = 100.0
        scenes_by_tile.setdefault(tile, []).append((coverage, cloud_cover, item))
    selected = []
    for scenes in scenes_by_tile.values():
        scenes.sort(key=lambda scene: (-scene[0], scene[1]))
        selected.extend(item for _, _, item in scenes[:MAX_SCENES_PER_TILE])
    return selected


def _scene_window(dem: rasterio.DatasetReader, item: Item) -> Window | None:
    geometry = getattr(item, "geometry", None)
    if not geometry:
        return Window(0, 0, dem.width, dem.height)
    projected_geometry = transform_geom("EPSG:4326", dem.crs, geometry)
    try:
        window = geometry_window(dem, [projected_geometry])
    except WindowError:
        return None
    window = window.intersection(Window(0, 0, dem.width, dem.height))
    window = window.round_offsets().round_lengths()
    return window if window.width > 0 and window.height > 0 else None


def _calculate_scene_ndvi(
    item: Item,
    window: Window,
    dem_crs: rasterio.crs.CRS,
    dem_transform: Affine,
) -> tuple[np.ndarray | None, str | None]:
    with rasterio.Env(
        GDAL_HTTP_CONNECTTIMEOUT=10,
        GDAL_HTTP_TIMEOUT=30,
        GDAL_HTTP_MAX_RETRY=3,
        GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES",
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    ):
        assets = planetary_computer.sign(item).assets
        if not {"B04", "B08", "SCL"}.issubset(assets):
            return None, f"{item.id}: missing B04, B08, or SCL asset"

        width, height = int(window.width), int(window.height)
        destination_transform = rasterio.windows.transform(window, dem_transform)
        red = np.full((height, width), np.nan, dtype=np.float32)
        nir = np.full((height, width), np.nan, dtype=np.float32)
        for asset_name, destination in (("B04", red), ("B08", nir)):
            with rasterio.open(assets[asset_name].href) as source:
                reproject(
                    source=rasterio.band(source, 1),
                    destination=destination,
                    src_transform=source.transform,
                    src_crs=source.crs,
                    dst_transform=destination_transform,
                    dst_crs=dem_crs,
                    dst_nodata=np.nan,
                    resampling=Resampling.bilinear,
                )

        scl_data = np.zeros((height, width), dtype=np.uint8)
        with rasterio.open(assets["SCL"].href) as scl_source:
            reproject(
                source=rasterio.band(scl_source, 1),
                destination=scl_data,
                src_transform=scl_source.transform,
                src_crs=scl_source.crs,
                dst_transform=destination_transform,
                dst_crs=dem_crs,
                dst_nodata=0,
                resampling=Resampling.nearest,
            )

        denominator = nir + red
        valid = (
            np.isin(scl_data, tuple(SCL_CLEAR_VALUES))
            & np.isfinite(red)
            & np.isfinite(nir)
            & (denominator != 0)
        )
        if not valid.any():
            return None, f"{item.id}: no clear pixels overlap the DEM"
        scene_ndvi = np.zeros((height, width), dtype=np.float32)
        np.divide(nir - red, denominator, out=scene_ndvi, where=valid)
        scene_ndvi[valid] += 2.0
        return scene_ndvi, None


def fetch_ndvi(dem_path: str | Path, output_path: str | Path) -> dict:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    from app.geospatial.footprint import calculate_dem_footprint

    crs, _, wgs84, bounds = calculate_dem_footprint(dem_path)
    catalog = Client.open(
        STAC_URL,
        stac_io=StacApiIO(timeout=(5, 20), max_retries=2),
    )
    search = catalog.search(
        collections=["sentinel-2-l2a"],
        intersects=mapping(wgs84),
        datetime=f"{(datetime.now(timezone.utc).year - 2)}-01-01/{datetime.now(timezone.utc).date()}",
        query={"eo:cloud_cover": {"lt": 95}},
        max_items=MAX_CANDIDATE_SCENES,
    )
    items = _select_best_scene_per_tile(list(search.items()), wgs84)
    if not items:
        raise ValueError("No suitable Sentinel-2 imagery was found")

    with TemporaryDirectory(prefix=".tero-ndvi-", dir=output_path.parent) as temp_dir:
        stack_path = Path(temp_dir) / "scenes.tif"
        with rasterio.open(dem_path) as dem:
            dst_profile = dem.profile.copy()
            dst_profile.update(
                driver="GTiff",
                count=1,
                dtype="float32",
                nodata=-9999.0,
                compress="deflate",
                tiled=True,
                blockxsize=256,
                blockysize=256,
            )
            stack_profile = dst_profile.copy()
            stack_profile.update(count=len(items), nodata=0.0)
            scene_errors = []
            scene_count = 0
            scene_windows = []
            for item in items:
                window = _scene_window(dem, item)
                if window is None:
                    scene_errors.append(f"{item.id}: scene does not overlap the DEM")
                else:
                    scene_windows.append((item, window))

            with rasterio.open(stack_path, "w", **stack_profile) as stack:
                for item, window in scene_windows:
                    try:
                        scene_ndvi, error = _calculate_scene_ndvi(
                            item,
                            window,
                            dem.crs,
                            dem.transform,
                        )
                    except (OSError, rasterio.errors.RasterioError) as error:
                        scene_errors.append(
                            f"{item.id}: {type(error).__name__} reading signed raster assets"
                        )
                        continue
                    if error:
                        scene_errors.append(error)
                        continue
                    if scene_ndvi is None:
                        scene_errors.append(f"{item.id}: scene produced no NDVI data")
                        continue
                    stack.write(scene_ndvi, scene_count + 1, window=window)
                    scene_count += 1

            if not scene_count:
                detail = "; ".join(scene_errors[:3]) or "no usable clear pixels"
                raise ValueError(
                    f"Sentinel-2 scenes were found, but none produced NDVI data: {detail}"
                )

            valid_pixel_count = 0
            with rasterio.open(stack_path) as stack, rasterio.open(
                output_path,
                "w",
                **dst_profile,
            ) as output:
                output.set_band_description(1, "NDVI")
                output.update_tags(
                    1,
                    source="Sentinel-2 L2A",
                    licence="CC-BY-4.0",
                    cloud_mask="only SCL classes 4,5,6,7 retained",
                )
                for row in range(0, dem.height, NDVI_BLOCK_ROWS):
                    height = min(NDVI_BLOCK_ROWS, dem.height - row)
                    window = Window(0, row, dem.width, height)
                    scenes = stack.read(
                        indexes=list(range(1, scene_count + 1)),
                        window=window,
                        masked=True,
                    )
                    median = np.ma.median(scenes, axis=0)
                    valid_pixel_count += int(median.count())
                    median_values = median.filled(0).astype(np.float32) - 2.0
                    median_values[np.ma.getmaskarray(median)] = -9999.0
                    output.write(
                        median_values,
                        1,
                        window=window,
                    )
            if not valid_pixel_count:
                raise ValueError("Sentinel-2 scenes produced no valid NDVI pixels for the DEM")
    return {
        "source": "Sentinel-2 L2A via Microsoft Planetary Computer",
        "licence": "CC-BY-4.0",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "crs": crs.to_string(),
        "bounds": bounds,
        "scene_count": scene_count,
    }
