import LayerManager from "../LayerManager/LayerManager";
import CostConfigurationPanel from "./CostConfigurationPanel";
import DemUploadPanel from "./DemUploadPanel";
import RoutingPanel from "./RoutingPanel";
import ConstraintPanel from "./ConstraintPanel";
import StatusPanel from "../StatusPanel/StatusPanel";
import type {
  BackendHealth,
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
} from "../../types/api";

interface SidebarProps {
  backend: BackendHealth;
  mapState: MapState;
  mapDetail: string;
  zoom: number;
  selectedCoordinates: GeographicCoordinates | null;
  cursorCoordinates: GeographicCoordinates | null;
  baseMapVisible: boolean;
  onBaseMapVisibleChange: (visible: boolean) => void;
  dem: DemMetadata | null;
  demUploading: boolean;
  demRestoring: boolean;
  demProgress: number;
  demUploadError: string;
  demRemoveError: string;
  onDemUpload: (file: File) => void;
  onDemUploadCancel: () => void;
  onDemRemove: () => void;
  demVisible: boolean;
  onDemVisibleChange: (visible: boolean) => void;
  hillshadeVisible: boolean;
  onHillshadeVisibleChange: (visible: boolean) => void;
  hillshadeOpacity: number;
  onHillshadeOpacityChange: (opacity: number) => void;
  supportingLayers: SupportingLayersResponse | null;
  supportingVisibility: Record<string, boolean>;
  onSupportingVisibilityChange: (name: string, visible: boolean) => void;
  supportingOpacity: Record<string, number>;
  onSupportingOpacityChange: (name: string, opacity: number) => void;
  costMap: CostMapState | null;
  costVisible: boolean;
  onCostVisibleChange: (visible: boolean) => void;
  costFactorVisibility: Record<string, boolean>;
  onCostFactorVisibilityChange: (name: string, visible: boolean) => void;
  costPreferences: CostMapPreferences | null;
  costInspection: CostMapInspection | null;
  costError: string;
  costInspectionError: string;
  costGenerating: boolean;
  onCostPreferencesChange: (preferences: CostMapPreferences) => void;
  onGenerateCostMap: () => void;
  routeStart: GeographicCoordinates | null;
  routeDestination: GeographicCoordinates | null;
  routeSelectionMode: RouteSelectionMode;
  routeResult: RouteResult | null;
  routeAlternatives: RouteResult[];
  selectedRouteId: string | null;
  requestedRouteCount: number;
  costMapDirty: boolean;
  routeCalculating: boolean;
  routeStatus: string;
  routeError: string;
  onRouteSelectionModeChange: (mode: RouteSelectionMode) => void;
  onRouteStartClear: () => void;
  onRouteDestinationClear: () => void;
  onCalculateRoute: (requestedCount: number) => void;
  onRequestedRouteCountChange: (count: number) => void;
  onRouteSelect: (route: RouteResult) => void;
  onClearRoute: () => void;
  constraints: GeographicConstraint[];
  selectedConstraintId: string | null;
  constraintDrawMode: "polygon" | "circle" | null;
  draftPolygon: GeographicCoordinates[];
  circleCenter: GeographicCoordinates | null;
  circleRadius: number;
  constraintStatus: string;
  constraintError: string;
  onConstraintSelect: (id: string | null) => void;
  onConstraintDrawModeChange: (mode: "polygon" | "circle" | null) => void;
  onCircleCenterChange: (center: GeographicCoordinates | null) => void;
  onCircleRadiusChange: (radius: number) => void;
  onCreatePolygonConstraint: (name: string, type: "hard" | "soft", penalty: number) => void;
  onCreateCircleConstraint: (name: string, type: "hard" | "soft", penalty: number) => void;
  onUpdateConstraint: (id: string, payload: {
    name?: string;
    constraint_type?: "hard" | "soft";
    enabled?: boolean;
    penalty?: number;
    radius_m?: number;
    center?: GeographicCoordinates | null;
  }) => void;
  onDeleteConstraint: (id: string) => void;
  onImportConstraints: (file: File, type: "hard" | "soft", penalty: number) => void;
  onRedrawPolygon: (id: string) => void;
  isOpen: boolean;
}

function CoordinateReadout({ coordinates }: { coordinates: GeographicCoordinates | null }) {
  if (!coordinates) return <span className="coordinate-value coordinate-value--empty">Click map to select</span>;
  return (
    <span className="coordinate-value">
      {Math.abs(coordinates.latitude).toFixed(5)}° {coordinates.latitude < 0 ? "S" : "N"},{" "}
      {Math.abs(coordinates.longitude).toFixed(5)}° {coordinates.longitude < 0 ? "W" : "E"}
    </span>
  );
}

export default function Sidebar(props: SidebarProps) {
  return (
    <aside className={`sidebar${props.isOpen ? " sidebar--open" : ""}`} aria-label="Map workspace controls">
      <section className="sidebar-section map-controls" aria-labelledby="map-controls-heading">
        <div className="section-heading">
          <div>
            <span className="section-kicker">00 / VIEW</span>
            <h2 id="map-controls-heading">Map controls</h2>
          </div>
          <span className="map-index">2D</span>
        </div>
        <div className="metric-row">
          <span>Current zoom</span>
          <strong>{props.zoom.toFixed(1)} <small>×</small></strong>
        </div>
        <div className="coordinate-block">
          <span className="field-label">Selected coordinates</span>
          <CoordinateReadout coordinates={props.selectedCoordinates} />
        </div>
        <div className="coordinate-block coordinate-block--cursor">
          <span className="field-label">Cursor position</span>
          <CoordinateReadout coordinates={props.cursorCoordinates} />
        </div>
      </section>
      <LayerManager
        baseMapVisible={props.baseMapVisible}
        onBaseMapVisibleChange={props.onBaseMapVisibleChange}
        dem={props.dem}
        demVisible={props.demVisible}
        onDemVisibleChange={props.onDemVisibleChange}
        hillshadeVisible={props.hillshadeVisible}
        onHillshadeVisibleChange={props.onHillshadeVisibleChange}
        hillshadeOpacity={props.hillshadeOpacity}
        onHillshadeOpacityChange={props.onHillshadeOpacityChange}
        supportingLayers={props.supportingLayers}
        supportingVisibility={props.supportingVisibility}
        onSupportingVisibilityChange={props.onSupportingVisibilityChange}
        supportingOpacity={props.supportingOpacity}
        onSupportingOpacityChange={props.onSupportingOpacityChange}
        costMap={props.costMap}
        costVisible={props.costVisible}
        onCostVisibleChange={props.onCostVisibleChange}
        costFactorVisibility={props.costFactorVisibility}
        onCostFactorVisibilityChange={props.onCostFactorVisibilityChange}
      />
      <DemUploadPanel
        dem={props.dem}
        isUploading={props.demUploading}
        isRestoring={props.demRestoring}
        progress={props.demProgress}
        uploadError={props.demUploadError}
        removeError={props.demRemoveError}
        onUpload={props.onDemUpload}
        onCancelUpload={props.onDemUploadCancel}
        onRemove={props.onDemRemove}
      />
      <CostConfigurationPanel
        demId={props.dem?.dem_id ?? null}
        state={props.costMap}
        preferences={props.costPreferences}
        inspection={props.costInspection}
        selectedCoordinates={props.selectedCoordinates}
        error={props.costError}
        inspectionError={props.costInspectionError}
        isGenerating={props.costGenerating}
        onPreferencesChange={props.onCostPreferencesChange}
        onGenerate={props.onGenerateCostMap}
      />
      <ConstraintPanel
        demId={props.dem?.dem_id ?? null}
        constraints={props.constraints}
        selectedId={props.selectedConstraintId}
        drawMode={props.constraintDrawMode}
        draftPolygon={props.draftPolygon}
        circleCenter={props.circleCenter}
        circleRadius={props.circleRadius}
        onSelect={props.onConstraintSelect}
        onDrawModeChange={props.onConstraintDrawModeChange}
        onCircleCenterChange={props.onCircleCenterChange}
        onCircleRadiusChange={props.onCircleRadiusChange}
        onCreatePolygon={props.onCreatePolygonConstraint}
        onCreateCircle={props.onCreateCircleConstraint}
        onUpdate={props.onUpdateConstraint}
        onDelete={props.onDeleteConstraint}
        onImport={props.onImportConstraints}
        onRedrawPolygon={props.onRedrawPolygon}
        error={props.constraintError}
        status={props.constraintStatus}
      />
      <RoutingPanel
        demId={props.dem?.dem_id ?? null}
        costMapGenerated={Boolean(props.costMap?.generated)}
        costMapGenerating={props.costGenerating}
        costMapDirty={props.costMapDirty}
        start={props.routeStart}
        destination={props.routeDestination}
        selectionMode={props.routeSelectionMode}
        route={props.routeResult}
        alternatives={props.routeAlternatives}
        selectedRouteId={props.selectedRouteId}
        requestedCount={props.requestedRouteCount}
        isCalculating={props.routeCalculating}
        status={props.routeStatus}
        error={props.routeError}
        onSelectionModeChange={props.onRouteSelectionModeChange}
        onStartClear={props.onRouteStartClear}
        onDestinationClear={props.onRouteDestinationClear}
        onCalculate={props.onCalculateRoute}
        onRequestedCountChange={props.onRequestedRouteCountChange}
        onRouteSelect={props.onRouteSelect}
        onRouteClear={props.onClearRoute}
      />
      <StatusPanel backend={props.backend} mapState={props.mapState} mapDetail={props.mapDetail} />
      <div className="sidebar-footer">
        <span className="footer-rule" />
        <span>TERO / COST ANALYSIS / ROUTING / CONSTRAINTS / PHASE 06</span>
      </div>
    </aside>
  );
}
