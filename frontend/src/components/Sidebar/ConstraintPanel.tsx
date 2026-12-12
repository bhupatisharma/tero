import { useState } from "react";
import type {
  GeographicConstraint,
  GeographicCoordinates,
  ConstraintType,
} from "../../types/api";

interface ConstraintPanelProps {
  demId: string | null;
  constraints: GeographicConstraint[];
  selectedId: string | null;
  drawMode: "polygon" | "circle" | null;
  draftPolygon: GeographicCoordinates[];
  circleCenter: GeographicCoordinates | null;
  circleRadius: number;
  onSelect: (id: string | null) => void;
  onDrawModeChange: (mode: "polygon" | "circle" | null) => void;
  onCircleCenterChange: (center: GeographicCoordinates | null) => void;
  onCircleRadiusChange: (radius: number) => void;
  onCreatePolygon: (name: string, type: ConstraintType, penalty: number) => void;
  onCreateCircle: (name: string, type: ConstraintType, penalty: number) => void;
  onUpdate: (id: string, payload: {
    name?: string;
    constraint_type?: ConstraintType;
    enabled?: boolean;
    penalty?: number;
    radius_m?: number;
    center?: GeographicCoordinates | null;
  }) => void;
  onDelete: (id: string) => void;
  onImport: (file: File, type: ConstraintType, penalty: number) => void;
  onRedrawPolygon: (id: string) => void;
  error: string;
  status: string;
}

export default function ConstraintPanel(props: ConstraintPanelProps) {
  const [name, setName] = useState("Restricted area");
  const [type, setType] = useState<ConstraintType>("hard");
  const [penalty, setPenalty] = useState(0.5);
  const [importType, setImportType] = useState<ConstraintType>("soft");
  const [importPenalty, setImportPenalty] = useState(0.5);

  return (
    <section className="sidebar-section constraint-section" aria-labelledby="constraint-heading">
      <div className="section-heading">
        <div>
          <span className="section-kicker">05 / CONSTRAINTS</span>
          <h2 id="constraint-heading">Geographical constraints</h2>
        </div>
        <span className="section-count">{props.constraints.length}</span>
      </div>

      {!props.demId && <p className="constraint-note">Upload a georeferenced DEM before adding constraints.</p>}

      <div className="constraint-form">
        <label>
          Name
          <input value={name} maxLength={120} onChange={(event) => setName(event.target.value)} />
        </label>
        <label>
          Type
          <select value={type} onChange={(event) => setType(event.target.value as ConstraintType)}>
            <option value="hard">Hard - never cross</option>
            <option value="soft">Soft - add penalty</option>
          </select>
        </label>
        {type === "soft" && (
          <label>
            Penalty
            <input type="number" min="0" max="10" step="0.1" value={penalty}
              onChange={(event) => setPenalty(Number(event.target.value))} />
          </label>
        )}
        <div className="constraint-draw-actions">
          <button type="button" disabled={!props.demId}
            className={props.drawMode === "polygon" ? "constraint-button constraint-button--active" : "constraint-button"}
            onClick={() => props.onDrawModeChange(props.drawMode === "polygon" ? null : "polygon")}>
            {props.drawMode === "polygon" ? "Cancel polygon" : "Draw polygon"}
          </button>
          <button type="button" disabled={!props.demId}
            className={props.drawMode === "circle" ? "constraint-button constraint-button--active" : "constraint-button"}
            onClick={() => props.onDrawModeChange(props.drawMode === "circle" ? null : "circle")}>
            {props.drawMode === "circle" ? "Cancel circle" : "Draw circle"}
          </button>
        </div>
        {props.drawMode === "polygon" && (
          <div className="constraint-draft">
            <span>{props.draftPolygon.length} point{props.draftPolygon.length === 1 ? "" : "s"} selected</span>
            <button type="button" disabled={props.draftPolygon.length < 3}
              onClick={() => props.onCreatePolygon(name.trim(), type, penalty)}>Finish polygon</button>
          </div>
        )}
        {props.drawMode === "circle" && (
          <div className="constraint-draft">
            <span>{props.circleCenter ? "Centre selected" : "Click map to select centre"}</span>
            <label>
              Radius (m)
              <input type="number" min="1" max="100000" value={props.circleRadius}
                onChange={(event) => props.onCircleRadiusChange(Number(event.target.value))} />
            </label>
            <button type="button"
              disabled={!props.circleCenter}
              onClick={() => props.onCreateCircle(name.trim(), type, penalty)}>Save circle</button>
          </div>
        )}
      </div>

      <div className="constraint-import">
        <span className="field-label">Import GeoJSON</span>
        <div className="constraint-import-options">
          <select value={importType} onChange={(event) => setImportType(event.target.value as ConstraintType)}>
            <option value="hard">Hard</option>
            <option value="soft">Soft</option>
          </select>
          {importType === "soft" && (
            <input type="number" min="0" max="10" step="0.1" value={importPenalty}
              onChange={(event) => setImportPenalty(Number(event.target.value))} aria-label="Imported soft penalty" />
          )}
        </div>
        <input
          type="file"
          accept=".geojson,.json,application/geo+json"
          disabled={!props.demId}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) props.onImport(file, importType, importPenalty);
            event.target.value = "";
          }}
        />
      </div>

      <div className="constraint-list">
        {props.constraints.length === 0 && <p className="constraint-empty">No constraints created.</p>}
        {props.constraints.map((constraint) => (
          <article
            key={constraint.id}
            className={`constraint-item${props.selectedId === constraint.id ? " constraint-item--selected" : ""}${!constraint.enabled ? " constraint-item--disabled" : ""}`}
          >
            <button type="button" className="constraint-select" onClick={() => props.onSelect(
              props.selectedId === constraint.id ? null : constraint.id,
            )}>
              <span className={`constraint-swatch constraint-swatch--${constraint.constraint_type}`} />
              <span>
                <strong>{constraint.name}</strong>
                <small>{constraint.constraint_type === "hard" ? "HARD" : `SOFT / ${constraint.penalty.toFixed(1)}`} · {constraint.kind}</small>
              </span>
            </button>
            <label className="constraint-enabled">
              <input type="checkbox" checked={constraint.enabled}
                onChange={(event) => props.onUpdate(constraint.id, { enabled: event.target.checked })} />
              Enabled
            </label>
            {props.selectedId === constraint.id && (
              <div className="constraint-edit">
                <input
                  value={constraint.name}
                  maxLength={120}
                  aria-label={`Name for ${constraint.name}`}
                  onChange={(event) => props.onUpdate(constraint.id, { name: event.target.value })}
                />
                <select
                  value={constraint.constraint_type}
                  aria-label={`Type for ${constraint.name}`}
                  onChange={(event) => props.onUpdate(constraint.id, { constraint_type: event.target.value as ConstraintType })}
                >
                  <option value="hard">Hard</option>
                  <option value="soft">Soft</option>
                </select>
                {constraint.constraint_type === "soft" && (
                  <input type="number" min="0" max="10" step="0.1" value={constraint.penalty}
                    aria-label={`Penalty for ${constraint.name}`}
                    onChange={(event) => props.onUpdate(constraint.id, { penalty: Number(event.target.value) })} />
                )}
                {constraint.kind === "circle" && (
                  <>
                    <input type="number" min="1" max="100000" value={constraint.radius_m ?? 1000}
                      aria-label={`Radius for ${constraint.name}`}
                      onChange={(event) => props.onUpdate(constraint.id, { radius_m: Number(event.target.value) })} />
                    <input type="number" step="0.00001" value={constraint.center?.longitude ?? 0}
                      aria-label={`Centre longitude for ${constraint.name}`}
                      onChange={(event) => props.onUpdate(constraint.id, {
                        center: { longitude: Number(event.target.value), latitude: constraint.center?.latitude ?? 0 },
                      })} />
                    <input type="number" step="0.00001" value={constraint.center?.latitude ?? 0}
                      aria-label={`Centre latitude for ${constraint.name}`}
                      onChange={(event) => props.onUpdate(constraint.id, {
                        center: { longitude: constraint.center?.longitude ?? 0, latitude: Number(event.target.value) },
                      })} />
                  </>
                )}
                {constraint.kind === "polygon" && (
                  <button type="button" onClick={() => props.onRedrawPolygon(constraint.id)}>Redraw / resize</button>
                )}
                <button type="button" className="constraint-delete" onClick={() => props.onDelete(constraint.id)}>Delete</button>
              </div>
            )}
          </article>
        ))}
      </div>
      {props.status && <p className="constraint-status" aria-live="polite">{props.status}</p>}
      {props.error && <p className="constraint-error" role="alert">{props.error}</p>}
    </section>
  );
}
