import { useEffect, useRef } from "react";
import {
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  setWorkerUrl,
} from "maplibre-gl";
import type { FeatureCollection, LineString } from "geojson";
import type { GeoJSONSource } from "maplibre-gl";
import type { MutableRefObject } from "react";
import mapWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import {
  costMapPreviewUrl,
  demPreviewUrl,
  supportingLayerFileUrl,
  supportingLayerPreviewUrl,
} from "../../services/api";
import type {
  CostMapState,
  DemMetadata,
  GeographicCoordinates,
  MapState,
  RouteResult,
  RouteSelectionMode,
  SupportingLayersResponse,
} from "../../types/api";

setWorkerUrl(mapWorkerUrl);

interface MapViewProps {
  styleUrl: string | null;
  configurationError: string | null;
  baseMapVisible: boolean;
  dem: DemMetadata | null;
  demVisible: boolean;
  hillshadeVisible: boolean;
  hillshadeOpacity: number;
  supportingLayers: SupportingLayersResponse | null;
  supportingVisibility: Record<string, boolean>;
  supportingOpacity: Record<string, number>;
  costMap: CostMapState | null;
  costVisible: boolean;
  costFactorVisibility: Record<string, boolean>;
  routeStart: GeographicCoordinates | null;
  routeDestination: GeographicCoordinates | null;
  routeSelectionMode: RouteSelectionMode;
  routeResult: RouteResult | null;
  onMapStateChange: (state: MapState, detail?: string) => void;
  onZoomChange: (zoom: number) => void;
  onCursorChange: (coordinates: GeographicCoordinates | null) => void;
  onLocationSelect: (coordinates: GeographicCoordinates) => void;
  onRouteStartSelect: (coordinates: GeographicCoordinates) => void;
  onRouteDestinationSelect: (coordinates: GeographicCoordinates) => void;
}

function setBaseMapVisibility(map: MapLibreMap, visible: boolean) {
  const managedLayers = new Set([
    "dem-raster",
    "hillshade-raster",
    "dem-footprint",
    "route-line-casing",
    "route-line",
  ]);
  for (const layer of map.getStyle()?.layers ?? []) {
    if (!managedLayers.has(layer.id) && !layer.id.startsWith("cost-")) {
      map.setLayoutProperty(layer.id, "visibility", visible ? "visible" : "none");
    }
  }
}

function removeDemLayers(map: MapLibreMap) {
  for (const layerId of ["dem-footprint", "hillshade-raster", "dem-raster"]) {
    if (map.getLayer(layerId)) map.removeLayer(layerId);
  }
  for (const sourceId of ["hillshade-image", "dem-image", "dem-footprint-data"]) {
    if (map.getSource(sourceId)) map.removeSource(sourceId);
  }
}

function removeSupportingLayers(map: MapLibreMap) {
  const layerIds = ["vegetation-raster", "landcover-raster", "rivers-line", "water-bodies-fill", "roads-line"];
  const sourceIds = ["vegetation-image", "landcover-image", "rivers-data", "water-bodies-data", "roads-data"];
  for (const layerId of layerIds) if (map.getLayer(layerId)) map.removeLayer(layerId);
  for (const sourceId of sourceIds) if (map.getSource(sourceId)) map.removeSource(sourceId);
}

function removeCostLayers(map: MapLibreMap) {
  const layerIds = [
    "cost-combined-raster",
    "cost-slope-raster",
    "cost-landcover-raster",
    "cost-roads-raster",
    "cost-water_bodies-raster",
    "cost-rivers-raster",
    "cost-vegetation-raster",
  ];
  for (const layerId of layerIds) if (map.getLayer(layerId)) map.removeLayer(layerId);
  for (const sourceId of layerIds.map((id) => id.replace("-raster", "-image"))) {
    if (map.getSource(sourceId)) map.removeSource(sourceId);
  }
}

function routeGeoJson(route: RouteResult | null): FeatureCollection<LineString> {
  return {
    type: "FeatureCollection",
    features: route
      ? [{
        type: "Feature",
        properties: {},
        geometry: route.geometry,
      }]
      : [],
  };
}

function ensureRouteLayers(map: MapLibreMap, route: RouteResult | null) {
  const source = map.getSource("route-source") as GeoJSONSource | undefined;
  if (source) {
    source.setData(routeGeoJson(route));
  } else {
    map.addSource("route-source", { type: "geojson", data: routeGeoJson(route) });
  }
  if (!map.getLayer("route-line-casing")) {
    map.addLayer({
      id: "route-line-casing",
      type: "line",
      source: "route-source",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#fffdf6", "line-width": 9, "line-opacity": 0.95 },
    });
  }
  if (!map.getLayer("route-line")) {
    map.addLayer({
      id: "route-line",
      type: "line",
      source: "route-source",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#1769aa", "line-width": 5 },
    });
  }
  map.moveLayer("route-line-casing");
  map.moveLayer("route-line");
}

function syncRouteMarker(
  map: MapLibreMap,
  markerRef: MutableRefObject<Marker | null>,
  coordinates: GeographicCoordinates | null,
  color: string,
) {
  if (!coordinates) {
    markerRef.current?.remove();
    markerRef.current = null;
    return;
  }
  const position: [number, number] = [coordinates.longitude, coordinates.latitude];
  if (!markerRef.current) {
    markerRef.current = new Marker({ color }).setLngLat(position).addTo(map);
  } else {
    markerRef.current.setLngLat(position);
  }
}

function addCostLayers(
  map: MapLibreMap,
  dem: DemMetadata | null,
  costMap: CostMapState | null,
  costVisible: boolean,
  factorVisibility: Record<string, boolean>,
) {
  removeCostLayers(map);
  if (!dem?.geographic_bounds || !costMap?.generated) return;
  const bounds = dem.geographic_bounds;
  const coordinates: [[number, number], [number, number], [number, number], [number, number]] = [
    [bounds.west, bounds.north],
    [bounds.east, bounds.north],
    [bounds.east, bounds.south],
    [bounds.west, bounds.south],
  ];
  const addRaster = (name: string) => {
    const sourceId = `cost-${name}-image`;
    map.addSource(sourceId, {
      type: "image",
      url: costMapPreviewUrl(costMap.dem_id, name, costMap.updated_at),
      coordinates,
    });
    map.addLayer({
      id: `cost-${name}-raster`,
      type: "raster",
      source: sourceId,
      paint: {
        "raster-opacity": name === "combined" ? 0.82 : 0.68,
        "raster-resampling": "linear",
      },
    });
  };
  if (costVisible) addRaster("combined");
  for (const name of ["slope", "landcover", "roads", "water_bodies", "rivers", "vegetation"]) {
    if (factorVisibility[name] && costMap.factors[name]?.generated) addRaster(name);
  }
}

function addSupportingLayers(
  map: MapLibreMap,
  dem: DemMetadata | null,
  response: SupportingLayersResponse | null,
  visibility: Record<string, boolean>,
  opacity: Record<string, number>,
) {
  removeSupportingLayers(map);
  if (!dem?.geographic_bounds || !response) return;
  const bounds = dem.geographic_bounds;
  const coordinates: [[number, number], [number, number], [number, number], [number, number]] = [
    [bounds.west, bounds.north],
    [bounds.east, bounds.north],
    [bounds.east, bounds.south],
    [bounds.west, bounds.south],
  ];
  for (const name of ["vegetation", "landcover"] as const) {
    const layer = response.layers[name];
    if (layer?.status !== "available") continue;
    map.addSource(`${name}-image`, {
      type: "image",
      url: supportingLayerPreviewUrl(dem.dem_id, name),
      coordinates,
    });
    map.addLayer({
      id: `${name}-raster`,
      type: "raster",
      source: `${name}-image`,
      layout: { visibility: visibility[name] ? "visible" : "none" },
      paint: { "raster-opacity": opacity[name] ?? 0.7, "raster-resampling": "nearest" },
    });
  }
  for (const [name, type] of [
    ["rivers", "line"],
    ["water_bodies", "fill"],
    ["roads", "line"],
  ] as const) {
    const layer = response.layers[name];
    if (layer?.status !== "available") continue;
    const sourceId = name === "water_bodies" ? "water-bodies-data" : `${name}-data`;
    const layerId = name === "water_bodies" ? "water-bodies-fill" : name === "roads" ? "roads-line" : "rivers-line";
    map.addSource(sourceId, { type: "geojson", data: supportingLayerFileUrl(dem.dem_id, name) });
    if (type === "fill") {
      map.addLayer({
        id: layerId,
        type: "fill",
        source: sourceId,
        layout: { visibility: visibility[name] ? "visible" : "none" },
        paint: { "fill-color": "#4ea3db", "fill-opacity": opacity[name] ?? 0.75, "fill-outline-color": "#1f78b4" },
      });
    } else {
      map.addLayer({
        id: layerId,
        type: "line",
        source: sourceId,
        layout: { visibility: visibility[name] ? "visible" : "none" },
        paint: { "line-color": name === "roads" ? "#e0a23a" : "#2b79c9", "line-width": name === "roads" ? 2.5 : 2, "line-opacity": opacity[name] ?? 0.9 },
      });
    }
  }
}

function addDemLayers(map: MapLibreMap, dem: DemMetadata | null) {
  removeDemLayers(map);
  if (
    !dem?.geographic_bounds ||
    !dem.footprint ||
    dem.footprint.length < 4 ||
    dem.elevation.valid_pixel_count === 0
  ) return false;

  const bounds = dem.geographic_bounds;
  const coordinates: [[number, number], [number, number], [number, number], [number, number]] = [
    [bounds.west, bounds.north],
    [bounds.east, bounds.north],
    [bounds.east, bounds.south],
    [bounds.west, bounds.south],
  ];
  map.addSource("dem-image", {
    type: "image",
    url: demPreviewUrl(dem.dem_id, "dem"),
    coordinates,
  });
  map.addLayer({
    id: "dem-raster",
    type: "raster",
    source: "dem-image",
    paint: { "raster-opacity": 0.48, "raster-resampling": "linear" },
  });
  map.addSource("hillshade-image", {
    type: "image",
    url: demPreviewUrl(dem.dem_id, "hillshade"),
    coordinates,
  });
  map.addLayer({
    id: "hillshade-raster",
    type: "raster",
    source: "hillshade-image",
    paint: { "raster-opacity": 0.55, "raster-resampling": "linear" },
  });
  map.addSource("dem-footprint-data", {
    type: "geojson",
    data: {
      type: "Feature",
      properties: {},
      geometry: { type: "Polygon", coordinates: [dem.footprint] },
    },
  });
  map.addLayer({
    id: "dem-footprint",
    type: "line",
    source: "dem-footprint-data",
    paint: { "line-color": "#d85d3e", "line-width": 2 },
  });
  map.fitBounds(
    [[bounds.west, bounds.south], [bounds.east, bounds.north]],
    { padding: 48, maxZoom: 12, duration: 700 },
  );
  return true;
}

function applyDemVisibility(
  map: MapLibreMap,
  demVisible: boolean,
  hillshadeVisible: boolean,
  hillshadeOpacity: number,
) {
  if (map.getLayer("dem-raster")) {
    map.setLayoutProperty("dem-raster", "visibility", demVisible ? "visible" : "none");
  }
  if (map.getLayer("hillshade-raster")) {
    map.setLayoutProperty("hillshade-raster", "visibility", hillshadeVisible ? "visible" : "none");
    map.setPaintProperty("hillshade-raster", "raster-opacity", hillshadeOpacity);
  }
  if (map.getLayer("dem-footprint")) {
    map.setLayoutProperty("dem-footprint", "visibility", demVisible ? "visible" : "none");
  }
}

export default function MapView({
  styleUrl,
  configurationError,
  baseMapVisible,
  dem,
  demVisible,
  hillshadeVisible,
  hillshadeOpacity,
  supportingLayers,
  supportingVisibility,
  supportingOpacity,
  costMap,
  costVisible,
  costFactorVisibility,
  routeStart,
  routeDestination,
  routeSelectionMode,
  routeResult,
  onMapStateChange,
  onZoomChange,
  onCursorChange,
  onLocationSelect,
  onRouteStartSelect,
  onRouteDestinationSelect,
}: MapViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const markerRef = useRef<Marker | null>(null);
  const startMarkerRef = useRef<Marker | null>(null);
  const destinationMarkerRef = useRef<Marker | null>(null);
  const baseMapVisibleRef = useRef(baseMapVisible);
  const demRef = useRef(dem);
  const demVisibleRef = useRef(demVisible);
  const hillshadeVisibleRef = useRef(hillshadeVisible);
  const hillshadeOpacityRef = useRef(hillshadeOpacity);
  const supportingLayersRef = useRef(supportingLayers);
  const supportingVisibilityRef = useRef(supportingVisibility);
  const supportingOpacityRef = useRef(supportingOpacity);
  const costMapRef = useRef(costMap);
  const costVisibleRef = useRef(costVisible);
  const costFactorVisibilityRef = useRef(costFactorVisibility);
  const routeStartRef = useRef(routeStart);
  const routeDestinationRef = useRef(routeDestination);
  const routeResultRef = useRef(routeResult);
  const routeSelectionModeRef = useRef(routeSelectionMode);
  const styleLoadedRef = useRef(false);
  const callbacksRef = useRef({
    onMapStateChange,
    onZoomChange,
    onCursorChange,
    onLocationSelect,
    onRouteStartSelect,
    onRouteDestinationSelect,
  });
  const generatedCostLayers = Object.entries(costMap?.factors ?? {})
    .filter(([, factor]) => factor.generated)
    .map(([name]) => name)
    .sort()
    .join(",");
  const costLayerVisible = costVisible || Object.entries(costFactorVisibility).some(
    ([name, visible]) => visible && costMap?.factors[name]?.generated,
  );

  useEffect(() => {
    callbacksRef.current = {
      onMapStateChange,
      onZoomChange,
      onCursorChange,
      onLocationSelect,
      onRouteStartSelect,
      onRouteDestinationSelect,
    };
  }, [
    onMapStateChange,
    onZoomChange,
    onCursorChange,
    onLocationSelect,
    onRouteStartSelect,
    onRouteDestinationSelect,
  ]);

  useEffect(() => {
    demRef.current = dem;
    demVisibleRef.current = demVisible;
    hillshadeVisibleRef.current = hillshadeVisible;
    hillshadeOpacityRef.current = hillshadeOpacity;
    supportingLayersRef.current = supportingLayers;
    supportingVisibilityRef.current = supportingVisibility;
    supportingOpacityRef.current = supportingOpacity;
    costMapRef.current = costMap;
    costVisibleRef.current = costVisible;
    costFactorVisibilityRef.current = costFactorVisibility;
    routeStartRef.current = routeStart;
    routeDestinationRef.current = routeDestination;
    routeResultRef.current = routeResult;
    routeSelectionModeRef.current = routeSelectionMode;
  }, [
    dem,
    demVisible,
    hillshadeVisible,
    hillshadeOpacity,
    supportingLayers,
    supportingVisibility,
    supportingOpacity,
    costMap,
    costVisible,
    costFactorVisibility,
    routeStart,
    routeDestination,
    routeResult,
    routeSelectionMode,
  ]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    if (configurationError || !styleUrl) {
      callbacksRef.current.onMapStateChange("error", configurationError ?? "Map style is not configured.");
      return;
    }

    let map: MapLibreMap;
    try {
      map = new MapLibreMap({
        container,
        style: styleUrl,
        center: [-98.5, 39.5],
        zoom: 3.5,
        minZoom: 1,
        maxZoom: 18,
        cooperativeGestures: true,
      });
      map.addControl(new NavigationControl({ showCompass: true }), "top-right");
      mapRef.current = map;
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Map initialization failed.";
      callbacksRef.current.onMapStateChange("error", detail);
      return;
    }

    let styleLoaded = false;
    styleLoadedRef.current = false;
    callbacksRef.current.onMapStateChange("loading");

    map.on("load", () => {
      styleLoaded = true;
      styleLoadedRef.current = true;
      setBaseMapVisibility(map, baseMapVisibleRef.current);
      addDemLayers(map, demRef.current);
      addSupportingLayers(map, demRef.current, supportingLayersRef.current, supportingVisibilityRef.current, supportingOpacityRef.current);
      addCostLayers(map, demRef.current, costMapRef.current, costVisibleRef.current, costFactorVisibilityRef.current);
      ensureRouteLayers(map, routeResultRef.current);
      syncRouteMarker(map, startMarkerRef, routeStartRef.current, "#24734f");
      syncRouteMarker(map, destinationMarkerRef, routeDestinationRef.current, "#d85d3e");
      applyDemVisibility(map, demVisibleRef.current, hillshadeVisibleRef.current, hillshadeOpacityRef.current);
      callbacksRef.current.onMapStateChange("ready");
      callbacksRef.current.onZoomChange(map.getZoom());
    });
    map.on("error", (event) => {
      if (!styleLoaded) {
        callbacksRef.current.onMapStateChange("error", event.error.message || "Map style failed to load.");
      } else if (
        "sourceId" in event &&
        typeof event.sourceId === "string" &&
        (event.sourceId === "dem-image" ||
          event.sourceId === "hillshade-image" ||
          event.sourceId.startsWith("cost-"))
      ) {
        callbacksRef.current.onMapStateChange("error", "A raster map preview failed to load.");
      }
    });
    map.on("mousemove", (event) => {
      callbacksRef.current.onCursorChange({
        longitude: event.lngLat.lng,
        latitude: event.lngLat.lat,
      });
    });
    map.on("mouseout", () => callbacksRef.current.onCursorChange(null));
    map.on("click", (event) => {
      const coordinates = { longitude: event.lngLat.lng, latitude: event.lngLat.lat };
      callbacksRef.current.onLocationSelect(coordinates);
      if (routeSelectionModeRef.current === "start") {
        callbacksRef.current.onRouteStartSelect(coordinates);
      } else if (routeSelectionModeRef.current === "destination") {
        callbacksRef.current.onRouteDestinationSelect(coordinates);
      } else {
        markerRef.current?.remove();
        markerRef.current = new Marker({ color: "#d85d3e" })
          .setLngLat([coordinates.longitude, coordinates.latitude])
          .addTo(map);
      }
    });
    map.on("zoomend", () => callbacksRef.current.onZoomChange(map.getZoom()));

    const resizeObserver = new ResizeObserver(() => map.resize());
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      markerRef.current?.remove();
      markerRef.current = null;
      startMarkerRef.current?.remove();
      startMarkerRef.current = null;
      destinationMarkerRef.current?.remove();
      destinationMarkerRef.current = null;
      map.remove();
      mapRef.current = null;
      styleLoadedRef.current = false;
    };
  }, [styleUrl, configurationError]);

  useEffect(() => {
    baseMapVisibleRef.current = baseMapVisible;
    const map = mapRef.current;
    if (map) setBaseMapVisibility(map, baseMapVisible);
  }, [baseMapVisible]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleLoadedRef.current) return;
    addDemLayers(map, dem);
    applyDemVisibility(map, demVisible, hillshadeVisible, hillshadeOpacity);
  }, [dem]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleLoadedRef.current) return;
    addSupportingLayers(map, dem, supportingLayers, supportingVisibility, supportingOpacity);
  }, [dem, supportingLayers, supportingVisibility, supportingOpacity]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleLoadedRef.current) return;
    addCostLayers(map, dem, costMap, costVisible, costFactorVisibility);
    ensureRouteLayers(map, routeResultRef.current);
  }, [
    dem,
    costMap?.dem_id,
    costMap?.generated,
    costMap?.updated_at,
    generatedCostLayers,
    costVisible,
    costFactorVisibility,
  ]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleLoadedRef.current) return;
    syncRouteMarker(map, startMarkerRef, routeStart, "#24734f");
    syncRouteMarker(map, destinationMarkerRef, routeDestination, "#d85d3e");
    ensureRouteLayers(map, routeResult);
  }, [routeStart, routeDestination, routeResult]);

  useEffect(() => {
    const map = mapRef.current;
    if (map && styleLoadedRef.current) {
      applyDemVisibility(map, demVisible, hillshadeVisible, hillshadeOpacity);
    }
  }, [demVisible, hillshadeVisible, hillshadeOpacity]);

  return (
    <div className="map-frame" aria-label="Interactive map">
      <div className="map-canvas" ref={containerRef} />
      {configurationError && (
        <div className="map-message map-message--error" role="alert">
          <strong>Map configuration issue</strong>
          <span>{configurationError}</span>
        </div>
      )}
      {costLayerVisible && costMap?.generated && (
        <div className="cost-legend" aria-label="Traversal cost legend">
          <strong>{costVisible ? "Combined traversal cost" : "Factor traversal cost"}</strong>
          <div className="cost-legend-gradient" />
          <div><span>Low</span><span>High</span></div>
        </div>
      )}
      {routeSelectionMode && (
        <div className="route-map-instruction" aria-live="polite">
          Click the map to select the {routeSelectionMode === "start" ? "start point" : "destination"}.
        </div>
      )}
    </div>
  );
}