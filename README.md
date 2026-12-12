# TERO

A GIS workspace with a React and TypeScript frontend, an interactive MapLibre 2D map, GeoTIFF DEM inspection, computed hillshade, and a FastAPI backend.

## Technology

- Frontend: React 19, TypeScript, Vite, MapLibre GL JS
- Backend: Python 3.12, FastAPI, Pydantic, Rasterio, PyProj, NumPy, Pillow, Uvicorn, GeoPandas, OSMnx, Planetary Computer STAC
- Tests: Vitest and pytest

Frontend and backend dependencies are managed separately in `frontend/package.json` and `backend/requirements.txt`.

## Prerequisites

- Node.js 22 LTS and npm
- Python 3.12
- Conda with conda-forge is recommended for the backend geospatial stack.

## Configure

Copy the frontend environment example to `frontend/.env.local`.

On Linux:

```sh
cp frontend/.env.example frontend/.env.local
```

On Windows PowerShell:

```powershell
Copy-Item frontend/.env.example frontend/.env.local
```

Set `VITE_API_BASE_URL` to the FastAPI origin and `VITE_MAP_STYLE_URL` to a MapLibre style JSON URL. The example uses `http://127.0.0.1:8000` and OpenFreeMap's Liberty style. The backend's optional `CORS_ORIGINS` variable is a comma-separated list of allowed frontend origins; its defaults include the local Vite origin on port 5173.

The default style uses [OpenFreeMap Liberty](https://tiles.openfreemap.org/styles/liberty), a detailed OpenStreetMap-derived vector basemap that requires no API key. MapLibre displays the style's required attribution, including © OpenMapTiles and OpenStreetMap contributors. Review the [OpenFreeMap terms](https://openfreemap.org/tos/) before deployment; its public service currently has no SLA. Use `VITE_MAP_STYLE_URL` to select another compatible style when needed.

## Start the Backend

Recommended geospatial environment, from the repository root:

```sh
conda env create -f backend/environment.yml
conda activate terrain-gis
```

The environment uses conda-forge for Rasterio, PyProj, and their GDAL dependencies. Alternatively, use the Python virtual-environment steps below; `backend/requirements.txt` lists the matching PyPI dependencies.

Create and activate a virtual environment from the repository root.

Linux:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

Start the API from the repository root:

```sh
python -m uvicorn app.main:app --app-dir backend --reload
```

The API is available at `http://127.0.0.1:8000`. Check `http://127.0.0.1:8000/api/health` or open the interactive API docs at `http://127.0.0.1:8000/docs`.

DEM uploads accept single-band `.tif` and `.tiff` rasters that Rasterio can open. The API validates the raster contents, extracts CRS and elevation statistics, stores the original, creates a georeferenced hillshade, and serves downsampled map previews. Uploads are limited to 512 MB by default. Configure `DEM_MAX_UPLOAD_SIZE_MB` to change the limit and `DEM_STORAGE_DIR` to change the local storage directory. The default storage directory is `backend/data/dems`, resolved relative to the backend package so it works from either the repository root or `backend/`. The frontend remembers the active DEM ID in browser storage and restores it on reload while the backend still has that DEM.

The DEM endpoints are `POST /api/dem/upload`, `GET /api/dem/{dem_id}`, `GET /api/dem/{dem_id}/preview?layer=dem|hillshade`, `GET /api/dem/{dem_id}/hillshade`, and `DELETE /api/dem/{dem_id}`. A raster with missing CRS or geotransform is retained with a warning but is not placed on the map.

## Start the Frontend

In a second terminal:

```sh
cd frontend
npm install
npm run dev
```

Open the Vite URL shown in the terminal (by default `http://127.0.0.1:5173`). The app checks the API on launch and every 15 seconds. The map supports mouse drag panning, wheel/touch zoom, navigation controls, and click-to-select coordinates. Use the sidebar to upload a DEM, inspect its metadata, toggle its footprint/elevation preview and hillshade, and adjust hillshade opacity.

## Phase 3: Automatic geographical data

After a georeferenced DEM upload succeeds, TERO automatically starts independent background fetches for:

- **Vegetation (NDVI)** - Sentinel-2 L2A B04/B08 imagery and SCL cloud masking from Microsoft Planetary Computer STAC.
- **Land cover** - ESA WorldCover categorical classes from Microsoft Planetary Computer.
- **Rivers** - OpenStreetMap waterways queried and clipped with OSMnx.
- **Water bodies** - OpenStreetMap water and wetland features queried separately with OSMnx.
- **Roads** - OpenStreetMap highway features queried and clipped with OSMnx.

The complete transformed DEM footprint, not only its corners or centre, is used for provider queries. The backend stores validated outputs under `backend/data/dems/{dem_id}/fetched/`, including GeoTIFF rasters, GeoJSON vector data, preview images and provenance metadata. Vector features are clipped to the DEM footprint and raster outputs use the DEM CRS and alignment.

Supporting layer status is available from `GET /api/dem/{dem_id}/layers`. Individual providers can be refreshed with `POST /api/dem/{dem_id}/layers/{layer}/refresh`. Downloadable outputs are served by `GET /api/dem/{dem_id}/layers/{layer}/file`; raster previews are at `GET /api/dem/{dem_id}/layers/{layer}/preview`.

Install the additional backend dependencies with:

```sh
python -m pip install -r backend/requirements.txt
```

Provider failures are isolated and shown in the TERO layer manager. Sentinel-2 searches inspect up to 100 candidates and select the best-overlapping, lowest-cloud scene per intersecting MGRS tile; each scene is reprojected only over its overlap with the DEM, and the NDVI median is assembled in blocks through a temporary on-disk stack. OSMnx requests split large footprints into 0.5-degree tiles and try alternate public Overpass endpoints. Set `TERO_OVERPASS_ENDPOINTS` to a comma-separated list of alternative Overpass API base URLs if the defaults are unavailable. A layer is not published if any tile query fails, and interrupted fetches are recovered as failed instead of remaining in `processing`. Sentinel-2 coverage/cloud conditions and public Overpass availability vary by location and time, so worldwide data availability cannot be guaranteed.

## Phase 4: Raster cost map

After uploading a georeferenced DEM, open **Cost model** in the sidebar. Slope is available directly from the DEM; land-cover, road, water-body, river and vegetation factors are enabled only when their actual Phase 3 files are valid. Missing, empty or invalid sources are disabled with a reason; the model does not fabricate replacement layers or treat WorldCover as vegetation density.

The DEM CRS, affine transform and resolution define the analysis grid. Continuous rasters are warped with bilinear resampling, categorical WorldCover with nearest-neighbour resampling, and vector features are rasterized on that grid. Generated factor GeoTIFFs are stored separately under each DEM's `cost-map/` directory, while bounded PNG previews are used by MapLibre. Changing weights recomputes only the combined raster. WorldCover classes can also be assigned individual normalized costs in the panel.

Every factor cost is normalized to 0–1, with larger values representing greater traversal cost. The combined value at each cell is the weighted mean of enabled factors with valid data there; unavailable or NoData factor values are omitted and the remaining weights are renormalized. DEM NoData remains NoData. Roads add a soft proximity cost that increases with distance (capped at 1 km); mapped river and water pixels add a soft cost, not an absolute barrier.

Cost preferences are submitted to `POST /api/dem/{dem_id}/cost-map` as `factors` (an `enabled` flag and a 0–100 `weight` for every factor) and optional `landcover_class_costs` (ESA class values mapped to 0–1 costs). `GET /api/dem/{dem_id}/cost-map` reports availability, provenance and generated factors. Preview images are available from `GET /api/dem/{dem_id}/cost-map/preview?layer=combined|slope|landcover|roads|water_bodies|rivers|vegetation`; click-to-inspect uses `GET /api/dem/{dem_id}/cost-map/inspect?longitude=...&latitude=...`.

Cost-map factors and preferences are cached per uploaded DEM ID under `backend/data/dems/{dem_id}/cost-map/`. Changing weights reuses those generated factors; uploading the same file again creates a new DEM ID and does not reuse the previous upload's cache. The current sidebar does not restore an active DEM after a browser reload, although its files remain on disk until removed. Replacing or removing the active DEM requests deletion of its stored files.

## Phase 5: Start/destination selection and A* routing

Generate or update the combined cost map after changing factor weights, then use **Least-cost route** in the sidebar. Choose **Select start point** or **Select destination** and click the map; selecting a mode again lets you move that marker. Start and destination coordinates are shown separately, and either point can be cleared and selected again.

Routing uses `POST /api/dem/{dem_id}/route` and the current Phase 4 `combined.tif`; it does not use a straight line or an external routing service. The backend transforms the map coordinates into the raster's actual CRS, rejects points outside raster coverage or in NoData/inaccessible cells, and runs an optimal eight-directional grid search. Edge cost is movement distance multiplied by the average cost of its two cells. Projected raster units are converted to metres; geographic rasters use ellipsoidal geodesic distances. Diagonal corner-cutting is blocked. Route length, accumulated cost, and a WGS84 GeoJSON line are returned and drawn on the map.

Costs are soft normalized values from 0 to 1; cells with NoData or values outside that range are impassable. The route distance follows raster cell centres, so the displayed line can end within the selected start/destination cells rather than exactly at the clicked pixel location. A* uses the raster's minimum valid cost times direct geographic distance as its admissible heuristic; when that minimum is zero, it safely falls back to a zero heuristic. The grid search is JIT-compiled with Numba to keep large rasters practical without sacrificing optimality.

## Phase 6: Geographical constraints

Open **Geographical constraints** in the sidebar to draw polygon or circular areas on the existing map. Polygon areas are finished after at least three map clicks; circular areas use a selected centre and editable radius. Each constraint has a name, hard or soft type, enable toggle, penalty for soft areas, edit/delete controls and map selection highlighting.

Polygon constraints can be redrawn to move or resize them. Circular constraints can be moved by editing their longitude and latitude and resized by editing their radius. GeoJSON files can be imported as `Polygon`, `MultiPolygon`, `Feature`, or `FeatureCollection`; other geometry types and invalid or self-intersecting polygons are rejected. GeoJSON can be WGS84 or include a supported CRS name that is transformed to WGS84 before storage.

Routing reads enabled constraints from the DEM-specific constraint layer. Hard areas are rasterized as inaccessible temporary cells, while soft areas add their configured normalized penalty to intersecting routing cells. The original Phase 4 `combined.tif` is never rewritten. Start and destination points inside an enabled hard constraint are rejected with the constraint name. Creating, editing, disabling, enabling or deleting a constraint clears the displayed route until it is recalculated.

## Phase 7: Alternative routes

In **Least-cost route**, choose how many alternatives to request (1–5, default 3), select a start and destination, then click **Generate route alternatives**. The first route uses the regular Phase 4 cost surface and Phase 6 constraints. Later A* passes add a temporary penalty to previously used cells; routes that are identical or share at least 82% of the shorter route's cells are filtered. This is a practical diversity heuristic, not a mathematically optimal K-shortest-path guarantee. If fewer distinct paths are available, the comparison panel reports the smaller set.

The comparison panel shows geographical distance separately from accumulated routing cost, plus available average/maximum slope, elevation range and gain/loss, NDVI and environmental cost summaries. Missing raster-derived measurements are shown as unavailable. Select a route in the panel or click it on the map; the selected path is highlighted, and changing points, cost-map settings or constraints clears the old alternatives.

## Checks

Frontend, from `frontend/`:

```sh
npm ci
npm test
npm run check
npm run build
```

Backend, from the repository root after installing its requirements:

```sh
python -m pytest backend/tests
```

GitHub Actions runs frontend and backend checks on Ubuntu and Windows. Windows is configured in CI; it has not been manually verified as part of this implementation.

## Scope

Phases 1–7 provide the map workspace, DEM ingestion and previews, optional geographical data, a dynamic weighted cost surface, geographical constraints, single-route A* planning, and heuristic alternative routes. 3D visualization, detailed route statistics, multi-band DEM interpretation, and project management/export remain out of scope. See [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) for completed work and limitations.