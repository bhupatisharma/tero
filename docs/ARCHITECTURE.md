# Architecture

## Overview

The application is split into independently runnable frontend and backend projects. The React client owns the interface, map interactions, and API requests. FastAPI owns DEM validation, metadata extraction, coordinate transformations, hillshade generation, optional geographical data retrieval, raster cost-map generation, CRS-aware A* routing, Phase 6 constraints, and heuristic Phase 7 route alternatives.

## Frontend

- `frontend/src/App.tsx`: application state, header, and workspace composition.
- `frontend/src/components/Map/`: MapLibre map lifecycle, controls, map events, marker, and resize observation.
- `frontend/src/components/Sidebar/`: map readouts, DEM upload/metadata panel, cost configuration, and route selection/results.
- `frontend/src/components/LayerManager/`: base-map, DEM, support-layer and cost-layer visibility.
- `frontend/src/components/StatusPanel/`: frontend, backend, and map status.
- `frontend/src/services/`: backend URL validation, health checks, DEM upload/removal, supporting-layer, cost-map and routing requests.
- `frontend/src/hooks/`: periodic health-check state.
- `frontend/src/types/`: shared frontend API and geographic value shapes.

Vite reads `VITE_API_BASE_URL` and `VITE_MAP_STYLE_URL` from frontend environment files. Invalid backend configuration is surfaced in the backend status; invalid map configuration is displayed over the map area. If no map style variable is supplied, the app uses the documented public demo style.

## Backend

- `backend/app/main.py`: FastAPI application, CORS configuration, and root API information.
- `backend/app/api/router.py`: `/api` route aggregation.
- `backend/app/api/routes/`: focused health and DEM route modules.
- `backend/app/services/dem_processing.py`: Rasterio/PyProj processing, statistics, hillshade, and preview creation.
- `backend/app/services/cost_map.py`: factor availability, DEM-grid alignment, normalized factor generation, cached weighted composition, and inspection.
- `backend/app/services/routing.py`: CRS-aware point validation, raster metric preparation, eight-neighbour A*, and geographic route output.
- `backend/app/services/routing_acceleration.py`: Numba-compiled indexed-heap A* search.
- `backend/app/models.py`: Pydantic response models, including DEM metadata.
- `backend/tests/`: endpoint behavior tests.

`GET /api/health` returns backend status, application name, and API version. `GET /` returns API information. DEM originals and generated files are stored under `DEM_STORAGE_DIR` (default `backend/data/dems`); `DEM_MAX_UPLOAD_SIZE_MB` configures the streamed upload limit (default 512). CORS defaults to the local Vite origins and can be overridden with comma-separated `CORS_ORIGINS` values.

### DEM Processing

`POST /api/dem/upload` streams an allowed `.tif`/`.tiff` file to a generated per-DEM directory. Rasterio must successfully open it, and Phase 2 accepts a single real-numeric band rather than interpreting multiband or palette data as elevation. Statistics are accumulated in fixed-size windows with masked and non-finite pixels excluded. The original file is never rewritten.

PyProj identifies the source CRS and transforms a densified raster perimeter from the actual affine transform (including rotation/shear) to WGS84. Responses keep original-CRS bounds separate from WGS84 bounds and footprint. If CRS or usable geotransform is absent, metadata is returned with a warning and no geographic footprint or map preview is produced.

The processing service creates a single-band, georeferenced hillshade GeoTIFF using elevation gradients transformed through the full affine geotransform, horizontal CRS units, elevation unit tags when present, and default 315-degree azimuth / 45-degree altitude. It writes in windows and masks NoData edges. A separate DEM and hillshade PNG preview is reprojected to WGS84 and capped at 1024 pixels on its longest side; the original and full-resolution hillshade remain on disk. The preview endpoints serve these bounded images, not raw raster arrays.

MapLibre adds the previews as independent image sources over the WGS84 bounds and draws the transformed footprint as a line. Uploading a located DEM fits the map to its extent. DEM and hillshade visibility are separate, hillshade opacity is adjustable, and base-map visibility changes only the basemap style layers. The map layer UI never assigns a location to an unreferenced dataset.

DEM API: `POST /api/dem/upload`, `GET /api/dem/{dem_id}`, `GET /api/dem/{dem_id}/preview?layer=dem|hillshade`, `GET /api/dem/{dem_id}/hillshade`, and `DELETE /api/dem/{dem_id}`. Responses use Pydantic models; file responses expose generated raster/image content without exposing server paths.

### Supporting Data Retrieval

Sentinel-2 STAC search considers up to 100 candidates from the recent two-year interval and keeps the best-overlapping, lowest-cloud scene for each MGRS tile intersecting the DEM. B04, B08 and SCL are reprojected only into each selected scene's DEM-grid window; valid NDVI is combined in fixed-size windows through a temporary on-disk stack. This avoids repeating full-raster warps for every overlapping acquisition.

OpenStreetMap queries use 0.5-degree WGS84 tiles and try alternate public Overpass endpoints. `TERO_OVERPASS_ENDPOINTS` can override the default comma-separated endpoint list. A provider failure disables that endpoint for the current layer fetch; incomplete tiled results are reported as failed rather than cached as complete coverage. Empty tiles are allowed. Public service availability, rate limits, Sentinel imagery coverage and cloud conditions remain external constraints and are not guaranteed for every global DEM.

### Phase 4 Cost Map

The uploaded DEM is the analysis-grid authority: its CRS, affine transform, dimensions and resolution are retained. The source DEM and Phase 3 data are never overwritten. Factor GeoTIFFs, aligned raster inputs needed for class-cost updates, configuration, and bounded map previews are kept in a separate per-DEM `cost-map/` directory.

Availability is determined from the actual source files, georeferencing, usable features and overlap with the DEM, not merely from provider status. Slope is derived from DEM elevation and horizontal units. ESA WorldCover is aligned using nearest-neighbour resampling and translated through editable class penalties; NDVI uses bilinear alignment and a 0–1 transformation. Road features produce a distance cost that rises linearly from 0 on the road to 1 at 1 km. Mapped water-body and river pixels have cost 1 and other cells cost 0 for those factors; these are soft costs, not barriers. WorldCover is not used as a vegetation-density substitute.

Each factor is stored as a normalized float raster (0 = lower cost, 1 = higher cost). The combined value is `Σ(factor_cost × factor_weight) / Σ(valid_factor_weights)` per cell. Thus weights are normalized over enabled factors with valid data at each cell; missing support coverage is excluded rather than interpreted as zero. DEM NoData and cells without any enabled valid factor remain NoData. Raster calculations iterate fixed-size windows, and only bounded colorized previews are served to MapLibre. Weight-only updates reuse generated factors and rewrite only the combined raster and preview.

The sidebar exposes availability/source explanations, factor enable controls, 0–100 weights, editable 0–1 WorldCover class costs, reset-to-defaults and generate/update actions. The map can display the combined cost or individual generated factors; clicking the map queries per-factor and combined values.

Cost-map API:

- `GET /api/dem/{dem_id}/cost-map` reports availability, preferences and generated factors.
- `POST /api/dem/{dem_id}/cost-map` validates the preference object and generates or updates the weighted map.
- `GET /api/dem/{dem_id}/cost-map/preview?layer=combined|slope|landcover|roads|water_bodies|rivers|vegetation` serves bounded PNG overlays.
- `GET /api/dem/{dem_id}/cost-map/inspect?longitude=...&latitude=...` returns normalized factor values, using `null` for missing values.

### Phase 5 A* Routing

The routing panel selects independent start and destination coordinates on the existing MapLibre map. The backend transforms WGS84 points into the actual `combined.tif` CRS, uses that raster's affine transform to find cells, and rejects points outside coverage or in NoData/invalid cells; points are never snapped to another cell. The selected cost preferences must match the generated cost map before routing is enabled.

`POST /api/dem/{dem_id}/route` receives `start` and `destination` objects with longitude/latitude values. It verifies that the generated combined raster is current and aligned with the uploaded DEM, then calculates an eight-neighbour least-cost path. Each edge costs `distance × average(endpoint cell costs)`. Distances use the affine cell geometry and projected CRS unit conversions, or geodesic distance for geographic CRSs. NoData and values outside the normalized 0–1 cost range are inaccessible; diagonal moves require both adjacent orthogonal cells to be traversable. The admissible heuristic is the raster's minimum valid cost multiplied by direct distance to the goal; it becomes zero only when the raster minimum is zero. For north-up geographic rasters and projected rasters, a Numba-compiled A* implementation uses an indexed priority queue and dense typed score/parent arrays. Geographic rasters with rotation or shear use the Python fallback and bounded LRU raster reads.

The response contains a WGS84 GeoJSON `LineString`, distance in metres, accumulated distance-weighted cost, and calculation status. MapLibre displays the route with distinct start/destination markers. The sidebar reports route metrics and explains missing cost maps, invalid points, and unreachable destinations. Cost-map generation and route calculation share the per-DEM lock, so routing waits for an active update and then uses the latest valid combined raster.

### Phase 6 Geographical Constraints

Each uploaded DEM owns a `constraints.json` file containing named WGS84 Polygon or MultiPolygon constraints. Circular constraints are stored as a centre/radius plus a polygon approximation. The frontend supports polygon/circle drawing, import, selection, editing, toggling and deletion; the backend validates GeoJSON geometry and optional CRS metadata and transforms imported geometry to WGS84.

Before A* calculation, enabled constraints are transformed from WGS84 into the combined raster CRS and rasterized with the DEM affine transform. Hard constraints produce separate inaccessible masks; soft constraints produce a maximum-penalty overlay whose values are added to the original cell costs only in memory. The combined cost raster and uploaded DEM remain unchanged. Rasterized soft penalties are also included in the accelerated and fallback A* cost arrays. Start/destination validation checks hard masks first and reports the conflicting constraint name.

Constraint mutations invalidate the displayed frontend route state, and subsequent route requests always reload the constraint file and rebuild temporary routing masks.

### Phase 7 Alternative Routes

`POST /api/dem/{dem_id}/routes/alternatives` accepts the Phase 5 start/destination points and an optional requested count from 1 to 5 (default 3). The initial path uses the unmodified cost surface and current enabled constraints. Each subsequent A* run adds a fixed temporary penalty to cells used by earlier routes, retaining hard barriers and existing soft-constraint penalties. Route paths are rejected when their shared grid-cell ratio with an accepted route meets the 0.82 similarity threshold. This is a diversity heuristic, not a mathematically optimal K-shortest-path algorithm; it returns fewer than requested when no additional distinct route is found.

The original `combined.tif` is only read. Temporary route penalties exist in memory for the request. Each candidate response includes geographical distance, accumulated distance-weighted route cost, slope/elevation summary values derived from the route cells, and vegetation/environmental summaries only when corresponding rasters have valid samples. Missing values are `null`. The frontend lists route comparisons, makes the selected alternative prominent, and synchronizes map clicks and comparison-panel selection.

## Map Integration

MapLibre GL JS renders a configurable style URL in the main workspace. The style supplies map sources and attribution; MapLibre supplies navigation controls, mouse/touch interaction, and map events. Clicks place a coordinate marker and update the sidebar readout; when a route selection mode is active, the click also sets or moves the corresponding start or destination marker. Route geometry is added as a GeoJSON source and line layer. A `ResizeObserver` calls `map.resize()` when the map container changes dimensions.

The default style is OpenFreeMap Liberty (`https://tiles.openfreemap.org/styles/liberty`), an OpenStreetMap-derived vector basemap with roads, waterways, settlements, boundaries, and labels. It requires no API key. The style provides attribution, which MapLibre's attribution control displays automatically (© OpenMapTiles and OpenStreetMap contributors). Review [OpenFreeMap's terms](https://openfreemap.org/tos/); the public service currently offers no SLA. `VITE_MAP_STYLE_URL` keeps the style configurable without changing map behavior.

## Communication

The frontend health service sends `GET {VITE_API_BASE_URL}/api/health`, validates the response shape, reports network and HTTP errors, and repeats the check every 15 seconds. DEM uploads use a cancellable multipart request with upload progress; the backend performs processing without blocking the frontend. The backend allows the local Vite origin by default. Frontend and backend can be started and tested independently.