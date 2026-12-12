import { afterEach, describe, expect, it, vi } from "vitest";
import {
  API_BASE_URL,
  calculateRoute,
  calculateRouteAlternatives,
  fetchDem,
  fetchHealth,
} from "./api";

const healthPayload = {
  status: "ok",
  application: "Terrain-Aware Route Planning and GIS Analysis System",
  api_version: "1.0.0",
};

afterEach(() => vi.unstubAllGlobals());

describe("fetchHealth", () => {
  it("returns the structured backend health response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify(healthPayload), { status: 200 }),
    ));

    await expect(fetchHealth(new AbortController().signal)).resolves.toEqual(healthPayload);
    expect(fetch).toHaveBeenCalledWith(`${API_BASE_URL}/api/health`, expect.objectContaining({
      headers: { Accept: "application/json" },
    }));
  });

  describe("calculateRoute", () => {
    it("sends selected geographic points and validates the returned route", async () => {
      const payload = {
        geometry: { type: "LineString", coordinates: [[-122, 37], [-122.1, 37.1]] },
        distance_m: 1234,
        accumulated_cost: 456,
        calculation_status: "success",
      };
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
        new Response(JSON.stringify(payload), { status: 200 }),
      ));

      await expect(calculateRoute(
        "dem-id",
        { longitude: -122, latitude: 37 },
        { longitude: -122.1, latitude: 37.1 },
      )).resolves.toEqual(payload);
      expect(fetch).toHaveBeenCalledWith(
        `${API_BASE_URL}/api/dem/dem-id/route`,
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            start: { longitude: -122, latitude: 37 },
            destination: { longitude: -122.1, latitude: 37.1 },
          }),
        }),
      );
    });

    it("surfaces backend route validation errors", async () => {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "The start point is outside coverage." }), { status: 422 }),
      ));

      await expect(calculateRoute(
        "dem-id",
        { longitude: 0, latitude: 0 },
        { longitude: 1, latitude: 1 },
      )).rejects.toThrow("The start point is outside coverage.");
    });

    it("requests and validates multiple route alternatives", async () => {
      const route = {
        route_id: "route-1",
        name: "Route 1",
        geometry: { type: "LineString", coordinates: [[-122, 37], [-122.1, 37.1]] },
        distance_m: 1234,
        accumulated_cost: 456,
        calculation_status: "success",
      };
      const payload = {
        routes: [route],
        requested_count: 2,
        returned_count: 1,
        message: "Only one route found.",
      };
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
        new Response(JSON.stringify(payload), { status: 200 }),
      ));

      await expect(calculateRouteAlternatives(
        "dem-id",
        { longitude: -122, latitude: 37 },
        { longitude: -122.1, latitude: 37.1 },
        2,
      )).resolves.toEqual(payload);
      expect(fetch).toHaveBeenCalledWith(
        `${API_BASE_URL}/api/dem/dem-id/routes/alternatives`,
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            start: { longitude: -122, latitude: 37 },
            destination: { longitude: -122.1, latitude: 37.1 },
            requested_count: 2,
          }),
        }),
      );
    });
  });

  describe("fetchDem", () => {
    it("restores and validates saved DEM metadata", async () => {
      const dem = {
        dem_id: "dem-id",
        file_name: "terrain.tif",
        width: 10,
        height: 20,
        elevation: {},
      };
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
        new Response(JSON.stringify(dem), { status: 200 }),
      ));

      await expect(fetchDem("dem-id")).resolves.toEqual(dem);
      expect(fetch).toHaveBeenCalledWith(
        `${API_BASE_URL}/api/dem/dem-id`,
        { headers: { Accept: "application/json" } },
      );
    });

    it("surfaces errors when the saved DEM is not available", async () => {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "DEM not found." }), { status: 404 }),
      ));

      await expect(fetchDem("missing-id")).rejects.toThrow("DEM not found.");
    });
  });

  it("reports an unsuccessful API response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 503 })));

    await expect(fetchHealth(new AbortController().signal)).rejects.toThrow("HTTP 503");
  });

  it("rejects malformed health payloads", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), { status: 200 }),
    ));

    await expect(fetchHealth(new AbortController().signal)).rejects.toThrow("invalid health response");
  });
});