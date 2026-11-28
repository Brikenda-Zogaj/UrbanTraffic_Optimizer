# Urban Traffic Optimizer

Phase 1 prepares a directed, weighted road network for the Prishtina, Kosovo case study. The model is built with OpenStreetMap, OSMnx and NetworkX. See the [Phase 1 methodology](docs/phase_1.md) for the data decisions, checks, and current verification status.

## Setup and tests

Use Python 3.12 from the repository root.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Acquire, prepare and report the network

```sh
python road_network.py --inspect
```

This command downloads the candidate OpenStreetMap drivable network from `https://overpass-api.de/api` and caches the unsimplified graph locally. Both final polygons and the teaching-area endpoints are in the [study areas file](data/study_areas.geojson). They were selected from the November 26, 2026 download.

Build the local graphs, generate the report, and run the complete test suite.

```sh
python road_network.py
python report_network.py
python -m unittest discover -s tests -v
```

The first command saves the city and teaching graphs in `data/prishtina.graphml` and `data/teaching_area.graphml`. The second verifies those files and writes [network statistics](docs/network_statistics.json) and three 300 dpi PNGs in [docs/figures](docs/figures/). The integration tests use the local GraphML and original candidate cache. Rerun the report offline from the saved graphs. If you change either final polygon, use `python road_network.py --rebuild` to rebuild from the local candidate. Use `python road_network.py --refresh` to explicitly download a new snapshot and rebuild. New OSM edits can affect the teaching graph, so recheck both endpoints and routes after a refresh. Local GraphML and the candidate cache are ignored by Git.

In a restricted cloud environment, allow HTTPS access to `overpass-api.de` for the acquisition step. OpenStreetMap data is credited to [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

## Run the interactive application locally

The backend needs the saved `data/prishtina.graphml` from Phase 1 and the supplied study boundary and scenario files in `data/`. The server loads the local graph and capacities at startup.

### Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app run
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

Open `http://127.0.0.1:5000/` in a browser. The application serves the saved road geometries and local Leaflet assets, so the maps work without external tiles or a CDN.

1. Select **Low**, **Moderate**, or **High** to load the corresponding simulated demand. Add a vehicle group or edit existing inputs to make a **Custom** scenario.
2. For a custom origin or destination, select its button and click a map. Enter a positive demand in vehicles per hour for each group.
3. Click **Optimize Traffic**. Map selections snap to the nearest valid network node when the request runs.
4. Use **Before**, **After**, or **Compare** to inspect the results. Select a road for flow, capacity, and travel times by direction. **Reset** restores the low-demand inputs and clears the results.

See the [Phase 6 frontend guide](docs/phase_6.md) for screenshots and display conventions and the [Phase 5 API guide](docs/phase_5.md) for request examples and validation. Run `python -m unittest discover -s tests -v` with the same virtual environment to verify the network, optimization, and API.
