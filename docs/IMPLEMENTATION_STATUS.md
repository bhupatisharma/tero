# Implementation Status

## Phase 1 Completed

- React, TypeScript, and Vite frontend with separate frontend dependencies.
- FastAPI backend with separate Python requirements and modular API routes.
- Interactive MapLibre 2D map with navigation controls, pan/zoom, attribution, click marker, selected and cursor coordinates, and resize handling.
- Responsive sidebar with zoom readout, base-map visibility control, dataset empty state, and frontend/backend/map status.
- Configurable backend URL and map style, health polling, and visible configuration/request/map errors.
- Root and health API endpoints, local CORS configuration, endpoint tests, frontend API-service tests, and Ubuntu/Windows GitHub Actions checks.
- README, architecture notes, and this phase status document.

## Phase 2 Completed

- Cancellable, progress-aware `.tif`/`.tiff` upload, frontend extension/size checks, backend streamed size enforcement, and Rasterio content validation.
- Single-band numeric raster validation; unsupported multiband and color/palette rasters are rejected rather than interpreted as elevation.
- Pydantic metadata for source CRS/EPSG, original-CRS bounds, transformed WGS84 bounds and footprint, affine transform, resolution/units, dimensions, data type, NoData, and elevation statistics.
- Fixed-window statistics and hillshade generation; masked and non-finite pixels are excluded, and NoData margins are masked in the output.
- Preserved original GeoTIFF, separate georeferenced hillshade, and downsampled (1024-pixel maximum dimension) DEM/hillshade PNG map previews.
- Independent MapLibre DEM and hillshade layer controls, hillshade opacity, footprint display, and automatic extent zoom. Missing CRS/geotransform yields a warning and no arbitrary map placement.
- Metadata, preview, hillshade-download, and delete endpoints; local storage and upload size are configurable.
- Added conda-forge Python 3.12 environment definition and updated setup/architecture documentation.

## Phase 4 Completed

- Added file-based discovery and validation for DEM-derived slope and the optional Phase 3 ESA WorldCover, Sentinel-2 NDVI, OpenStreetMap roads, rivers and water-body datasets. Missing, invalid, empty or non-overlapping sources are unavailable with an explanation; the cost model does not depend on every provider succeeding.
- Created individual 0–1 factor GeoTIFFs on the DEM CRS, affine transform and resolution. Raster inputs are warped with nearest-neighbour for categorical WorldCover and bilinear for continuous NDVI; vectors are reprojected and rasterized. Processing runs in fixed-size windows, preserves NoData, and retains the uploaded/fetched source datasets unchanged.
- Added slope cost (linear to 60°), editable ESA WorldCover class costs, NDVI-based environmental cost, road-distance preference (0 on roads rising to 1 at 1 km), and soft river/water pixel costs. Road, river and water factors are not absolute barriers.
- Implemented the normalized weighted mean per cell. Factors without valid coverage are omitted and remaining weights are renormalized; DEM NoData and cells with no enabled valid factor remain NoData. Invalid weights and requests with no enabled available factor return clear validation errors.
- Cached factor rasters and aligned raster inputs separately from the combined raster. Weight-only updates reuse factor layers and recompute only the combined cost. Class-cost changes reuse aligned WorldCover instead of refetching source data.
- Added dynamic factor availability/source details, enable controls, weight sliders and numeric fields, per-class WorldCover preferences, reset-to-defaults, active-factor summary, and Generate/Update action.
- Added combined and individual factor visibility controls, low-to-high cost gradient/legend, bounded raster preview overlays, and click-to-inspect factor and combined values.
- Added cost-map status, generation, preview and inspection APIs and updated README/architecture documentation.

## Phase 5 Completed

- Added independent map selection modes for start and destination, distinct markers, coordinate readouts, marker move/clear controls, and visible map instructions.
- Added `POST /api/dem/{dem_id}/route`, which requires a current valid Phase 4 combined cost raster and waits on the same per-DEM lock used for cost-map updates. It verifies raster/DEM grid alignment and reads the combined raster itself, so successful Phase 4 weight changes affect subsequent routes.
- Implemented CRS/geotransform-aware coordinate-to-cell conversion and validation. Outside-coverage, NoData, and invalid-cost cells are rejected without snapping; both selected cells must be traversable.
- Implemented optimal eight-neighbour A* with indexed priority queue, G/F scores, parent reconstruction, diagonal corner blocking, edge cost `distance × average(cell costs)`, and an admissible heuristic based on the raster's minimum valid cost. The main search is JIT-compiled with Numba for practical performance on full-resolution rasters; a zero heuristic remains the safe fallback when valid costs can reach zero.
- Uses projected CRS axis-unit conversions or ellipsoidal geodesic cell-to-cell distances, returning a WGS84 GeoJSON line, distance in metres, accumulated cost, and calculation status.
- Added route rendering, distance/cost readouts, clear/recalculate actions, stale-preference gating, and visible feedback for invalid points, unavailable cost maps, and no-path cases.
- Added focused synthetic raster tests covering uniform grids, cost-vs-distance tradeoffs, inaccessible and NoData cells, diagonal movement/corner blocking, invalid points, unreachable routes, geographic conversion, raster updates, and the route API.
- Updated README and architecture guidance. No Phase 6–9 features were added.

## Phase 6 Completed

- Added per-DEM constraint storage and CRUD/import APIs using WGS84 GeoJSON geometry with CRS transformation support.
- Added sidebar polygon/circle creation, name/type/penalty editing, enable toggles, deletion, GeoJSON import and constraint selection.
- Added map polygon/circle visualization with hard, soft, selected and disabled styles plus a constraint legend.
- Integrated enabled hard and soft constraints into A* routing as a temporary raster-cost modification; the original combined cost GeoTIFF remains unchanged.
- Added hard-point validation and stale-route clearing after constraint mutations.
- Added synthetic constraint import/geometry and hard/soft routing tests.

## Phase 7 Completed

- Added `POST /api/dem/{dem_id}/routes/alternatives`, requesting 1–5 results (default 3) and reusing the existing A* engine for each candidate.
- Added cumulative, in-memory route-cell penalties and shared-cell similarity rejection. Hard masks and Phase 6 soft penalties remain applied; Phase 4 `combined.tif` is never modified.
- Added an explicit partial-results message for cases where fewer distinct routes are found; the initial path still reports the existing routing errors when no route exists.
- Added per-route distance, accumulated cost, path slope and elevation summaries; vegetation index and environmental cost are nullable and only populated when source rasters have valid samples.
- Added comparison selection and map route colors/highlighting, including selecting routes by clicking on the map. Route alternatives clear when either endpoint, the cost map, or constraints change.
- Documented that alternative generation is a heuristic and not mathematically optimal K-shortest routing.
- Added synthetic tests for route diversity, similarity filtering, hard-constraint preservation, available/unavailable statistics, endpoint output, fewer-than-requested routes and original-raster preservation.

## Supporting Data Fetch Improvements

- Sentinel-2 retrieval now evaluates up to 100 recent candidates and selects the best-overlapping, lowest-cloud scene per intersecting MGRS tile. B04/B08/SCL are warped only into each selected scene's DEM-grid window, and the on-disk NDVI stack is combined in fixed-size windows.
- OSM queries split the WGS84 footprint into bounded 0.5-degree tiles, fail over across configurable public Overpass endpoints, and fail the layer rather than publish incomplete coverage. Valid empty tiles remain distinct from provider errors.
- WorldCover's remote GDAL reads now have bounded HTTP timeouts/retries. Layer jobs left in `fetching` or `processing` for more than 30 minutes are surfaced as interrupted so they can be retried instead of remaining stuck indefinitely.
- The frontend persists the active DEM ID and restores its metadata after reload, provided the backend still has the DEM.
- Added provider tests for clearest-per-tile selection, partial scene windows, OSM endpoint failover and valid empty tiles. The earlier supporting-provider/routing set passed 30 tests; the latest focused stale-recovery/API run passed 18 tests.
- The default DEM storage path is now anchored to the backend package, so launching Uvicorn from the repository root or `backend/` resolves the same data directory. This fixed the shared app's DEM lookup returning 404.
- Live refresh of the shared `N34E075.tif` confirmed that the supplied Kumi and private.coffee endpoints returned HTTP 200 with an Overpass database socket error, while overpass-api.de timed out. Roads, rivers, and water bodies remain unavailable; no partial layer files were published. Public STAC/Overpass availability remains external and is not guaranteed at every location or time.
- Recovered the interrupted WorldCover job for the shared `N34E075.tif`; the land-cover raster is now available from the API and the map UI reports `AVAILABLE`.
- Live NDVI validation found 100 STAC candidates across four MGRS tiles. A one-scene-per-tile prototype took 6m12s and produced clear pixels for 8.6% of the DEM, versus 20.2% in the cached 12-scene raster. A two-scene concurrent experiment did not finish within 7m39s and emitted an intermittent Rasterio georeferencing warning, so concurrency was removed; the final coverage-aware selection still needs a fresh live benchmark. Microsoft COG delivery remains a limitation.

## Tests and Platform Coverage

- Backend: 60 pytest tests passed on Linux with Python 3.14, including synthetic alternative generation, diversity filtering, hard-constraint preservation, single-route handling, route statistics, API response, and original-raster preservation.
- The project environment specifies Python 3.12; Python 3.12 and Windows were not manually tested here.
- Frontend: 23 Vitest tests passed, TypeScript compilation passed, and the Vite production build completed with Node.js 24.15.0. The build reports a large JavaScript chunk warning (about 1.38 MB uncompressed).
- Phase 7 focused routing tests passed as part of the full backend suite; frontend comparison selection, API request, type check, and production build checks passed.
- Live smoke test: a synthetic 64 × 64 projected DEM uploaded successfully; cost-map generation and weight-only updates returned HTTP 200; disabling land cover removed it from the active factors; the combined preview returned PNG and point inspection returned a valid cost. ESA WorldCover and Sentinel-2 data became available during the run. OpenStreetMap water, road and river queries timed out; these unavailable sources did not prevent cost generation.

## Known Limitations

- Only one active DEM is managed by the current sidebar, and only single-band numeric elevation rasters are supported.
- DEM imagery is a grayscale preview capped at 1024 pixels on its longest side; full-resolution DEM and hillshade files remain available from the backend but are not served as map tiles.
- Cost and individual factor overlays also use bounded 1024-pixel previews; exact pixel inspection remains backed by full-resolution GeoTIFFs.
- Road costs depend on the coverage and geometry of the available OpenStreetMap extract; the 1 km distance ramp is a configurable-factor definition rather than a guarantee of road access.
- NDVI is mapped linearly from -1 to 1 into 0–1 environmental cost; land-cover class defaults are policy choices and are intentionally editable before generation.
- Hillshade vertical units are converted when a common feet unit tag is present; absent elevation-unit metadata is treated as metres. Geographic-CRS horizontal resolution uses a center-latitude approximation.
- Unreferenced or identity-transform rasters are retained with a warning but cannot produce a geographically placed preview or hillshade.
- Storage is local disk with no authentication, quota management, or automatic retention policy. Configure `DEM_STORAGE_DIR` for deployment.
- Antimeridian-crossing datasets and unusual CRS distortion may need a tile-based visualization path for exact global rendering.
- The default OpenFreeMap basemap is an external public service with no SLA; review its terms and attribution requirements before deployment.

## Remaining Work

- Run the Python 3.12 environment and Windows CI checks in their target environments.
- Consider tiled raster delivery and persistent upload lifecycle controls before supporting large multi-user deployments.