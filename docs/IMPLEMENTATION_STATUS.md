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
- Added cost-map status, generation, preview and inspection APIs and updated README/architecture documentation. No Phase 5 routing or later-phase functionality was started.

## Tests and Platform Coverage

- Backend: 29 pytest tests passed on Linux with Python 3.14, including synthetic DEM-only, partial/misaligned WorldCover, NoData, missing-source, vector-factor, weight-update, factor-disable, inspection and validation cases. The project environment specifies Python 3.12; Python 3.12 and Windows were not manually tested here.
- Frontend: 13 Vitest tests passed, TypeScript compilation passed, and the Vite production build completed with Node.js 22. The build reports a large JavaScript chunk warning (about 1.35 MB uncompressed).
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