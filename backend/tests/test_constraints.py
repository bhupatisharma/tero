from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models import GeographicConstraintCreate, GeographicConstraintImport
from app.services.constraints import (
    ConstraintProcessingError,
    create_constraint,
    import_geojson,
    load_constraints,
)


def _polygon() -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]],
    }


def test_create_and_load_constraint(tmp_path: Path) -> None:
    constraint = create_constraint(
        tmp_path,
        GeographicConstraintCreate(
            name="Central zone",
            constraint_type="hard",
            enabled=True,
            penalty=0,
            kind="polygon",
            geometry=_polygon(),
        ),
    )

    loaded = load_constraints(tmp_path)
    assert len(loaded) == 1
    assert loaded[0].id == constraint.id
    assert loaded[0].constraint_type == "hard"


def test_import_valid_feature_collection(tmp_path: Path) -> None:
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Imported soft area"},
                "geometry": _polygon(),
            }
        ],
    }
    imported = import_geojson(
        tmp_path,
        GeographicConstraintImport(
            geojson=geojson,
            constraint_type="soft",
            enabled=True,
            penalty=1.5,
        ),
    )

    assert len(imported) == 1
    assert imported[0].name == "Imported soft area"
    assert imported[0].constraint_type == "soft"


def test_invalid_geojson_geometry_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConstraintProcessingError, match="Polygon or MultiPolygon"):
        import_geojson(
            tmp_path,
            GeographicConstraintImport(
                geojson={"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
            ),
        )
