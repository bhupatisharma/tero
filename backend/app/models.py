from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str = "ok"
    application: str = "TERO"
    api_version: str = "1.0.0"


class ApiInfoResponse(BaseModel):
    application: str = "TERO"
    api_version: str = "1.0.0"
    docs_url: str = "/docs"


class GeographicBounds(BaseModel):
    west: float
    south: float
    east: float
    north: float


class RasterTransform(BaseModel):
    a: float
    b: float
    c: float
    d: float
    e: float
    f: float


class ElevationStatistics(BaseModel):
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    valid_pixel_count: int = 0
    units: str | None = None


class DemMetadata(BaseModel):
    dem_id: str
    file_name: str
    file_size_bytes: int
    format: str
    crs: str | None = None
    epsg: int | None = None
    original_bounds: GeographicBounds | None = None
    geographic_bounds: GeographicBounds | None = None
    footprint: list[tuple[float, float]] | None = None
    transform: RasterTransform | None = None
    pixel_resolution: tuple[float, float] | None = None
    resolution_units: str | None = None
    width: int
    height: int
    band_count: int
    data_type: str
    nodata: float | None = None
    elevation: ElevationStatistics
    geographic_coverage: str | None = None
    processing_status: str
    warning: str | None = None


class SupportingLayerStatus(BaseModel):
    name: str
    status: str
    source: str
    licence: str | None = None
    fetched_at: str | None = None
    crs: str | None = None
    bounds: list[float] | None = None
    feature_count: int | None = None
    scene_count: int | None = None
    file_name: str | None = None
    metadata: dict | None = None
    error: str | None = None


class SupportingLayersResponse(BaseModel):
    dem_id: str
    layers: dict[str, SupportingLayerStatus]


class CostFactorPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    weight: float = Field(ge=0, le=100, allow_inf_nan=False, strict=True)


class CostMapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    factors: dict[str, CostFactorPreference]
    landcover_class_costs: dict[int, float] = Field(default_factory=dict)


class CostFactorState(BaseModel):
    name: str
    available: bool
    status: str
    source: str
    reason: str | None = None
    generated: bool = False
    enabled: bool = False
    weight: float = 0


class CostMapState(BaseModel):
    dem_id: str
    generated: bool
    factors: dict[str, CostFactorState]
    landcover_class_costs: dict[int, float]
    updated_at: str | None = None


class CostMapInspection(BaseModel):
    longitude: float
    latitude: float
    inside_dem: bool
    combined_cost: float | None = None
    factors: dict[str, float | None]


class GeographicConstraint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = Field(min_length=1, max_length=120)
    constraint_type: Literal["hard", "soft"]
    enabled: bool = True
    penalty: float = Field(default=0.5, ge=0, le=10, allow_inf_nan=False)
    kind: Literal["polygon", "circle"]
    geometry: dict
    center: dict[str, float] | None = None
    radius_m: float | None = Field(default=None, ge=0, le=100000)


class GeographicConstraintCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    constraint_type: Literal["hard", "soft"]
    enabled: bool = True
    penalty: float = Field(default=0.5, ge=0, le=10, allow_inf_nan=False)
    kind: Literal["polygon", "circle"]
    geometry: dict
    center: dict[str, float] | None = None
    radius_m: float | None = Field(default=None, ge=0, le=100000)


class GeographicConstraintUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    constraint_type: Literal["hard", "soft"] | None = None
    enabled: bool | None = None
    penalty: float | None = Field(default=None, ge=0, le=10, allow_inf_nan=False)
    geometry: dict | None = None
    center: dict[str, float] | None = None
    radius_m: float | None = Field(default=None, ge=0, le=100000)


class GeographicConstraintImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    geojson: dict
    constraint_type: Literal["hard", "soft"] = "soft"
    enabled: bool = True
    penalty: float = Field(default=0.5, ge=0, le=10, allow_inf_nan=False)


class GeographicPoint(BaseModel):
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False, strict=True)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False, strict=True)


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: GeographicPoint
    destination: GeographicPoint


class RouteAlternativesRequest(RouteRequest):
    requested_count: int = Field(default=3, ge=1, le=5, strict=True)


class RouteLineGeometry(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[tuple[float, float]]


class RouteResponse(BaseModel):
    route_id: str = "route-1"
    name: str = "Route 1"
    geometry: RouteLineGeometry
    distance_m: float
    accumulated_cost: float
    average_slope_degrees: float | None = None
    maximum_slope_degrees: float | None = None
    average_elevation_m: float | None = None
    minimum_elevation_m: float | None = None
    maximum_elevation_m: float | None = None
    elevation_gain_m: float | None = None
    elevation_loss_m: float | None = None
    average_vegetation_index: float | None = None
    average_environmental_cost: float | None = None
    calculation_status: Literal["success"] = "success"


class RouteAlternativesResponse(BaseModel):
    routes: list[RouteResponse]
    requested_count: int
    returned_count: int
    message: str | None = None