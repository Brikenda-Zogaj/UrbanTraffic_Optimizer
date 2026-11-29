# Urban Traffic Optimizer

A Flask and Leaflet application for comparing initial and system-optimal traffic assignments on the OpenStreetMap road network of Prishtina, Kosovo. It uses Dijkstra, a BPR travel-time model, and Frank–Wolfe. Demand is simulated, capacities and travel times are estimated, and results describe a static one-hour model.

[Final project report](docs/final_report.md) · [Desktop screenshot](docs/figures/phase_6_high_compare.png) · [Data provenance and license](data/README.md)

## Installation and launch

Use Python **3.12** and run the commands from the repository root. The repository includes the exact verified GraphML snapshot, the study boundary and the simulated scenarios. After installing dependencies, the app and tests can run offline.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

These commands use the virtual environment’s Python directly. If the environment is already active, `python` works in place of the full executable path.

### Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app run
```

Open `http://127.0.0.1:5000/` in your browser. To use a different port, append `--port 5058` to the Flask command and open that port instead. Press **Ctrl+C** in the server terminal to stop it.

If Flask reports a missing GraphML file, check that your checkout contains `data/prishtina.graphml`. The two processed graphs and the original candidate are listed in the [data inventory](data/README.md). If the candidate is available and you intentionally need to regenerate the processed copies, run `python road_network.py --rebuild` inside the virtual environment. A live refresh with `--refresh` downloads current OSM data and can produce different roads and results, so use a separate copy for experiments with a newer snapshot.

## Use the application

1. Choose **Low**, **Moderate**, or **High** to load the saved simulated demand. Edit or add a vehicle group to work with **Custom** demand.
2. To change an endpoint, click **Origin** or **Destination** and select a point on the map. Enter a positive demand in vehicles per hour. On optimization, the backend snaps the point to the nearest network node within 250 m.
3. Click **Optimize Traffic**. Use **Before**, **After**, or **Compare** to inspect the initial and optimized flow. Compare maps pan and zoom together.
4. Select a group or click its numbered map badge to see its routes and share of demand. Select a route row to highlight it on its map. **All Groups** restores the full results. Colors show total network utilization.
5. Select a road to inspect its directed flow, estimated capacity, utilization, and travel time. **Fit study area** restores the map extent. **Reset** restores the low scenario and clears the results.

## Tests and reproduction

In a second terminal or after stopping Flask, run the test suite from the project root.

| Platform | Test command |
| --- | --- |
| Windows PowerShell | `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` |
| Linux | `.venv/bin/python -m unittest discover -s tests -v` |

Run `python evaluate_project.py` using the same environment to repeat the six final experiments and write [the evaluation JSON](docs/final_evaluation.json). Solver times are measured again on each run. Saved geographic and traffic data are used as inputs.

To regenerate a phase’s results and figures with the saved graph, run the corresponding script using the environment’s Python.

| Command | Output |
| --- | --- |
| `python report_network.py` | Network statistics and teaching-area figures |
| `python report_dijkstra.py` | Shortest-path result and worked example |
| `python report_bpr.py` | Initial assignments and congestion figures |
| `python report_frank_wolfe.py` | Optimization histories and comparison figures |

## Thesis supporting material

| Topic | Documentation |
| --- | --- |
| Road network, study area and data checks | [Phase 1](docs/phase_1.md) |
| Directed shortest paths | [Phase 2](docs/phase_2.md) |
| Capacities, BPR and baseline scenarios | [Phase 3](docs/phase_3.md) |
| System-optimal Frank–Wolfe | [Phase 4](docs/phase_4.md) |
| Flask API and units | [Phase 5](docs/phase_5.md) |
| Interactive interface and browser screenshots | [Phase 6](docs/phase_6.md) |

Road geography is credited to [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and provided under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Leaflet is included with its [upstream license](static/vendor/leaflet/LICENSE).
