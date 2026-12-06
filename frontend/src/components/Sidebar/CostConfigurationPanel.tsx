import type {
  CostMapInspection,
  CostMapPreferences,
  CostMapState,
  GeographicCoordinates,
} from "../../types/api";

interface CostConfigurationPanelProps {
  demId: string | null;
  state: CostMapState | null;
  preferences: CostMapPreferences | null;
  inspection: CostMapInspection | null;
  selectedCoordinates: GeographicCoordinates | null;
  error: string;
  inspectionError: string;
  isGenerating: boolean;
  onPreferencesChange: (preferences: CostMapPreferences) => void;
  onGenerate: () => void;
}

const FACTORS = [
  { id: "slope", label: "Slope", explanation: "Steeper terrain receives higher cost; capped at 60°." },
  { id: "landcover", label: "Land cover", explanation: "ESA WorldCover classes use editable class-specific penalties." },
  { id: "roads", label: "Road proximity", explanation: "Cost increases with distance from mapped roads (up to 1 km)." },
  { id: "water_bodies", label: "Water bodies", explanation: "Mapped water pixels receive a soft cost, not a barrier." },
  { id: "rivers", label: "Rivers", explanation: "Mapped river pixels receive a soft cost, not a barrier." },
  { id: "vegetation", label: "Vegetation (NDVI)", explanation: "Higher NDVI is treated as higher environmental cost." },
] as const;

const DEFAULT_WEIGHTS: Record<string, number> = {
  slope: 1,
  landcover: 1,
  roads: 1,
  water_bodies: 1,
  rivers: 0.8,
  vegetation: 0.8,
};

const DEFAULT_LANDCOVER_COSTS: Record<string, number> = {
  "10": 0.75,
  "20": 0.55,
  "30": 0.3,
  "40": 0.45,
  "50": 1,
  "60": 0.15,
  "70": 0.85,
  "80": 0.95,
  "90": 0.9,
  "95": 1,
  "100": 0.65,
};

const LANDCOVER_CLASSES: Record<string, string> = {
  "10": "Tree cover",
  "20": "Shrubland",
  "30": "Grassland",
  "40": "Cropland",
  "50": "Built-up",
  "60": "Bare / sparse vegetation",
  "70": "Snow and ice",
  "80": "Permanent water",
  "90": "Herbaceous wetland",
  "95": "Mangroves",
  "100": "Moss and lichen",
};

function defaultPreferences(state: CostMapState): CostMapPreferences {
  return {
    factors: Object.fromEntries(
      FACTORS.map(({ id }) => [
        id,
        {
          enabled: state.factors[id]?.available ?? false,
          weight: DEFAULT_WEIGHTS[id],
        },
      ]),
    ),
    landcover_class_costs: { ...DEFAULT_LANDCOVER_COSTS },
  };
}

export default function CostConfigurationPanel({
  demId,
  state,
  preferences,
  inspection,
  selectedCoordinates,
  error,
  inspectionError,
  isGenerating,
  onPreferencesChange,
  onGenerate,
}: CostConfigurationPanelProps) {
  const config = state && (preferences ?? defaultPreferences(state));
  const activeFactors = config
    ? FACTORS.filter(({ id }) =>
      state?.factors[id]?.available &&
      config.factors[id]?.enabled &&
      config.factors[id]?.weight > 0,
    )
    : [];
  const weightsValid = config
    ? Object.entries(config.factors).every(([, preference]) =>
      Number.isFinite(preference.weight) && preference.weight >= 0 && preference.weight <= 100,
    )
    : false;
  const classCostsValid = config
    ? Object.values(config.landcover_class_costs).every((cost) =>
      Number.isFinite(cost) && cost >= 0 && cost <= 1,
    )
    : false;
  const canGenerate = Boolean(
    demId &&
    state &&
    config &&
    weightsValid &&
    classCostsValid &&
    activeFactors.length > 0 &&
    !isGenerating,
  );

  const updateFactor = (name: string, values: Partial<{ enabled: boolean; weight: number }>) => {
    if (!config) return;
    onPreferencesChange({
      ...config,
      factors: {
        ...config.factors,
        [name]: { ...config.factors[name], ...values },
      },
    });
  };

  const updateClassCost = (classId: string, cost: number) => {
    if (!config) return;
    onPreferencesChange({
      ...config,
      landcover_class_costs: { ...config.landcover_class_costs, [classId]: cost },
    });
  };

  return (
    <section className="sidebar-section cost-section" aria-labelledby="cost-heading">
      <div className="section-heading">
        <div>
          <span className="section-kicker">02 / ANALYSIS</span>
          <h2 id="cost-heading">Cost model</h2>
        </div>
        <span className="section-count">{activeFactors.length} ACTIVE</span>
      </div>
      {!demId && <p className="cost-empty">Upload a georeferenced DEM to configure cost factors.</p>}
      {demId && !state && <p className="cost-empty">Checking available geographical datasets…</p>}
      {error && !state && <p className="cost-error" role="alert">{error}</p>}
      {state && config && (
        <>
          <p className="cost-model-note">
            Combined cost is the weighted mean of valid 0–1 factor costs at each cell.
            NoData cells are excluded; missing factor coverage does not count as zero.
          </p>
          {FACTORS.map(({ id, label, explanation }) => {
            const factor = state.factors[id];
            const preference = config.factors[id];
            if (!factor || !preference) return null;
            const available = factor.available;
            const enabled = available && preference.enabled;
            return (
              <article className="cost-factor" key={id}>
                <div className="cost-factor-heading">
                  <label className="cost-factor-toggle">
                    <input
                      type="checkbox"
                      aria-label={`Enable ${label} factor`}
                      checked={available && preference.enabled}
                      disabled={!available}
                      onChange={(event) => updateFactor(id, { enabled: event.target.checked })}
                    />
                    <strong>{label}</strong>
                  </label>
                  <span className={`cost-availability${available ? " cost-availability--available" : ""}`}>
                    {available ? (factor.generated ? "READY" : "AVAILABLE") : "UNAVAILABLE"}
                  </span>
                </div>
                <p>{explanation}</p>
                <div className="cost-source">Source: {factor.source}</div>
                {factor.reason && !available && <div className="cost-unavailable">{factor.reason}</div>}
                <label className="cost-weight">
                  <span>Weight</span>
                  <input
                    type="range"
                    aria-label={`${label} weight slider`}
                    min="0"
                    max="100"
                    step="1"
                    value={Math.min(100, Math.max(0, preference.weight))}
                    disabled={!available || !enabled}
                    onChange={(event) => updateFactor(id, { weight: Number(event.target.value) })}
                  />
                  <input
                    type="number"
                    aria-label={`${label} numerical weight`}
                    min="0"
                    max="100"
                    step="0.1"
                    value={preference.weight}
                    disabled={!available || !enabled}
                    onChange={(event) => updateFactor(id, { weight: Number(event.target.value) })}
                  />
                </label>
                {id === "landcover" && available && (
                  <details className="landcover-costs">
                    <summary>ESA WorldCover class costs</summary>
                    <p>Set the relative traversal cost for each mapped class (0 = lower, 1 = higher).</p>
                    {Object.entries(LANDCOVER_CLASSES).map(([classId, className]) => (
                      <label className="landcover-cost-row" key={classId}>
                        <span>{className}</span>
                        <input
                          type="range"
                          aria-label={`${className} class cost slider`}
                          min="0"
                          max="1"
                          step="0.05"
                          value={config.landcover_class_costs[classId] ?? 0}
                          disabled={!enabled}
                          onChange={(event) => updateClassCost(classId, Number(event.target.value))}
                        />
                        <input
                          type="number"
                          aria-label={`${className} numerical class cost`}
                          min="0"
                          max="1"
                          step="0.05"
                          value={config.landcover_class_costs[classId] ?? 0}
                          disabled={!enabled}
                          onChange={(event) => updateClassCost(classId, Number(event.target.value))}
                        />
                      </label>
                    ))}
                  </details>
                )}
              </article>
            );
          })}
          <div className="cost-active">
            Active factors: {activeFactors.length ? activeFactors.map(({ label }) => label).join(", ") : "none"}
          </div>
          <div className="cost-actions">
            <button
              type="button"
              className="cost-reset"
              disabled={!state}
              onClick={() => onPreferencesChange(defaultPreferences(state))}
            >
              Reset to defaults
            </button>
            <button
              type="button"
              className="cost-generate"
              disabled={!canGenerate}
              onClick={onGenerate}
            >
              {isGenerating ? "Generating…" : state.generated ? "Update cost map" : "Generate cost map"}
            </button>
          </div>
          {(!weightsValid || !classCostsValid) && (
            <p className="cost-error" role="alert">Weights must be 0–100 and class costs must be 0–1.</p>
          )}
          {activeFactors.length === 0 && (
            <p className="cost-error" role="alert">
              Enable at least one available factor with a weight above zero to generate a cost map.
            </p>
          )}
          {error && <p className="cost-error" role="alert">{error}</p>}
          {state.generated && (
            <div className="cost-inspection">
              <strong>Inspect cost at map click</strong>
              {!selectedCoordinates && <span>Click a location on the map.</span>}
              {inspectionError && <span className="cost-error">{inspectionError}</span>}
              {inspection && !inspection.inside_dem && <span>Selected location is outside the DEM.</span>}
              {inspection?.inside_dem && (
                <>
                  {inspection.combined_cost === null
                    ? <span>Selected cell has NoData.</span>
                    : <span>Combined: {(inspection.combined_cost * 100).toFixed(1)}% cost</span>}
                  {FACTORS.filter(({ id }) => state.factors[id]?.available).map(({ id, label }) => (
                    <span key={id}>
                      {label}: {inspection.factors[id] === null || inspection.factors[id] === undefined
                        ? "NoData"
                        : `${(inspection.factors[id]! * 100).toFixed(1)}%`}
                    </span>
                  ))}
                </>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
