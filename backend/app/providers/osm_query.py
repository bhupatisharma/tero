from __future__ import annotations

import os
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import geopandas as gpd
import osmnx as ox
import pandas as pd
from shapely import wkt
from shapely.geometry import Polygon


DEFAULT_OVERPASS_ENDPOINTS = (
    "https://overpass.kumi.systems/api",
    "https://overpass.private.coffee/api",
    "https://overpass-api.de/api",
)
_configured_endpoints = os.getenv("TERO_OVERPASS_ENDPOINTS")
OVERPASS_ENDPOINTS = tuple(
    endpoint.strip().rstrip("/")
    for endpoint in (
        _configured_endpoints.split(",")
        if _configured_endpoints is not None
        else DEFAULT_OVERPASS_ENDPOINTS
    )
    if endpoint.strip()
)
if not OVERPASS_ENDPOINTS:
    raise ValueError("TERO_OVERPASS_ENDPOINTS must contain at least one endpoint URL")
OSM_QUERY_TILE_SIZE_DEGREES = 0.5
OSM_REQUEST_TIMEOUT_SECONDS = 12
OSM_QUERY_TIMEOUT_SECONDS = 120
_query_lock = Lock()


def _query_worker(
    polygon_wkt: str,
    tags: dict[str, bool | str | list[str]],
    output_path: str,
    connection,
) -> None:
    try:
        from app.geospatial.footprint import split_aoi

        ox.settings.overpass_rate_limit = False
        ox.settings.requests_timeout = OSM_REQUEST_TIMEOUT_SECONDS
        ox.settings.overpass_settings = "[out:json][timeout:10]"
        tiles = split_aoi(wkt.loads(polygon_wkt), OSM_QUERY_TILE_SIZE_DEGREES)
        unavailable_endpoints = set()
        endpoint_errors = []
        frames = []
        for tile in tiles:
            tile_succeeded = False
            for endpoint in OVERPASS_ENDPOINTS:
                if endpoint in unavailable_endpoints:
                    continue
                ox.settings.overpass_url = endpoint
                try:
                    features = ox.features_from_polygon(tile, tags)
                except ox._errors.InsufficientResponseError as error:
                    if str(error).startswith("No matching features."):
                        tile_succeeded = True
                        break
                    unavailable_endpoints.add(endpoint)
                    message = " ".join(str(error).split())[:600]
                    endpoint_errors.append(f"{type(error).__name__}: {message}")
                except Exception as error:
                    unavailable_endpoints.add(endpoint)
                    message = " ".join(str(error).split())[:600]
                    endpoint_errors.append(f"{type(error).__name__}: {message}")
                else:
                    if features is not None and not features.empty:
                        frames.append(features)
                    tile_succeeded = True
                    break
            if not tile_succeeded:
                detail = "; ".join(endpoint_errors[:3]) or "No Overpass endpoint is available"
                connection.send(
                    (
                        0,
                        f"{detail}; OpenStreetMap query was incomplete at "
                        f"tile bounds {tuple(round(value, 5) for value in tile.bounds)}",
                    )
                )
                return

        if not frames:
            connection.send((0, None))
            return
        features = gpd.GeoDataFrame(
            pd.concat(frames, ignore_index=True),
            geometry="geometry",
            crs=frames[0].crs,
        )
        features.to_file(output_path, driver="GeoJSON")
        connection.send((len(features), None))
    except Exception as error:
        connection.send((0, f"{type(error).__name__}: {error}"))
    finally:
        connection.close()


def query_osm_features(
    polygon: Polygon,
    tags: dict[str, bool | str | list[str]],
    label: str,
) -> gpd.GeoDataFrame:
    with TemporaryDirectory(prefix="tero-osm-") as directory:
        output_path = Path(directory) / "features.geojson"
        context = get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(
            target=_query_worker,
            args=(polygon.wkt, tags, str(output_path), sender),
        )
        with _query_lock:
            process.start()
            sender.close()
            process.join(OSM_QUERY_TIMEOUT_SECONDS)
            if process.is_alive():
                process.terminate()
                process.join(5)
                if process.is_alive():
                    process.kill()
                    process.join()
                receiver.close()
                raise TimeoutError(
                    f"OpenStreetMap {label} query timed out after "
                    f"{OSM_QUERY_TIMEOUT_SECONDS} seconds"
                )

        if not receiver.poll():
            receiver.close()
            raise RuntimeError(
                f"OpenStreetMap {label} query worker exited unexpectedly "
                f"(exit code {process.exitcode})"
            )
        feature_count, error = receiver.recv()
        receiver.close()
        if error:
            raise RuntimeError(f"OpenStreetMap {label} query failed: {error}")
        if not feature_count:
            raise ValueError(f"No {label} features were found in OpenStreetMap")

        frame = gpd.read_file(output_path)
        if frame.crs is None:
            frame = frame.set_crs("EPSG:4326")
        elif frame.crs.to_epsg() != 4326:
            frame = frame.to_crs("EPSG:4326")
        return frame
