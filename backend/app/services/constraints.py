from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Iterable

from pyproj import CRS, Transformer
from shapely.geometry import shape
from shapely.ops import transform

from app.models import (
    GeographicConstraint,
    GeographicConstraintCreate,
    GeographicConstraintImport,
    GeographicConstraintUpdate,
)


class ConstraintProcessingError(ValueError):
    pass


def constraints_path(dem_directory: Path) -> Path:
    return dem_directory / "constraints.json"


def load_constraints(dem_directory: Path) -> list[GeographicConstraint]:
    path = constraints_path(dem_directory)
    if not path.is_file():
        return []
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values, list):
            raise ConstraintProcessingError("Constraint storage is invalid.")
        return [GeographicConstraint.model_validate(value) for value in values]
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise ConstraintProcessingError("Constraint storage could not be read.") from error


def _write_constraints(dem_directory: Path, constraints: Iterable[GeographicConstraint]) -> None:
    path = constraints_path(dem_directory)
    path.write_text(
        json.dumps([constraint.model_dump() for constraint in constraints], indent=2),
        encoding="utf-8",
    )


def _geometry_is_supported(value: dict) -> bool:
    return isinstance(value, dict) and value.get("type") in {"Polygon", "MultiPolygon"}


def validate_polygon_geometry(value: dict) -> dict:
    if not _geometry_is_supported(value):
        raise ConstraintProcessingError("Geometry must be a Polygon or MultiPolygon.")
    try:
        geometry = shape(value)
    except (TypeError, ValueError) as error:
        raise ConstraintProcessingError("Invalid GeoJSON geometry coordinates.") from error
    if geometry.is_empty:
        raise ConstraintProcessingError("Polygon geometry is empty.")
    if not geometry.is_valid:
        raise ConstraintProcessingError("Polygon geometry is invalid or self-intersecting.")
    return value


def _source_crs(geojson: dict) -> CRS:
    crs_value = geojson.get("crs")
    if not crs_value:
        return CRS.from_epsg(4326)
    name = None
    if isinstance(crs_value, dict):
        properties = crs_value.get("properties")
        if isinstance(properties, dict):
            name = properties.get("name")
    elif isinstance(crs_value, str):
        name = crs_value
    if not name:
        raise ConstraintProcessingError("GeoJSON CRS information is missing or unsupported.")
    try:
        return CRS.from_user_input(name)
    except Exception as error:
        raise ConstraintProcessingError(f"Unsupported GeoJSON CRS: {name}") from error


def _geometry_to_wgs84(value: dict, source_crs: CRS) -> dict:
    geometry = shape(value)
    if not geometry.is_valid:
        raise ConstraintProcessingError("Imported geometry is invalid or self-intersecting.")
    if source_crs == CRS.from_epsg(4326):
        result = geometry
    else:
        try:
            transformer = Transformer.from_crs(source_crs, CRS.from_epsg(4326), always_xy=True)
            result = transform(transformer.transform, geometry)
        except Exception as error:
            raise ConstraintProcessingError("Imported geometry could not be transformed to WGS84.") from error
    if result.is_empty:
        raise ConstraintProcessingError("Imported geometry is empty.")
    return {
        "type": result.geom_type,
        "coordinates": result.__geo_interface__["coordinates"],
    }


def import_geojson(dem_directory: Path, request: GeographicConstraintImport) -> list[GeographicConstraint]:
    value = request.geojson
    if not isinstance(value, dict):
        raise ConstraintProcessingError("The import must contain a GeoJSON object.")
    geotype = value.get("type")
    source_crs = _source_crs(value)
    features: list[tuple[str, dict]] = []
    if geotype == "FeatureCollection":
        items = value.get("features")
        if not isinstance(items, list) or not items:
            raise ConstraintProcessingError("GeoJSON FeatureCollection contains no features.")
        for index, feature in enumerate(items, start=1):
            if not isinstance(feature, dict) or not isinstance(feature.get("geometry"), dict):
                raise ConstraintProcessingError(f"Feature {index} is missing a valid geometry.")
            properties = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
            name = properties.get("name") or f"Imported constraint {index}"
            features.append((str(name), feature["geometry"]))
    elif geotype == "Feature":
        geometry = value.get("geometry")
        if not isinstance(geometry, dict):
            raise ConstraintProcessingError("GeoJSON Feature is missing a valid geometry.")
        properties = value.get("properties") if isinstance(value.get("properties"), dict) else {}
        name = properties.get("name") or "Imported constraint"
        features.append((str(name), geometry))
    elif geotype in {"Polygon", "MultiPolygon"}:
        features.append(("Imported constraint", value))
    else:
        raise ConstraintProcessingError(
            f"Unsupported GeoJSON format '{geotype}'. Geometry must be Polygon or MultiPolygon; use Feature or FeatureCollection."
        )

    constraints = load_constraints(dem_directory)
    for name, geometry in features:
        if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ConstraintProcessingError("Imported GeoJSON geometry must be Polygon or MultiPolygon.")
        imported = _geometry_to_wgs84(geometry, source_crs)
        validate_polygon_geometry(imported)
        constraints.append(
            GeographicConstraint(
                id=uuid.uuid4().hex,
                name=name,
                constraint_type=request.constraint_type,
                enabled=request.enabled,
                penalty=request.penalty,
                kind="polygon",
                geometry=imported,
            )
        )
    _write_constraints(dem_directory, constraints)
    return constraints


def create_constraint(dem_directory: Path, request: GeographicConstraintCreate) -> GeographicConstraint:
    validate_polygon_geometry(request.geometry)
    constraint = GeographicConstraint(id=uuid.uuid4().hex, **request.model_dump())
    constraints = load_constraints(dem_directory)
    constraints.append(constraint)
    _write_constraints(dem_directory, constraints)
    return constraint


def update_constraint(
    dem_directory: Path,
    constraint_id: str,
    request: GeographicConstraintUpdate,
) -> GeographicConstraint:
    constraints = load_constraints(dem_directory)
    for index, constraint in enumerate(constraints):
        if constraint.id != constraint_id:
            continue
        values = constraint.model_dump()
        for key, value in request.model_dump(exclude_unset=True).items():
            if value is not None:
                values[key] = value
        if "geometry" in request.model_dump(exclude_unset=True):
            validate_polygon_geometry(values["geometry"])
        updated = GeographicConstraint.model_validate(values)
        constraints[index] = updated
        _write_constraints(dem_directory, constraints)
        return updated
    raise ConstraintProcessingError("Constraint not found.")


def delete_constraint(dem_directory: Path, constraint_id: str) -> None:
    constraints = load_constraints(dem_directory)
    remaining = [constraint for constraint in constraints if constraint.id != constraint_id]
    if len(remaining) == len(constraints):
        raise ConstraintProcessingError("Constraint not found.")
    _write_constraints(dem_directory, remaining)
