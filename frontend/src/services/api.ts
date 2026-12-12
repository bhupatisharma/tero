import type {
  CostMapInspection,
  CostMapPreferences,
  CostMapState,
  DemMetadata,
  GeographicConstraint,
  HealthResponse,
  GeographicCoordinates,
  RouteAlternativesResponse,
  RouteResult,
  SupportingLayerStatus,
  SupportingLayersResponse,
} from "../types/api";

const DEFAULT_API_URL = "http://127.0.0.1:8000";

function resolveApiUrl(configuredUrl: string | undefined): string {
  const value = configuredUrl?.trim() || DEFAULT_API_URL;

  try {
    const url = new URL(value);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      throw new Error("Use an http or https URL.");
    }
    return url.toString().replace(/\/$/, "");
  } catch {
    throw new Error("Backend URL is invalid. Set VITE_API_BASE_URL to an http(s) URL.");
  }
}

let apiBaseUrl = "";
let apiConfigurationError: string | null = null;
try {
  apiBaseUrl = resolveApiUrl(import.meta.env.VITE_API_BASE_URL);
} catch (error) {
  apiConfigurationError = error instanceof Error ? error.message : "Backend URL is invalid.";
}
export const API_BASE_URL = apiBaseUrl;

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== "object" || value === null) return false;
  const response = value as Record<string, unknown>;
  return (
    typeof response.status === "string" &&
    typeof response.application === "string" &&
    typeof response.api_version === "string"
  );
}

export async function fetchHealth(signal: AbortSignal): Promise<HealthResponse> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/health`, {
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new Error(`Cannot reach the backend at ${API_BASE_URL}.`);
  }

  if (!response.ok) {
    throw new Error(`Backend health check failed (HTTP ${response.status}).`);
  }

  const body: unknown = await response.json();
  if (!isHealthResponse(body) || body.status !== "ok") {
    throw new Error("Backend returned an invalid health response.");
  }
  return body;
}

function isDemMetadata(value: unknown): value is DemMetadata {
  if (typeof value !== "object" || value === null) return false;
  const metadata = value as Partial<DemMetadata>;
  return (
    typeof metadata.dem_id === "string" &&
    typeof metadata.file_name === "string" &&
    typeof metadata.width === "number" &&
    typeof metadata.height === "number" &&
    typeof metadata.elevation === "object" &&
    metadata.elevation !== null
  );
}

export function uploadDem(
  file: File,
  signal: AbortSignal,
  onProgress: (progress: number) => void,
): Promise<DemMetadata> {
  if (apiConfigurationError) return Promise.reject(new Error(apiConfigurationError));

  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const formData = new FormData();
    formData.append("file", file);
    request.open("POST", `${API_BASE_URL}/api/dem/upload`);
    request.setRequestHeader("Accept", "application/json");
    request.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    });
    request.addEventListener("load", () => {
      let body: unknown;
      try {
        body = JSON.parse(request.responseText);
      } catch {
        reject(new Error("Backend returned an invalid DEM response."));
        return;
      }
      if (request.status < 200 || request.status >= 300) {
        const detail = typeof body === "object" && body !== null && "detail" in body
          ? String((body as { detail: unknown }).detail)
          : `DEM upload failed (HTTP ${request.status}).`;
        reject(new Error(detail));
        return;
      }
      if (!isDemMetadata(body)) {
        reject(new Error("Backend returned incomplete DEM metadata."));
        return;
      }
      resolve(body);
    });
    request.addEventListener("error", () => reject(new Error("Cannot reach the backend.")));
    request.addEventListener("abort", () => reject(new DOMException("Upload cancelled.", "AbortError")));
    signal.addEventListener("abort", () => request.abort(), { once: true });
    request.send(formData);
  });
}

export async function fetchDem(demId: string): Promise<DemMetadata> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}`, {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? String((body as { detail: unknown }).detail)
      : `Could not restore saved DEM (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  const body: unknown = await response.json();
  if (!isDemMetadata(body)) throw new Error("Backend returned incomplete DEM metadata.");
  return body;
}

export async function deleteDem(demId: string): Promise<void> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}`, {
    method: "DELETE",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) throw new Error(`DEM removal failed (HTTP ${response.status}).`);
}

export function demPreviewUrl(demId: string, layer: "dem" | "hillshade"): string {
  return `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/preview?layer=${layer}`;
}

export async function fetchSupportingLayers(demId: string): Promise<SupportingLayersResponse> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/layers`);
  if (!response.ok) throw new Error(`Could not load supporting layer status (HTTP ${response.status}).`);
  return await response.json() as SupportingLayersResponse;
}

export async function refreshSupportingLayer(demId: string, layer: string): Promise<SupportingLayerStatus> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(
    `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/layers/${encodeURIComponent(layer)}/refresh`,
    { method: "POST" },
  );
  if (!response.ok) throw new Error(`Could not refresh supporting layer (HTTP ${response.status}).`);
  return await response.json() as SupportingLayerStatus;
}

export function supportingLayerFileUrl(demId: string, layer: string): string {
  return `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/layers/${encodeURIComponent(layer)}/file`;
}

export function supportingLayerPreviewUrl(demId: string, layer: "vegetation" | "landcover"): string {
  return `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/layers/${encodeURIComponent(layer)}/preview`;
}

function isCostMapState(value: unknown): value is CostMapState {
  if (typeof value !== "object" || value === null) return false;
  const state = value as Partial<CostMapState>;
  return (
    typeof state.dem_id === "string" &&
    typeof state.generated === "boolean" &&
    typeof state.factors === "object" &&
    state.factors !== null &&
    typeof state.landcover_class_costs === "object" &&
    state.landcover_class_costs !== null
  );
}

async function costMapResponse(response: Response): Promise<CostMapState> {
  if (!response.ok) {
    let detail = `Cost-map request failed (HTTP ${response.status}).`;
    try {
      const body: unknown = await response.json();
      if (typeof body === "object" && body !== null && "detail" in body) {
        const value = (body as { detail: unknown }).detail;
        if (typeof value === "string") detail = value;
        else if (Array.isArray(value)) {
          detail = value
            .map((item) => typeof item === "object" && item !== null && "msg" in item
              ? String((item as { msg: unknown }).msg)
              : String(item))
            .join("; ");
        }
      }
    } catch {
      // Keep the HTTP status message when the backend response is not JSON.
    }
    throw new Error(detail);
  }
  const body: unknown = await response.json();
  if (!isCostMapState(body)) throw new Error("Backend returned an invalid cost-map status.");
  return body;
}

export async function fetchCostMapState(demId: string): Promise<CostMapState> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/cost-map`);
  return costMapResponse(response);
}

export async function updateCostMap(
  demId: string,
  preferences: CostMapPreferences,
): Promise<CostMapState> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/cost-map`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(preferences),
  });
  return costMapResponse(response);
}

export async function fetchCostMapInspection(
  demId: string,
  longitude: number,
  latitude: number,
): Promise<CostMapInspection> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const query = new URLSearchParams({ longitude: String(longitude), latitude: String(latitude) });
  const response = await fetch(
    `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/cost-map/inspect?${query}`,
  );
  if (!response.ok) throw new Error(`Could not inspect cost-map values (HTTP ${response.status}).`);
  const body: unknown = await response.json();
  if (
    typeof body !== "object" ||
    body === null ||
    typeof (body as Partial<CostMapInspection>).inside_dem !== "boolean" ||
    typeof (body as Partial<CostMapInspection>).factors !== "object"
  ) {
    throw new Error("Backend returned invalid cost-map inspection values.");
  }
  return body as CostMapInspection;
}

export async function calculateRoute(
  demId: string,
  start: GeographicCoordinates,
  destination: GeographicCoordinates,
): Promise<RouteResult> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/route`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ start, destination }),
  });
  if (!response.ok) {
    let detail = `Route calculation failed (HTTP ${response.status}).`;
    try {
      const body: unknown = await response.json();
      if (typeof body === "object" && body !== null && "detail" in body) {
        const value = (body as { detail: unknown }).detail;
        if (typeof value === "string") detail = value;
      }
    } catch {
      // Keep the HTTP status message when the backend response is not JSON.
    }
    throw new Error(detail);
  }
  const body: unknown = await response.json();
  if (
    typeof body !== "object" ||
    body === null ||
    typeof (body as Partial<RouteResult>).distance_m !== "number" ||
    !Number.isFinite((body as Partial<RouteResult>).distance_m) ||
    (body as Partial<RouteResult>).distance_m! < 0 ||
    typeof (body as Partial<RouteResult>).accumulated_cost !== "number" ||
    !Number.isFinite((body as Partial<RouteResult>).accumulated_cost) ||
    (body as Partial<RouteResult>).accumulated_cost! < 0 ||
    (body as Partial<RouteResult>).calculation_status !== "success" ||
    typeof (body as Partial<RouteResult>).geometry !== "object" ||
    (body as RouteResult).geometry?.type !== "LineString" ||
    !Array.isArray((body as RouteResult).geometry.coordinates) ||
    (body as RouteResult).geometry.coordinates.length < 2 ||
    !(body as RouteResult).geometry.coordinates.every(
      (coordinate) =>
        Array.isArray(coordinate) &&
        coordinate.length === 2 &&
        coordinate.every((value) => typeof value === "number" && Number.isFinite(value)),
    )
  ) {
    throw new Error("Backend returned an invalid route response.");
  }
  return body as RouteResult;
}

export async function fetchConstraints(demId: string): Promise<GeographicConstraint[]> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/constraints`);
  if (!response.ok) throw new Error(`Could not load constraints (HTTP ${response.status}).`);
  return await response.json() as GeographicConstraint[];
}

export async function createConstraint(
  demId: string,
  payload: {
    name: string;
    constraint_type: "hard" | "soft";
    enabled: boolean;
    penalty: number;
    kind: "polygon" | "circle";
    geometry: GeographicConstraint["geometry"];
    center: GeographicCoordinates | null;
    radius_m: number | null;
  },
): Promise<GeographicConstraint> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/constraints`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? String((body as { detail: unknown }).detail)
      : `Could not create constraint (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  return body as GeographicConstraint;
}

export async function updateConstraint(
  demId: string,
  constraintId: string,
  payload: Partial<{
    name: string;
    constraint_type: "hard" | "soft";
    enabled: boolean;
    penalty: number;
    geometry: GeographicConstraint["geometry"];
    center: GeographicCoordinates | null;
    radius_m: number | null;
  }>,
): Promise<GeographicConstraint> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(
    `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/constraints/${encodeURIComponent(constraintId)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    },
  );
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? String((body as { detail: unknown }).detail)
      : `Could not update constraint (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  return body as GeographicConstraint;
}

export async function deleteConstraint(demId: string, constraintId: string): Promise<void> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(
    `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/constraints/${encodeURIComponent(constraintId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) throw new Error(`Could not delete constraint (HTTP ${response.status}).`);
}

export async function importConstraints(
  demId: string,
  geojson: object,
  constraintType: "hard" | "soft",
  enabled: boolean,
  penalty: number,
): Promise<GeographicConstraint[]> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(`${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/constraints/import`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ geojson, constraint_type: constraintType, enabled, penalty }),
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? String((body as { detail: unknown }).detail)
      : `Could not import GeoJSON (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  return body as GeographicConstraint[];
}

export async function calculateRouteAlternatives(
  demId: string,
  start: GeographicCoordinates,
  destination: GeographicCoordinates,
  requestedCount = 3,
): Promise<RouteAlternativesResponse> {
  if (apiConfigurationError) throw new Error(apiConfigurationError);
  const response = await fetch(
    `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/routes/alternatives`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ start, destination, requested_count: requestedCount }),
    },
  );
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? String((body as { detail: unknown }).detail)
      : `Alternative route calculation failed (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  if (
    typeof body !== "object" ||
    body === null ||
    !Array.isArray((body as Partial<RouteAlternativesResponse>).routes) ||
    typeof (body as Partial<RouteAlternativesResponse>).requested_count !== "number" ||
    typeof (body as Partial<RouteAlternativesResponse>).returned_count !== "number" ||
    (body as RouteAlternativesResponse).returned_count !== (body as RouteAlternativesResponse).routes.length ||
    !(body as RouteAlternativesResponse).routes.every((route) =>
      typeof route.route_id === "string" &&
      typeof route.name === "string" &&
      route.geometry?.type === "LineString" &&
      Array.isArray(route.geometry.coordinates) &&
      route.geometry.coordinates.length >= 2 &&
      typeof route.distance_m === "number" &&
      typeof route.accumulated_cost === "number" &&
      route.calculation_status === "success",
    )
  ) {
    throw new Error("Backend returned invalid alternative routes.");
  }
  return body as RouteAlternativesResponse;
}

export function costMapPreviewUrl(demId: string, layer: string, version?: string | null): string {
  const query = new URLSearchParams({ layer });
  if (version) query.set("v", version);
  return `${API_BASE_URL}/api/dem/${encodeURIComponent(demId)}/cost-map/preview?${query}`;
}