export interface HealthResponse {
  status: string;
  application: string;
  api_version: string;
}

export type ConnectionState = "checking" | "connected" | "offline";

export interface BackendHealth {
  state: ConnectionState;
  detail: string;
  application?: string;
  apiVersion?: string;
}

export interface GeographicCoordinates {
  longitude: number;
  latitude: number;
}

export type MapState = "loading" | "ready" | "error";

export interface DemBounds {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface DemMetadata {
  dem_id: string;
  file_name: string;
  file_size_bytes: number;
  format: string;
  crs: string | null;
  epsg: number | null;
  original_bounds: DemBounds | null;
  geographic_bounds: DemBounds | null;
  footprint: [number, number][] | null;
  transform: { a: number; b: number; c: number; d: number; e: number; f: number } | null;
  pixel_resolution: [number, number] | null;
  resolution_units: string | null;
  width: number;
  height: number;
  band_count: number;
  data_type: string;
  nodata: number | null;
  elevation: {
    minimum: number | null;
    maximum: number | null;
    mean: number | null;
    valid_pixel_count: number;
    units: string | null;
  };
  geographic_coverage: string | null;
  processing_status: "ready" | "warning";
  warning: string | null;
}

export type SupportingLayerStatusName =
  | "pending" | "fetching" | "processing" | "available" | "partial" | "unavailable" | "failed";

export interface SupportingLayerStatus {
  name: string;
  status: SupportingLayerStatusName;
  source: string;
  licence?: string | null;
  fetched_at?: string | null;
  crs?: string | null;
  bounds?: number[] | null;
  feature_count?: number | null;
  scene_count?: number | null;
  file_name?: string | null;
  metadata?: Record<string, unknown> | null;
  error?: string | null;
}

export interface SupportingLayersResponse {
  dem_id: string;
  layers: Record<string, SupportingLayerStatus>;
}

export interface CostFactorState {
  name: string;
  available: boolean;
  status: "available" | "unavailable";
  source: string;
  reason: string | null;
  generated: boolean;
  enabled: boolean;
  weight: number;
}

export interface CostMapState {
  dem_id: string;
  generated: boolean;
  factors: Record<string, CostFactorState>;
  landcover_class_costs: Record<string, number>;
  updated_at: string | null;
}

export interface CostMapPreferences {
  factors: Record<string, { enabled: boolean; weight: number }>;
  landcover_class_costs: Record<string, number>;
}

export type RouteSelectionMode = "start" | "destination" | null;

export interface RouteResult {
  route_id: string;
  name: string;
  geometry: {
    type: "LineString";
    coordinates: [number, number][];
  };
  distance_m: number;
  accumulated_cost: number;
  average_slope_degrees: number | null;
  maximum_slope_degrees: number | null;
  average_elevation_m: number | null;
  minimum_elevation_m: number | null;
  maximum_elevation_m: number | null;
  elevation_gain_m: number | null;
  elevation_loss_m: number | null;
  average_vegetation_index: number | null;
  average_environmental_cost: number | null;
  calculation_status: "success";
}

export interface RouteAlternativesResponse {
  routes: RouteResult[];
  requested_count: number;
  returned_count: number;
  message: string | null;
}

export interface CostMapInspection {
  longitude: number;
  latitude: number;
  inside_dem: boolean;
  combined_cost: number | null;
  factors: Record<string, number | null>;
}

export type ConstraintType = "hard" | "soft";
export type ConstraintKind = "polygon" | "circle";

export interface GeographicConstraint {
  id: string;
  name: string;
  constraint_type: ConstraintType;
  enabled: boolean;
  penalty: number;
  kind: ConstraintKind;
  geometry: {
    type: "Polygon" | "MultiPolygon";
    coordinates: number[][][] | number[][][][];
  };
  center: GeographicCoordinates | null;
  radius_m: number | null;
}