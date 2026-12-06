import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import CostConfigurationPanel from "./CostConfigurationPanel";
import type { CostMapPreferences, CostMapState } from "../../types/api";

afterEach(cleanup);

const factorNames = ["slope", "landcover", "roads", "water_bodies", "rivers", "vegetation"];

function makeState(landcoverAvailable = false): CostMapState {
  return {
    dem_id: "c770ca98492a4d64af3878e49808c243",
    generated: false,
    updated_at: null,
    landcover_class_costs: {
      "10": 0.75, "20": 0.55, "30": 0.3, "40": 0.45, "50": 1,
      "60": 0.15, "70": 0.85, "80": 0.95, "90": 0.9, "95": 1, "100": 0.65,
    },
    factors: Object.fromEntries(
      factorNames.map((name) => {
        const available = name === "slope" || (name === "landcover" && landcoverAvailable);
        return [
          name,
          {
            name,
            available,
            status: available ? "available" : "unavailable",
            source: name === "slope" ? "Uploaded DEM" : "ESA WorldCover",
            reason: available ? null : "No source dataset is available yet.",
            generated: false,
            enabled: available,
            weight: 1,
          },
        ];
      }),
    ),
  };
}

function makePreferences(): CostMapPreferences {
  return {
    factors: Object.fromEntries(
      factorNames.map((name) => [name, { enabled: name === "slope", weight: 1 }]),
    ),
    landcover_class_costs: { "10": 0.75 },
  };
}

function renderPanel(overrides: Partial<Parameters<typeof CostConfigurationPanel>[0]> = {}) {
  return render(
    <CostConfigurationPanel
      demId="c770ca98492a4d64af3878e49808c243"
      state={makeState()}
      preferences={makePreferences()}
      inspection={null}
      selectedCoordinates={null}
      error=""
      inspectionError=""
      isGenerating={false}
      onPreferencesChange={vi.fn()}
      onGenerate={vi.fn()}
      {...overrides}
    />,
  );
}

describe("cost configuration", () => {
  it("explains unavailable factors and disables their controls", () => {
    renderPanel();

    expect(screen.getAllByText("No source dataset is available yet.").length).toBeGreaterThan(0);
    expect((screen.getByLabelText("Enable Road proximity factor") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("Road proximity weight slider") as HTMLInputElement).disabled).toBe(true);
  });

  it("updates factor weights and submits the selected model", () => {
    const onPreferencesChange = vi.fn();
    const onGenerate = vi.fn();
    renderPanel({ onPreferencesChange, onGenerate });

    fireEvent.change(screen.getByLabelText("Slope numerical weight"), { target: { value: "12.5" } });
    expect(onPreferencesChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        factors: expect.objectContaining({ slope: { enabled: true, weight: 12.5 } }),
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Generate cost map" }));
    expect(onGenerate).toHaveBeenCalledOnce();
  });

  it("offers per-class WorldCover preferences when the dataset is available", () => {
    const onPreferencesChange = vi.fn();
    const preferences = makePreferences();
    renderPanel({
      state: makeState(true),
      preferences: {
        ...preferences,
        factors: { ...preferences.factors, landcover: { enabled: true, weight: 2 } },
        landcover_class_costs: makeState(true).landcover_class_costs,
      },
      onPreferencesChange,
    });

    fireEvent.click(screen.getByText("ESA WorldCover class costs"));
    fireEvent.change(screen.getByLabelText("Built-up numerical class cost"), {
      target: { value: "0.4" },
    });
    expect(onPreferencesChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        landcover_class_costs: expect.objectContaining({ "50": 0.4 }),
      }),
    );
  });

  it("resets customized factor and class preferences to defaults", () => {
    const onPreferencesChange = vi.fn();
    const preferences = makePreferences();
    renderPanel({
      state: makeState(true),
      preferences: {
        ...preferences,
        factors: {
          ...preferences.factors,
          slope: { enabled: true, weight: 20 },
          landcover: { enabled: true, weight: 5 },
        },
        landcover_class_costs: { ...makeState(true).landcover_class_costs, "50": 0.1 },
      },
      onPreferencesChange,
    });

    fireEvent.click(screen.getByRole("button", { name: "Reset to defaults" }));
    expect(onPreferencesChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        factors: expect.objectContaining({
          slope: { enabled: true, weight: 1 },
          landcover: { enabled: true, weight: 1 },
        }),
        landcover_class_costs: expect.objectContaining({ "50": 1 }),
      }),
    );
  });
});
