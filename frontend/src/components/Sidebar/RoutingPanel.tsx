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
  isCalculating: boolean;
  status: string;
  error: string;
  onSelectionModeChange: (mode: RouteSelectionMode) => void;
  onStartClear: () => void;
  onDestinationClear: () => void;
  onCalculate: () => void;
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
        <button
          type="button"
          className="route-calculate"
          disabled={!canCalculate}
          onClick={props.onCalculate}
        >
          {props.isCalculating ? "Calculating route…" : "Calculate least-cost route"}
        </button>
        {(props.route || props.error) && (
          <button type="button" className="route-clear" onClick={props.onRouteClear}>
            Clear route
          </button>
        )}
      </div>
      {props.status && <p className="route-status" aria-live="polite">{props.status}</p>}
      {props.error && <p className="route-error" role="alert">{props.error}</p>}
      {props.route && (
        <div className="route-results" aria-label="Route results">
          <strong>Route calculated</strong>
          <span>Total distance: {(props.route.distance_m / 1000).toFixed(3)} km</span>
          <span>Accumulated cost: {props.route.accumulated_cost.toFixed(2)} cost·m</span>
          <small>Calculated from the current combined cost raster.</small>
        </div>
      )}
    </section>
  );
}
