import { useEffect, useRef, useState } from "react";
import MapView from "./components/Map/MapView";
import Sidebar from "./components/Sidebar/Sidebar";
import { useBackendHealth } from "./hooks/useBackendHealth";
import {
  calculateRouteAlternatives,
  createConstraint,
  deleteConstraint,
  deleteDem,
  fetchConstraints,
  fetchDem,
  fetchCostMapInspection,
  fetchCostMapState,
  fetchSupportingLayers,
  updateCostMap,
  updateConstraint,
  importConstraints,
  uploadDem,
} from "./services/api";
import type {
  CostMapInspection,
  CostMapPreferences,
  CostMapState,
  DemMetadata,
  GeographicConstraint,
  GeographicCoordinates,
  MapState,
  RouteResult,
  RouteSelectionMode,
  SupportingLayersResponse,
} from "./types/api";

function preferencesMatchCostMap(
  preferences: CostMapPreferences | null,
  state: CostMapState | null,
): boolean {
  if (!preferences || !state?.generated) return false;
  for (const [name, factor] of Object.entries(state.factors)) {
    const preference = preferences.factors[name];
    if (
      !preference ||
      preference.enabled !== factor.enabled ||
      preference.weight !== factor.weight
    ) return false;
  }
  const savedClasses = state.landcover_class_costs;
  const selectedClasses = preferences.landcover_class_costs;
  return (
    Object.keys(savedClasses).length === Object.keys(selectedClasses).length &&
    Object.entries(savedClasses).every(([classId, cost]) => selectedClasses[classId] === cost)
  );
}

const DEFAULT_MAP_STYLE = "https://tiles.openfreemap.org/styles/liberty";
const ACTIVE_DEM_STORAGE_KEY = "tero.activeDemId";

function resolveMapStyle(configuredStyle: string | undefined): { url: string | null; error: string | null } {
  const value = configuredStyle === undefined ? DEFAULT_MAP_STYLE : configuredStyle.trim();
  if (!value) return { url: null, error: "VITE_MAP_STYLE_URL is set but empty. Provide a valid style URL." };

  try {
    const url = new URL(value);
    if (url.protocol !== "http:" && url.protocol !== "https:") throw new Error("Invalid protocol");
    return { url: value, error: null };
  } catch {
    return { url: null, error: "VITE_MAP_STYLE_URL must be a valid http(s) URL." };
  }
}

const mapStyle = resolveMapStyle(import.meta.env.VITE_MAP_STYLE_URL);

function preferencesFromState(state: CostMapState): CostMapPreferences {
  return {
    factors: Object.fromEntries(
      Object.entries(state.factors).map(([name, factor]) => [
        name,
        { enabled: factor.enabled, weight: factor.weight },
      ]),
    ),
    landcover_class_costs: { ...state.landcover_class_costs },
  };
}

function circleGeoJson(center: GeographicCoordinates, radiusMeters: number): GeographicConstraint["geometry"] {
  const earthRadius = 6378137;
  const latitude = center.latitude * Math.PI / 180;
  const longitude = center.longitude * Math.PI / 180;
  const angularDistance = radiusMeters / earthRadius;
  const coordinates: number[][] = [];
  for (let index = 0; index <= 64; index += 1) {
    const bearing = 2 * Math.PI * index / 64;
    const nextLatitude = Math.asin(
      Math.sin(latitude) * Math.cos(angularDistance)
      + Math.cos(latitude) * Math.sin(angularDistance) * Math.cos(bearing),
    );
    const nextLongitude = longitude + Math.atan2(
      Math.sin(bearing) * Math.sin(angularDistance) * Math.cos(latitude),
      Math.cos(angularDistance) - Math.sin(latitude) * Math.sin(nextLatitude),
    );
    coordinates.push([
      ((nextLongitude * 180 / Math.PI + 540) % 360) - 180,
      nextLatitude * 180 / Math.PI,
    ]);
  }
  return { type: "Polygon", coordinates: [coordinates] };
}

export default function App() {
  const backend = useBackendHealth();
  const [mapState, setMapState] = useState<MapState>("loading");
  const [mapDetail, setMapDetail] = useState("");
  const [zoom, setZoom] = useState(3.5);
  const [selectedCoordinates, setSelectedCoordinates] = useState<GeographicCoordinates | null>(null);
  const [cursorCoordinates, setCursorCoordinates] = useState<GeographicCoordinates | null>(null);
  const [baseMapVisible, setBaseMapVisible] = useState(true);
  const [dem, setDem] = useState<DemMetadata | null>(null);
  const [demUploading, setDemUploading] = useState(false);
  const [demRestoring, setDemRestoring] = useState(
    () => Boolean(window.localStorage.getItem(ACTIVE_DEM_STORAGE_KEY)),
  );
  const [demProgress, setDemProgress] = useState(0);
  const [demUploadError, setDemUploadError] = useState("");
  const [demRemoveError, setDemRemoveError] = useState("");
  const [demVisible, setDemVisible] = useState(true);
  const [hillshadeVisible, setHillshadeVisible] = useState(true);
  const [hillshadeOpacity, setHillshadeOpacity] = useState(0.55);
  const [supportingLayers, setSupportingLayers] = useState<SupportingLayersResponse | null>(null);
  const [supportingVisibility, setSupportingVisibility] = useState<Record<string, boolean>>({
    vegetation: true,
    landcover: true,
    rivers: true,
    water_bodies: true,
    roads: true,
  });
  const [supportingOpacity, setSupportingOpacity] = useState<Record<string, number>>({
    vegetation: 0.75,
    landcover: 0.65,
    rivers: 0.9,
    water_bodies: 0.75,
    roads: 0.9,
  });
  const [costMap, setCostMap] = useState<CostMapState | null>(null);
  const [costPreferences, setCostPreferences] = useState<CostMapPreferences | null>(null);
  const [costVisible, setCostVisible] = useState(true);
  const [costFactorVisibility, setCostFactorVisibility] = useState<Record<string, boolean>>({});
  const [costGenerating, setCostGenerating] = useState(false);
  const [costError, setCostError] = useState("");
  const [costInspection, setCostInspection] = useState<CostMapInspection | null>(null);
  const [costInspectionError, setCostInspectionError] = useState("");
  const [routeStart, setRouteStart] = useState<GeographicCoordinates | null>(null);
  const [routeDestination, setRouteDestination] = useState<GeographicCoordinates | null>(null);
  const [routeSelectionMode, setRouteSelectionMode] = useState<RouteSelectionMode>(null);
  const [routeResult, setRouteResult] = useState<RouteResult | null>(null);
  const [routeAlternatives, setRouteAlternatives] = useState<RouteResult[]>([]);
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [requestedRouteCount, setRequestedRouteCount] = useState(3);
  const [routeCalculating, setRouteCalculating] = useState(false);
  const [routeStatus, setRouteStatus] = useState("");
  const [routeError, setRouteError] = useState("");
  const [constraints, setConstraints] = useState<GeographicConstraint[]>([]);
  const [selectedConstraintId, setSelectedConstraintId] = useState<string | null>(null);
  const [redrawConstraintId, setRedrawConstraintId] = useState<string | null>(null);
  const [constraintDrawMode, setConstraintDrawMode] = useState<"polygon" | "circle" | null>(null);
  const [draftPolygon, setDraftPolygon] = useState<GeographicCoordinates[]>([]);
  const [circleCenter, setCircleCenter] = useState<GeographicCoordinates | null>(null);
  const [circleRadius, setCircleRadius] = useState(1000);
  const [constraintStatus, setConstraintStatus] = useState("");
  const [constraintError, setConstraintError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const uploadControllerRef = useRef<AbortController | null>(null);
  const costMapRef = useRef<CostMapState | null>(null);
  const costRequestVersionRef = useRef(0);
  const routeRequestVersionRef = useRef(0);
  const invalidateRouteCalculation = () => {
    routeRequestVersionRef.current += 1;
    setRouteCalculating(false);
  };
  const clearDisplayedRoutes = () => {
    setRouteResult(null);
    setRouteAlternatives([]);
    setSelectedRouteId(null);
  };
  const costPreferencesDirty = Boolean(
    costMap?.generated && !preferencesMatchCostMap(costPreferences, costMap),
  );

  useEffect(() => {
    const savedDemId = window.localStorage.getItem(ACTIVE_DEM_STORAGE_KEY);
    if (!savedDemId) return;
    let cancelled = false;
    void fetchDem(savedDemId)
      .then((savedDem) => {
        if (cancelled) return;
        setDem(savedDem);
        setDemUploadError("");
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setDemUploadError(error instanceof Error ? error.message : "Could not restore the saved DEM.");
        }
      })
      .finally(() => {
        if (!cancelled) setDemRestoring(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!dem) {
      setConstraints([]);
      setSelectedConstraintId(null);
      setConstraintDrawMode(null);
      setDraftPolygon([]);
      setCircleCenter(null);
      return;
    }
    let cancelled = false;
    void fetchConstraints(dem.dem_id)
      .then((result) => {
        if (!cancelled) setConstraints(result);
      })
      .catch((error: unknown) => {
        if (!cancelled) setConstraintError(error instanceof Error ? error.message : "Could not load constraints.");
      });
    return () => {
      cancelled = true;
    };
  }, [dem]);

  useEffect(() => {
    costRequestVersionRef.current += 1;
    if (!dem) {
      setSupportingLayers(null);
      return;
    }
    let cancelled = false;
    const poll = async () => {
      try {
        const result = await fetchSupportingLayers(dem.dem_id);
        if (!cancelled) setSupportingLayers(result);
      } catch {
        if (!cancelled) setSupportingLayers(null);
      }
    };
    void poll();
    const interval = window.setInterval(() => {
      void poll();
    }, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [dem]);

  useEffect(() => {
    if (!dem) {
      costMapRef.current = null;
      setCostMap(null);
      setCostPreferences(null);
      setRouteStart(null);
      setRouteDestination(null);
      setRouteSelectionMode(null);
      clearDisplayedRoutes();
      setRouteStatus("");
      setRouteError("");
      setCostInspection(null);
      setCostError("");
      invalidateRouteCalculation();
      return;
    }
    let cancelled = false;
    const poll = async () => {
      const requestVersion = ++costRequestVersionRef.current;
      try {
        const result = await fetchCostMapState(dem.dem_id);
        if (cancelled || requestVersion !== costRequestVersionRef.current) return;
        const previous = costMapRef.current;
        costMapRef.current = result;
        setCostMap(result);
        setCostPreferences((current) => {
          if (!current) return preferencesFromState(result);
          const factors = { ...current.factors };
          for (const [name, factor] of Object.entries(result.factors)) {
            if (!factors[name] || (!previous?.factors[name]?.available && factor.available)) {
              factors[name] = { enabled: factor.available, weight: factor.weight };
            }
          }
          return {
            ...current,
            factors,
            landcover_class_costs: Object.keys(current.landcover_class_costs).length
              ? current.landcover_class_costs
              : { ...result.landcover_class_costs },
          };
        });
        setCostError("");
      } catch (error) {
        if (!cancelled && requestVersion === costRequestVersionRef.current) {
          setCostError(error instanceof Error ? error.message : "Could not load cost-factor availability.");
        }
      }
    };
    void poll();
    const interval = window.setInterval(() => void poll(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [dem, supportingLayers]);

  useEffect(() => {
    if (!dem || !costMap?.generated || !selectedCoordinates) {
      setCostInspection(null);
      setCostInspectionError("");
      return;
    }
    let cancelled = false;
    setCostInspection(null);
    setCostInspectionError("");
    void fetchCostMapInspection(
      dem.dem_id,
      selectedCoordinates.longitude,
      selectedCoordinates.latitude,
    )
      .then((result) => {
        if (!cancelled) setCostInspection(result);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setCostInspectionError(
            error instanceof Error ? error.message : "Could not inspect cost-map values.",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [dem, costMap?.generated, costMap?.updated_at, selectedCoordinates]);

  const handleDemUpload = async (file: File) => {
    uploadControllerRef.current?.abort();
    const controller = new AbortController();
    uploadControllerRef.current = controller;
    setDemUploadError("");
    setDemUploading(true);
    setDemProgress(0);
    try {
      const uploadedDem = await uploadDem(file, controller.signal, setDemProgress);
      const previousDem = dem;
      costMapRef.current = null;
      setCostMap(null);
      setCostPreferences(null);
      setCostInspection(null);
      setCostError("");
      invalidateRouteCalculation();
      setDem(uploadedDem);
      window.localStorage.setItem(ACTIVE_DEM_STORAGE_KEY, uploadedDem.dem_id);
      setRouteStart(null);
      setRouteDestination(null);
      setRouteSelectionMode(null);
      clearDisplayedRoutes();
      setRouteStatus("");
      setRouteError("");
      if (previousDem) void deleteDem(previousDem.dem_id).catch(() => undefined);
      setDemVisible(true);
      setHillshadeVisible(true);
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) {
        setDemUploadError(error instanceof Error ? error.message : "DEM upload failed.");
      }
    } finally {
      if (uploadControllerRef.current === controller) {
        uploadControllerRef.current = null;
        setDemUploading(false);
      }
    }
  };

  const handleDemRemove = async () => {
    if (!dem) return;
    setDemRemoveError("");
    try {
      await deleteDem(dem.dem_id);
      window.localStorage.removeItem(ACTIVE_DEM_STORAGE_KEY);
      invalidateRouteCalculation();
      setDem(null);
      costMapRef.current = null;
      setCostMap(null);
      setCostPreferences(null);
    } catch (error) {
      setDemRemoveError(error instanceof Error ? error.message : "DEM removal failed.");
    }
  };

  const updateMapState = (state: MapState, detail = "") => {
    setMapState(state);
    setMapDetail(detail);
  };

  const markConstraintsChanged = () => {
    invalidateRouteCalculation();
    clearDisplayedRoutes();
    setRouteStatus("Constraints changed. Recalculate the route to apply the updated areas.");
  };

  const handleConstraintMapSelect = (coordinates: GeographicCoordinates) => {
    if (constraintDrawMode === "polygon") {
      setDraftPolygon((current) => [...current, coordinates]);
    } else if (constraintDrawMode === "circle") {
      setCircleCenter(coordinates);
    }
  };

  const handleConstraintDrawModeChange = (mode: "polygon" | "circle" | null) => {
    setConstraintDrawMode(mode);
    if (mode === "polygon") setDraftPolygon([]);
    if (mode === "circle") setCircleCenter(null);
  };

  const handleCreatePolygonConstraint = async (
    name: string,
    type: "hard" | "soft",
    penalty: number,
  ) => {
    if (!dem || draftPolygon.length < 3) return;
    const ring = [...draftPolygon.map((point) => [point.longitude, point.latitude]), [
      draftPolygon[0].longitude,
      draftPolygon[0].latitude,
    ]];
    const geometry: GeographicConstraint["geometry"] = { type: "Polygon", coordinates: [ring] };
    setConstraintError("");
    try {
      if (redrawConstraintId) {
        const updated = await updateConstraint(dem.dem_id, redrawConstraintId, { geometry });
        setConstraints((current) => current.map((item) => item.id === updated.id ? updated : item));
      } else {
        const created = await createConstraint(dem.dem_id, {
          name: name || "Unnamed constraint",
          constraint_type: type,
          enabled: true,
          penalty,
          kind: "polygon",
          geometry,
          center: null,
          radius_m: null,
        });
        setConstraints((current) => [...current, created]);
      }
      setDraftPolygon([]);
      setConstraintDrawMode(null);
      setRedrawConstraintId(null);
      markConstraintsChanged();
      setConstraintStatus(redrawConstraintId ? "Polygon constraint updated." : "Polygon constraint created.");
    } catch (error) {
      setConstraintError(error instanceof Error ? error.message : "Could not save polygon constraint.");
    }
  };

  const handleCreateCircleConstraint = async (
    name: string,
    type: "hard" | "soft",
    penalty: number,
  ) => {
    if (!dem || !circleCenter || circleRadius <= 0) return;
    setConstraintError("");
    try {
      const created = await createConstraint(dem.dem_id, {
        name: name || "Unnamed constraint",
        constraint_type: type,
        enabled: true,
        penalty,
        kind: "circle",
        geometry: circleGeoJson(circleCenter, circleRadius),
        center: circleCenter,
        radius_m: circleRadius,
      });
      setConstraints((current) => [...current, created]);
      setCircleCenter(null);
      setConstraintDrawMode(null);
      markConstraintsChanged();
      setConstraintStatus("Circular constraint created.");
    } catch (error) {
      setConstraintError(error instanceof Error ? error.message : "Could not save circular constraint.");
    }
  };

  const handleUpdateConstraint = async (
    id: string,
    payload: {
      name?: string;
      constraint_type?: "hard" | "soft";
      enabled?: boolean;
      penalty?: number;
      radius_m?: number;
      geometry?: GeographicConstraint["geometry"];
      center?: GeographicCoordinates | null;
    },
  ) => {
    if (!dem) return;
    const existing = constraints.find((constraint) => constraint.id === id);
    if (existing?.kind === "circle" && existing.center) {
      const center = payload.center ?? existing.center;
      const radius = payload.radius_m ?? existing.radius_m ?? 1000;
      if (payload.center !== undefined || payload.radius_m !== undefined) {
        payload = {
          ...payload,
          center,
          radius_m: radius,
          geometry: circleGeoJson(center, radius),
        };
      }
    }
    setConstraintError("");
    try {
      const updated = await updateConstraint(dem.dem_id, id, payload);
      setConstraints((current) => current.map((item) => item.id === id ? updated : item));
      markConstraintsChanged();
      setConstraintStatus("Constraint updated.");
    } catch (error) {
      setConstraintError(error instanceof Error ? error.message : "Could not update constraint.");
    }
  };

  const handleDeleteConstraint = async (id: string) => {
    if (!dem) return;
    setConstraintError("");
    try {
      await deleteConstraint(dem.dem_id, id);
      setConstraints((current) => current.filter((item) => item.id !== id));
      if (selectedConstraintId === id) setSelectedConstraintId(null);
      markConstraintsChanged();
      setConstraintStatus("Constraint deleted.");
    } catch (error) {
      setConstraintError(error instanceof Error ? error.message : "Could not delete constraint.");
    }
  };

  const handleImportConstraints = async (
    file: File,
    type: "hard" | "soft",
    penalty: number,
  ) => {
    if (!dem) return;
    setConstraintError("");
    try {
      const text = await file.text();
      let geojson: object;
      try {
        geojson = JSON.parse(text) as object;
      } catch {
        throw new Error("The selected file is not valid JSON.");
      }
      const imported = await importConstraints(dem.dem_id, geojson, type, true, penalty);
      setConstraints(imported);
      markConstraintsChanged();
      setConstraintStatus(`Imported ${imported.length} constraint${imported.length === 1 ? "" : "s"}.`);
    } catch (error) {
      setConstraintError(error instanceof Error ? error.message : "Could not import GeoJSON.");
    }
  };

  const handleRedrawPolygon = (id: string) => {
    setSelectedConstraintId(id);
    setRedrawConstraintId(id);
    setDraftPolygon([]);
    setConstraintDrawMode("polygon");
  };

  const handleGenerateCostMap = async () => {
    if (!dem || !costPreferences) return;
    costRequestVersionRef.current += 1;
    invalidateRouteCalculation();
    setCostError("");
    setCostGenerating(true);
    clearDisplayedRoutes();
    setRouteError("");
    setRouteStatus("Updating the combined cost map; calculate a new route when it is ready.");
    try {
      const result = await updateCostMap(dem.dem_id, costPreferences);
      costMapRef.current = result;
      setCostMap(result);
      setCostPreferences(preferencesFromState(result));
      setCostVisible(true);
      setCostFactorVisibility({});
      setRouteStatus("Cost map updated; new routes will use the latest combined raster.");
    } catch (error) {
      setCostError(error instanceof Error ? error.message : "Cost-map generation failed.");
      setRouteStatus("Cost-map update failed. The selected preferences have not been applied.");
    } finally {
      setCostGenerating(false);
    }
  };

  const handleCostPreferencesChange = (preferences: CostMapPreferences) => {
    setCostPreferences(preferences);
    invalidateRouteCalculation();
    if (routeResult || routeCalculating) {
      clearDisplayedRoutes();
      setRouteStatus("Cost preferences changed; the previous route was cleared. Update the cost map before routing.");
    }
  };

  const handleRouteStartSelect = (coordinates: GeographicCoordinates) => {
    invalidateRouteCalculation();
    setRouteStart(coordinates);
    clearDisplayedRoutes();
    setRouteError("");
    setRouteStatus("Start point selected. Calculate a route when both points are valid.");
  };

  const handleRouteSelectionModeChange = (mode: RouteSelectionMode) => {
    setRouteSelectionMode(mode);
    if (mode) {
      setConstraintDrawMode(null);
      setDraftPolygon([]);
      setCircleCenter(null);
      setRedrawConstraintId(null);
    }
  };

  const handleRouteDestinationSelect = (coordinates: GeographicCoordinates) => {
    invalidateRouteCalculation();
    setRouteDestination(coordinates);
    clearDisplayedRoutes();
    setRouteError("");
    setRouteStatus("Destination selected. Calculate a route when both points are valid.");
  };

  const handleRouteStartClear = () => {
    invalidateRouteCalculation();
    setRouteStart(null);
    clearDisplayedRoutes();
    setRouteError("");
    setRouteStatus("Start point cleared. Select a new location on the map.");
  };

  const handleRouteDestinationClear = () => {
    invalidateRouteCalculation();
    setRouteDestination(null);
    clearDisplayedRoutes();
    setRouteError("");
    setRouteStatus("Destination cleared. Select a new location on the map.");
  };

  const handleCalculateRoute = async (requestedCount: number) => {
    if (!dem || !routeStart || !routeDestination) return;
    if (costGenerating || costPreferencesDirty || !costMap?.generated) {
      setRouteError("Generate the current cost-map preferences before calculating a route.");
      return;
    }
    setRouteCalculating(true);
    setRouteError("");
    clearDisplayedRoutes();
    setRouteStatus(`Generating up to ${requestedCount} route alternatives…`);
    const requestVersion = ++routeRequestVersionRef.current;
    try {
      const result = await calculateRouteAlternatives(
        dem.dem_id,
        routeStart,
        routeDestination,
        requestedCount,
      );
      if (requestVersion !== routeRequestVersionRef.current) return;
      setRouteAlternatives(result.routes);
      setSelectedRouteId(result.routes[0]?.route_id ?? null);
      setRouteResult(result.routes[0] ?? null);
      setRouteStatus(
        result.message ?? `Generated ${result.returned_count} meaningfully different routes.`,
      );
    } catch (error) {
      if (requestVersion !== routeRequestVersionRef.current) return;
      setRouteError(error instanceof Error ? error.message : "Route calculation failed.");
      setRouteStatus("Route calculation failed.");
    } finally {
      if (requestVersion === routeRequestVersionRef.current) setRouteCalculating(false);
    }
  };

  const handleClearRoute = () => {
    invalidateRouteCalculation();
    clearDisplayedRoutes();
    setRouteError("");
    setRouteStatus("Route cleared. The selected points are ready for another calculation.");
  };

  const handleRouteSelect = (route: RouteResult) => {
    setSelectedRouteId(route.route_id);
    setRouteResult(route);
  };

  return (
    <main className="application-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <button
            className="mobile-menu-button"
            type="button"
            aria-label={sidebarOpen ? "Close workspace controls" : "Open workspace controls"}
            aria-expanded={sidebarOpen}
            onClick={() => setSidebarOpen((open) => !open)}
          >
            <span /><span /><span />
          </button>
          <span className="brand-mark" aria-hidden="true"><span /></span>
          <div className="brand-text">
            <strong>TERO</strong>
            <span>GIS ANALYSIS WORKSPACE</span>
          </div>
        </div>
        <div className="topbar-meta">
          <span className="project-label">UNTITLED PROJECT</span>
          <span className={`connection-badge connection-badge--${backend.state}`}>
            <span className="status-dot" />
            {backend.state === "connected" ? "API CONNECTED" : backend.state === "offline" ? "API OFFLINE" : "CONNECTING"}
          </span>
        </div>
      </header>
      <div className="workspace">
        <Sidebar
          backend={backend}
          mapState={mapState}
          mapDetail={mapDetail}
          zoom={zoom}
          selectedCoordinates={selectedCoordinates}
          cursorCoordinates={cursorCoordinates}
          baseMapVisible={baseMapVisible}
          onBaseMapVisibleChange={setBaseMapVisible}
          dem={dem}
          demUploading={demUploading}
          demRestoring={demRestoring}
          demProgress={demProgress}
          demUploadError={demUploadError}
          demRemoveError={demRemoveError}
          onDemUpload={(file) => void handleDemUpload(file)}
          onDemUploadCancel={() => uploadControllerRef.current?.abort()}
          onDemRemove={() => void handleDemRemove()}
          demVisible={demVisible}
          onDemVisibleChange={setDemVisible}
          hillshadeVisible={hillshadeVisible}
          onHillshadeVisibleChange={setHillshadeVisible}
          hillshadeOpacity={hillshadeOpacity}
          onHillshadeOpacityChange={setHillshadeOpacity}
          supportingLayers={supportingLayers}
          supportingVisibility={supportingVisibility}
          onSupportingVisibilityChange={(name, visible) =>
            setSupportingVisibility((current) => ({ ...current, [name]: visible }))
          }
          supportingOpacity={supportingOpacity}
          onSupportingOpacityChange={(name, opacity) =>
            setSupportingOpacity((current) => ({ ...current, [name]: opacity }))
          }
          costMap={costMap}
          costVisible={costVisible}
          onCostVisibleChange={setCostVisible}
          costFactorVisibility={costFactorVisibility}
          onCostFactorVisibilityChange={(name, visible) =>
            setCostFactorVisibility((current) => ({ ...current, [name]: visible }))
          }
          costPreferences={costPreferences}
          costInspection={costInspection}
          costError={costError}
          costInspectionError={costInspectionError}
          costGenerating={costGenerating}
          onCostPreferencesChange={handleCostPreferencesChange}
          onGenerateCostMap={() => void handleGenerateCostMap()}
          routeStart={routeStart}
          routeDestination={routeDestination}
          routeSelectionMode={routeSelectionMode}
          routeResult={routeResult}
          routeAlternatives={routeAlternatives}
          selectedRouteId={selectedRouteId}
          requestedRouteCount={requestedRouteCount}
          costMapDirty={costPreferencesDirty}
          routeCalculating={routeCalculating}
          routeStatus={routeStatus}
          routeError={routeError}
          onRouteSelectionModeChange={handleRouteSelectionModeChange}
          onRouteStartClear={handleRouteStartClear}
          onRouteDestinationClear={handleRouteDestinationClear}
          onCalculateRoute={(count) => void handleCalculateRoute(count)}
          onRequestedRouteCountChange={setRequestedRouteCount}
          onRouteSelect={handleRouteSelect}
          onClearRoute={handleClearRoute}
          constraints={constraints}
          selectedConstraintId={selectedConstraintId}
          constraintDrawMode={constraintDrawMode}
          draftPolygon={draftPolygon}
          circleCenter={circleCenter}
          circleRadius={circleRadius}
          constraintStatus={constraintStatus}
          constraintError={constraintError}
          onConstraintSelect={setSelectedConstraintId}
          onConstraintDrawModeChange={handleConstraintDrawModeChange}
          onCircleCenterChange={setCircleCenter}
          onCircleRadiusChange={setCircleRadius}
          onCreatePolygonConstraint={handleCreatePolygonConstraint}
          onCreateCircleConstraint={handleCreateCircleConstraint}
          onUpdateConstraint={handleUpdateConstraint}
          onDeleteConstraint={handleDeleteConstraint}
          onImportConstraints={handleImportConstraints}
          onRedrawPolygon={handleRedrawPolygon}
          isOpen={sidebarOpen}
        />
        <section className="map-workspace" aria-label="Map view">
          <MapView
            styleUrl={mapStyle.url}
            configurationError={mapStyle.error}
            baseMapVisible={baseMapVisible}
            dem={dem}
            demVisible={demVisible}
            hillshadeVisible={hillshadeVisible}
            hillshadeOpacity={hillshadeOpacity}
            supportingLayers={supportingLayers}
            supportingVisibility={supportingVisibility}
            supportingOpacity={supportingOpacity}
            costMap={costMap}
            costVisible={costVisible}
            costFactorVisibility={costFactorVisibility}
            routeStart={routeStart}
            routeDestination={routeDestination}
            routeSelectionMode={routeSelectionMode}
            routeAlternatives={routeAlternatives}
            selectedRouteId={selectedRouteId}
            constraints={constraints}
            selectedConstraintId={selectedConstraintId}
            constraintDrawMode={constraintDrawMode}
            draftPolygon={draftPolygon}
            circleCenter={circleCenter}
            circleRadius={circleRadius}
            onMapStateChange={updateMapState}
            onZoomChange={setZoom}
            onCursorChange={setCursorCoordinates}
            onLocationSelect={setSelectedCoordinates}
            onRouteStartSelect={handleRouteStartSelect}
            onRouteDestinationSelect={handleRouteDestinationSelect}
            onConstraintMapSelect={handleConstraintMapSelect}
            onRouteSelect={(routeId) => {
              const route = routeAlternatives.find((item) => item.route_id === routeId);
              if (route) handleRouteSelect(route);
            }}
          />
          <div className="map-readout" aria-live="polite">
            <span className="readout-icon" aria-hidden="true">+</span>
            {selectedCoordinates ? (
              <span>PIN <strong>{selectedCoordinates.latitude.toFixed(4)}, {selectedCoordinates.longitude.toFixed(4)}</strong></span>
            ) : (
              <span>CLICK MAP TO INSPECT COORDINATES</span>
            )}
          </div>
          <span className="map-corner-note">BASE LAYER / {baseMapVisible ? "ON" : "OFF"}</span>
        </section>
      </div>
    </main>
  );
}