import type {
  GeographicCoordinates,
  RouteResult,
  RouteSelectionMode,
} from "../../types/api";

interface RoutingPanelProps {
  demId: string | null;
  costMapGenerated: boolean;
  costMapGenerating: boolean;
  costMapDirty: boolean;
  start: GeographicCoordinates | null;
  destination: GeographicCoordinates | null;
  selectionMode: RouteSelectionMode;
  route: RouteResult | null;
  alternatives: RouteResult[];
  selectedRouteId: string | null;
  requestedCount: number;
  isCalculating: boolean;
  status: string;
  error: string;
  onSelectionModeChange: (mode: RouteSelectionMode) => void;
  onStartClear: () => void;
  onDestinationClear: () => void;
  onCalculate: (requestedCount: number) => void;
  onRequestedCountChange: (count: number) => void;
  onRouteSelect: (route: RouteResult) => void;
  onRouteClear: () => void;
}

function PointReadout({
  label,
  point,
  onClear,
}: {
  label: string;
  point: GeographicCoordinates | null;
  onClear: () => void;
}) {
  return (
    <div className="route-point">
      <div>
        <strong>{label}</strong>
        <span>
          {point
            ? `${point.latitude.toFixed(5)}, ${point.longitude.toFixed(5)}`
            : "Not selected"}
        </span>
      </div>
      {point && (
        <button type="button" className="route-clear-point" onClick={onClear}>
          Clear
        </button>
      )}
    </div>
  );
}

export default function RoutingPanel(props: RoutingPanelProps) {
  const canCalculate = Boolean(
    props.demId &&
    props.costMapGenerated &&
    !props.costMapGenerating &&
    !props.costMapDirty &&
    props.start &&
    props.destination &&
    !props.isCalculating,
  );
  const selectedRoute = props.alternatives.find(
    (route) => route.route_id === props.selectedRouteId,
  ) ?? props.route;

  let availabilityMessage = "";
  if (props.costMapGenerating) {
    availabilityMessage = "Cost map is being updated. Routing will be available when generation finishes.";
  } else if (!props.demId) {
    availabilityMessage = "Upload a georeferenced DEM before selecting route points.";
  } else if (!props.costMapGenerated) {
    availabilityMessage = "Generate a valid combined cost map before calculating a route.";
  } else if (props.costMapDirty) {
    availabilityMessage = "Cost-factor preferences have changed. Update the cost map before routing.";
  } else if (!props.start || !props.destination) {
    availabilityMessage = "Select both points on the map. Choose a point type, then click the map.";
  }

  return (
    <section className="sidebar-section routing-section" aria-labelledby="routing-heading">
      <div className="section-heading">
        <div>
          <span className="section-kicker">03 / ROUTING</span>
          <h2 id="routing-heading">Least-cost route</h2>
        </div>
        <span className="section-count">A*</span>
      </div>
      <p className="routing-instructions">
        Select a point type, then click its location on the map. Select the same mode again to move a point.
      </p>
      <div className="route-selection-actions">
        <button
          type="button"
          className={`route-select-button${props.selectionMode === "start" ? " route-select-button--active" : ""}`}
          aria-pressed={props.selectionMode === "start"}
          disabled={!props.demId || props.costMapGenerating}
          onClick={() => props.onSelectionModeChange(props.selectionMode === "start" ? null : "start")}
        >
          Select start point
        </button>
        <button
          type="button"
          className={`route-select-button route-select-button--destination${props.selectionMode === "destination" ? " route-select-button--active" : ""}`}
          aria-pressed={props.selectionMode === "destination"}
          disabled={!props.demId || props.costMapGenerating}
          onClick={() =>
            props.onSelectionModeChange(
              props.selectionMode === "destination" ? null : "destination",
            )
          }
        >
          Select destination
        </button>
      </div>
      <div className="route-points">
        <PointReadout label="Start" point={props.start} onClear={props.onStartClear} />
        <PointReadout
          label="Destination"
          point={props.destination}
          onClear={props.onDestinationClear}
        />
      </div>
      {props.selectionMode && (
        <p className="routing-active-instruction" aria-live="polite">
          Click the map to {props.selectionMode === "start" ? "place or move the start point" : "place or move the destination"}.
        </p>
      )}
      {availabilityMessage && <p className="routing-note">{availabilityMessage}</p>}
      <div className="route-actions">
        <label className="route-count">
          Alternatives
          <select
            aria-label="Number of route alternatives"
            value={props.requestedCount}
            onChange={(event) => props.onRequestedCountChange(Number(event.target.value))}
          >
            {[1, 2, 3, 4, 5].map((count) => <option key={count} value={count}>{count}</option>)}
          </select>
        </label>
        <button
          type="button"
          className="route-calculate"
          disabled={!canCalculate}
          onClick={() => props.onCalculate(props.requestedCount)}
        >
          {props.isCalculating ? "Generating routes…" : "Generate route alternatives"}
        </button>
        {(props.route || props.error || props.alternatives.length > 0) && (
          <button type="button" className="route-clear" onClick={props.onRouteClear}>
            Clear route
          </button>
        )}
      </div>
      {props.status && <p className="route-status" aria-live="polite">{props.status}</p>}
      {props.error && <p className="route-error" role="alert">{props.error}</p>}
      {props.alternatives.length > 0 && (
        <div className="route-comparison" aria-label="Route comparison">
          <strong>Compare routes ({props.alternatives.length})</strong>
          {props.alternatives.length < props.requestedCount && (
            <small>Only {props.alternatives.length} meaningfully different route{props.alternatives.length === 1 ? "" : "s"} found.</small>
          )}
          {props.alternatives.map((alternative, index) => (
            <button
              type="button"
              key={alternative.route_id}
              className={`route-alternative${alternative.route_id === props.selectedRouteId ? " route-alternative--selected" : ""}`}
              onClick={() => props.onRouteSelect(alternative)}
              aria-pressed={alternative.route_id === props.selectedRouteId}
            >
              <span className={`route-alternative-swatch route-alternative-swatch--${index % 5}`} />
              <span className="route-alternative-copy">
                <strong>{alternative.name}</strong>
                <span>Distance: {(alternative.distance_m / 1000).toFixed(3)} km</span>
                <span>Accumulated cost: {alternative.accumulated_cost.toFixed(2)} cost·m</span>
                <span>Avg / max slope: {formatMetric(alternative.average_slope_degrees, "°")} / {formatMetric(alternative.maximum_slope_degrees, "°")}</span>
                <span>Elevation gain / loss: {formatMetric(alternative.elevation_gain_m, " m")} / {formatMetric(alternative.elevation_loss_m, " m")}</span>
                <small>
                  Elevation {formatMetric(alternative.minimum_elevation_m, "–")} to {formatMetric(alternative.maximum_elevation_m, " m")}
                  {" · "}NDVI {formatMetric(alternative.average_vegetation_index, "")}
                </small>
              </span>
            </button>
          ))}
          {selectedRoute && (
            <small className="route-cost-explanation">
              Selected: {selectedRoute.name}. Distance is geographical length; accumulated cost is the raster-weighted routing objective.
            </small>
          )}
        </div>
      )}
      {props.route && (
        <div className="route-results" aria-label="Route results">
          <strong>{selectedRoute?.name ?? "Route calculated"}</strong>
          <span>Total distance: {(props.route.distance_m / 1000).toFixed(3)} km</span>
          <span>Accumulated cost: {props.route.accumulated_cost.toFixed(2)} cost·m</span>
          <small>Average slope: {formatMetric(props.route.average_slope_degrees, "°")}; maximum slope: {formatMetric(props.route.maximum_slope_degrees, "°")}.</small>
          <small>Average elevation: {formatMetric(props.route.average_elevation_m, " m")}.</small>
          <small>Calculated from the current combined cost raster and enabled constraints.</small>
        </div>
      )}
    </section>
  );
}

function formatMetric(value: number | null, unit: string): string {
  return value === null || !Number.isFinite(value) ? "Unavailable" : `${value.toFixed(1)}${unit}`;
}
