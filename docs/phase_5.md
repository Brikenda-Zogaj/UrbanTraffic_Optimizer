# Chapter 4.5 · Flask backend integration

## Purpose

Flask connects the traffic model to HTTP. Its route decorators associate each URL and HTTP method with a Python function. The API functions read and validate input when needed, call the existing computational model, and return JSON with the corresponding HTTP status. The frontend fetches road geometry once and uses the endpoint results to display traffic on the same directed edges before and after optimization.

## Startup and request processing

The `create_app()` function creates a Flask application and loads the saved Prishtina GraphML. The application prepares the road capacities, geographical data, and saved Phase 3 scenarios at startup. This uses local files, so the running server performs no OpenStreetMap download. Each optimization request uses its own assignment and history while sharing the cached graph and capacities.

For optimization, the server resolves the endpoints and validates each origin–destination pair before handing it to [Frank–Wolfe](../frank_wolfe.py). The solver uses [Dijkstra](../dijkstra.py) to assign the initial free-flow traffic and choose routes with marginal costs during the iterations. [BPR](../bpr.py) supplies ordinary travel times and marginal costs. The response reports aggregate directed-edge flows and their associated times, the objective values, and the convergence history.

## HTTP endpoints

| Method and route | Result |
| --- | --- |
| `GET /` | HTML application interface. |
| `GET /api/network` | GeoJSON for the Prishtina study road network, with bounds, the study area, and network statistics. |
| `GET /api/scenarios` | The saved simulated low, moderate, and high demand scenarios and their original OD pairs. |
| `POST /api/optimization` | Initial and optimized traffic for the supplied OD pairs, together with performance and convergence metrics. |

During Phase 5, the root route returned `{"status": "ok"}` as a health response. Phase 6 connected the HTML interface to that route and preserved the three API routes. [Frontend integration](phase_6.md)

### Network response

The top-level GeoJSON object is a `FeatureCollection`. The `bbox` order is west, south, east, north. The `study_area` contains the polygon used to validate coordinates, and `statistics` reports counts, directed length, and connectivity. Each feature is a directed road segment whose `LineString` positions are `[longitude, latitude]` in degrees. Its stable `edge_id` has the form `u:v:key`. A different key distinguishes parallel edges between the same nodes. Reversing the travel direction reverses the order of `u` and `v`.

An example feature from the saved network follows. Its name is unavailable in OpenStreetMap.

```json
{
  "type": "Feature",
  "id": "2254738576:2254738579:0",
  "geometry": {
    "type": "LineString",
    "coordinates": [[21.1267422, 42.6415455], [21.1280614, 42.6415988]]
  },
  "properties": {
    "edge_id": "2254738576:2254738579:0",
    "u": 2254738576,
    "v": 2254738579,
    "key": 0,
    "name": null,
    "highway": "residential",
    "length_m": 108.06758721084903,
    "free_flow_time_s": 12.968110465301883,
    "capacity_veh_per_hour": 665.0
  }
}
```

### Scenario response

The scenario response labels the demand as simulated and gives the one-hour modeling period. The `scenarios` list preserves the five OD pairs in each Phase 3 scenario. The total demands are 700, 1,400, and 2,800 vehicles per hour. The following excerpt shows the first OD pair in the low scenario. The optimization request accepts the scenario's complete `od_pairs` array. [Phase 3 scenario inputs](../data/phase_3_demands.json)

```json
{
  "demand_type": "simulated",
  "period_hours": 1,
  "scenarios": [
    {
      "name": "low",
      "total_demand_veh_per_hour": 700,
      "od_pairs": [
        {
          "origin": {"node_id": 2253173887},
          "destination": {"node_id": 29675458},
          "demand_veh_per_hour": 160,
          "description": "Lidhja e Pejës / Dervish Collaku to Agim Ramadani / Tringë Smajli"
        }
      ]
    }
  ]
}
```

### Optimization request and response

Send `Content-Type: application/json`. Include one or more OD pairs. Each endpoint can contain an existing node ID or a longitude and latitude for map selection. This request illustrates both forms.

```json
{
  "od_pairs": [
    {
      "origin": {"longitude": 21.1267422, "latitude": 42.6415455},
      "destination": {"node_id": 2254738579},
      "demand_veh_per_hour": 100
    }
  ]
}
```

Each resolved endpoint includes `node_id`, `longitude`, `latitude`, and `snap_distance_m`. A node ID request has a snap distance of zero. Match every result in `edges` to `GET /api/network` using `edge_id`. The optimization response includes every directed edge, including edges with zero assigned flow. Geometry is provided by the network endpoint.

`group_routes` adds the initial and final path allocations in request order. Each entry has a one-based `group`, its `demand_veh_per_hour`, and the arrays `initial_routes` and `optimized_routes`. Each route contains ordered `edge_ids`, `flow_veh_per_hour`, and `demand_percentage`. The percentage is relative to that group's demand. The existing `edges` and summary fields still describe the whole network. [Path tracking](phase_4.md#algorithm-and-implementation)

This HTTP 200 response from the test client is shortened to the single edge carrying traffic. The initial assignment already met the relative gap tolerance.

```json
{
  "period_hours": 1,
  "od_pairs": [
    {
      "origin": {
        "node_id": 2254738576,
        "longitude": 21.1267422,
        "latitude": 42.6415455,
        "snap_distance_m": 0.0
      },
      "destination": {
        "node_id": 2254738579,
        "longitude": 21.1280614,
        "latitude": 42.6415988,
        "snap_distance_m": 0.0
      },
      "demand_veh_per_hour": 100.0
    }
  ],
  "edges": [
    {
      "edge_id": "2254738576:2254738579:0",
      "initial_flow_veh_per_hour": 100.0,
      "optimized_flow_veh_per_hour": 100.0,
      "initial_travel_time_s": 12.969105140706187,
      "optimized_travel_time_s": 12.969105140706187,
      "capacity_veh_per_hour": 665.0,
      "initial_flow_to_capacity_ratio": 0.15037593984962405,
      "optimized_flow_to_capacity_ratio": 0.15037593984962405
    }
  ],
  "group_routes": [
    {
      "group": 1,
      "demand_veh_per_hour": 100.0,
      "initial_routes": [
        {"edge_ids": ["2254738576:2254738579:0"], "flow_veh_per_hour": 100.0, "demand_percentage": 100.0}
      ],
      "optimized_routes": [
        {"edge_ids": ["2254738576:2254738579:0"], "flow_veh_per_hour": 100.0, "demand_percentage": 100.0}
      ]
    }
  ],
  "assigned_demand_veh_per_hour": 100.0,
  "initial_total_vehicle_hours": 0.3602529205751719,
  "optimized_total_vehicle_hours": 0.3602529205751719,
  "initial_average_travel_time_s": 12.969105140706187,
  "optimized_average_travel_time_s": 12.969105140706187,
  "initial_above_capacity_count": 0,
  "optimized_above_capacity_count": 0,
  "improvement_percent": 0.0,
  "iterations": 0,
  "status": "initial_optimal",
  "final_relative_gap": 0.0,
  "execution_seconds": 0.28871859200012295,
  "history": [
    {
      "iteration": 0,
      "total_vehicle_hours": 0.3602529205751719,
      "step_size": 0.0,
      "optimality_gap": 0.0,
      "relative_gap": 0.0
    }
  ]
}
```

| Field or suffix | Meaning and unit |
| --- | --- |
| `period_hours` | One hour of modeled traffic. |
| `assigned_demand_veh_per_hour`, edge flows, and estimated capacities | Vehicles per hour. |
| Edge travel times and average travel times | Seconds per vehicle. |
| `initial_total_vehicle_hours`, `optimized_total_vehicle_hours` | Total vehicle-hours over the modeled hour. |
| `initial_flow_to_capacity_ratio`, `optimized_flow_to_capacity_ratio` | Dimensionless ratios. A value above 1 indicates demand above the estimated capacity. |
| `initial_above_capacity_count`, `optimized_above_capacity_count` | Number of directed edges with a ratio above 1. |
| `improvement_percent` | Percentage reduction in total system travel time. |
| `iterations`, `status`, `final_relative_gap` | Number of flow updates, the solver's termination status, and the final dimensionless relative optimality gap. |
| `execution_seconds` | Solver time in seconds. This measurement varies by run and excludes JSON serialization. |
| `history` | Objective and absolute gap in vehicle-hours, relative gap, and the step size used to reach each assignment. Iteration zero records the initial assignment. |

## Validation and errors

The request must contain a nonempty OD list. Each demand must be a finite, positive number. Node-based endpoints must refer to existing graph nodes. Coordinate-based endpoints must lie inside or on the study polygon. The server selects the nearest road-network node by great-circle distance and accepts it within 250 m. The response reports the selected node coordinates so the frontend can place the marker at the network location. The resolved origin and destination must be different, and a directed path must exist between them.

An error response contains an `error` message. HTTP 400 indicates invalid input, including malformed JSON. HTTP 422 indicates an unreachable pair or a validly formatted request whose values exceed the numerical range of the model. HTTP 500 indicates an unexpected server error. Valid zero-improvement results and results at the iteration limit both return HTTP 200, with the solver status and gap. An empty OD list returns HTTP 400 with the following response.

```json
{"error": "od_pairs must be a nonempty list."}
```

## Implementation excerpts

Both excerpts are from [app.py](../app.py). Flask calls `get_network()` for a GET request to the specified URL. The data in `network` is prepared at startup and reused for each response.

```python
    @app.get("/api/network")
    def get_network():
        # jsonify turns the existing Python data into an application/json response.
        return jsonify(network)
```

For POST requests, `request.get_json()` reads the request body. The helper returns solver inputs and the resolved locations. An invalid input leaves the endpoint immediately with an HTTP 400 response.

```python
    @app.post("/api/optimization")
    def optimize():
        # Flask reads JSON from the request body. Only validated OD pairs reach the solver.
        try:
            demands, resolved_pairs = parse_optimization_request(
                request.get_json(silent=True), graph, study_area, node_coordinates
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
```

After reachability is verified, the endpoint passes the same graph and estimated capacities to the solver. The timer measures the solver call.

```python
            start_time = perf_counter()
            result = frank_wolfe(
                graph, demands, edge_capacities=capacities,
                max_iterations=app.config["OPTIMIZATION_MAX_ITERATIONS"],
                track_od_paths=True,
            )
            execution_seconds = perf_counter() - start_time
```

## Run locally

Use Python 3.12 from the repository root and prepare the local `data/prishtina.graphml` using the [Phase 1 instructions](../README.md) if it is missing. The commands below create a virtual environment, install the pinned dependencies including Flask 3.1.3, and start Flask's local development server.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

In a second PowerShell session, run `Invoke-RestMethod http://127.0.0.1:5000/api/scenarios`.

**Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app run
```

In a second terminal, run `curl http://127.0.0.1:5000/api/scenarios`.

## Verification

The Phase 5 local Flask development server returned HTTP 200 for the health, network, and scenario requests. The network response contained 5,417 nodes and 11,532 directed road features with bounds `[21.102005, 42.6140115, 21.2019959, 42.7049983]`. An empty OD list returned HTTP 400.

All three saved scenarios returned HTTP 200 and reproduced the [Phase 4 results](frank_wolfe_results.json). The solver timings below are from the local HTTP requests.

| Simulated scenario | Assigned vehicles/h | Initial vehicle-hours | Optimized vehicle-hours | Reduction (%) | Iterations | Status | Final relative gap | Solver time (s) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| Low | 700 | 59.138 | 59.138 | 0.000 | 0 | `initial_optimal` | 0 | 0.367 |
| Moderate | 1,400 | 118.789 | 118.768 | 0.018 | 1 | `converged` | 1.57 × 10⁻¹⁵ | 0.523 |
| High | 2,800 | 254.019 | 245.540 | 3.338 | 4 | `converged` | 6.65 × 10⁻⁵ | 1.057 |

Flask's test client exercises the HTTP contract, including the exact directed-edge IDs, coordinate snapping, input and server errors, repeated requests, and successful results at zero improvement and at the iteration limit. The full suite passed **68 tests**, including 12 Phase 5 tests and the 56 existing tests, with zero skipped. Run `python -m unittest discover -s tests -v` using the project virtual environment. [Phase 5 tests](../tests/test_app.py)
