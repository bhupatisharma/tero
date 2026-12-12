import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import RoutingPanel from "./RoutingPanel";
import type { RouteResult } from "../../types/api";

afterEach(cleanup);

const route: RouteResult = {
  route_id: "route-1",
  name: "Route 1",
  geometry: {
    type: "LineString",
    coordinates: [[-122.1, 37.1], [-122.2, 37.2]],
  },
  distance_m: 2345,
  accumulated_cost: 678.9,
  average_slope_degrees: 2,
  maximum_slope_degrees: 4,
  average_elevation_m: 10,
  minimum_elevation_m: 8,
  maximum_elevation_m: 12,
  elevation_gain_m: 4,
  elevation_loss_m: 2,
  average_vegetation_index: null,
  average_environmental_cost: null,
  calculation_status: "success",
};

function renderPanel(overrides: Partial<ComponentProps<typeof RoutingPanel>> = {}) {
  return render(
    <RoutingPanel
      demId="dem-id"
      costMapGenerated
      costMapGenerating={false}
      costMapDirty={false}
      start={{ longitude: -122.1, latitude: 37.1 }}
      destination={{ longitude: -122.2, latitude: 37.2 }}
      selectionMode={null}
      route={null}
      alternatives={[]}
      selectedRouteId={null}
      requestedCount={3}
      isCalculating={false}
      status=""
      error=""
      onSelectionModeChange={vi.fn()}
      onStartClear={vi.fn()}
      onDestinationClear={vi.fn()}
      onCalculate={vi.fn()}
      onRequestedCountChange={vi.fn()}
      onRouteSelect={vi.fn()}
      onRouteClear={vi.fn()}
      {...overrides}
    />,
  );
}

describe("RoutingPanel", () => {
  it("explains map selection and toggles the requested selection mode", () => {
    const onSelectionModeChange = vi.fn();
    renderPanel({ onSelectionModeChange });

    fireEvent.click(screen.getByRole("button", { name: "Select start point" }));

    expect(onSelectionModeChange).toHaveBeenCalledWith("start");
    expect(screen.getByText(/Select a point type, then click its location/)).toBeTruthy();
  });

  it("blocks routing until changed cost preferences have been generated", () => {
    renderPanel({ costMapDirty: true });

    expect(screen.getByText(/Update the cost map before routing/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Generate route alternatives" }).hasAttribute("disabled")).toBe(true);
  });

  it("shows route distance and cost and supports clearing the route", () => {
    const onRouteClear = vi.fn();
    renderPanel({ route, onRouteClear });

    expect(screen.getByText("Total distance: 2.345 km")).toBeTruthy();
    expect(screen.getByText("Accumulated cost: 678.90 cost·m")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear route" }));
    expect(onRouteClear).toHaveBeenCalledOnce();
  });

  it("shows route alternatives and selects the requested comparison", () => {
    const secondRoute: RouteResult = {
      ...route,
      route_id: "route-2",
      name: "Route 2",
      distance_m: 3000,
    };
    const onRouteSelect = vi.fn();
    renderPanel({
      route,
      alternatives: [route, secondRoute],
      selectedRouteId: route.route_id,
      onRouteSelect,
    });

    fireEvent.click(screen.getByRole("button", { name: /Route 2/ }));

    expect(onRouteSelect).toHaveBeenCalledWith(secondRoute);
    expect(screen.getByText("Distance: 3.000 km")).toBeTruthy();
  });
});
