"""Flask API for the Prishtina traffic optimization model."""

import json
from math import inf, isfinite
from time import perf_counter

from flask import Flask, jsonify, render_template, request
import networkx as nx
import osmnx as ox
from shapely.geometry import Point, mapping

from bpr import estimate_capacity
from frank_wolfe import DEFAULT_MAX_ITERATIONS, frank_wolfe
from road_network import DATA_DIR, NETWORK_FILE, read_study_areas


SNAP_LIMIT_METERS = 250


def build_network_response(graph, capacities, study_area, edge_ids):
    """Prepare the reusable GeoJSON and statistics from the saved network."""
    features = []
    west, south, east, north = inf, inf, -inf, -inf
    length_m = 0.0

    for start, end, key, edge in graph.edges(keys=True, data=True):
        edge_key = (start, end, key)
        geometry = edge["geometry"]
        min_x, min_y, max_x, max_y = geometry.bounds
        west, south = min(west, min_x), min(south, min_y)
        east, north = max(east, max_x), max(north, max_y)
        length_m += edge["length"]

        features.append({
            "type": "Feature",
            "id": edge_ids[edge_key],
            "geometry": mapping(geometry),
            "properties": {
                "edge_id": edge_ids[edge_key],
                "u": start,
                "v": end,
                "key": key,
                "name": edge.get("name"),
                "highway": edge["highway"],
                "length_m": edge["length"],
                "free_flow_time_s": edge["travel_time"],
                "capacity_veh_per_hour": capacities[edge_key],
            },
        })

    weak_sizes = [len(component) for component in nx.weakly_connected_components(graph)]
    strong_sizes = [len(component) for component in nx.strongly_connected_components(graph)]
    return {
        "type": "FeatureCollection",
        "bbox": [west, south, east, north],
        "study_area": mapping(study_area),
        "statistics": {
            "nodes": graph.number_of_nodes(),
            "directed_edges": graph.number_of_edges(),
            "directed_edge_length_km": length_m / 1000,
            "weakly_connected_components": len(weak_sizes),
            "strongly_connected_components": len(strong_sizes),
            "largest_weak_component_nodes": max(weak_sizes),
            "largest_strong_component_nodes": max(strong_sizes),
        },
        "osm_retrieved_at_utc": graph.graph["osm_retrieved_at_utc"],
        "attribution": "© OpenStreetMap contributors",
        "features": features,
    }


def load_scenarios():
    """Use the saved OD pattern and multipliers for the three scenarios."""
    file = DATA_DIR / "phase_3_demands.json"
    inputs = json.loads(file.read_text(encoding="utf-8"))
    scenarios = []
    for name, scale in inputs["prishtina_scale"].items():
        od_pairs = []
        total_demand = 0
        for pair in inputs["prishtina_base_od"]:
            demand = pair["demand"] * scale
            total_demand += demand
            od_pairs.append({
                "origin": {"node_id": pair["origin"]},
                "destination": {"node_id": pair["destination"]},
                "demand_veh_per_hour": demand,
                "description": pair["description"],
            })
        scenarios.append({
            "name": name,
            "total_demand_veh_per_hour": total_demand,
            "od_pairs": od_pairs,
        })
    return {
        "period_hours": inputs["period_hours"],
        "demand_type": inputs["demand_type"],
        "scenarios": scenarios,
    }


def finite_number(value, label):
    if type(value) in (int, float):
        try:
            if isfinite(value):
                return float(value)
        except OverflowError:
            pass
    raise ValueError(f"{label} must be a finite number.")


def resolve_endpoint(endpoint, graph, study_area, node_coordinates):
    """Resolve a node ID or snap a map point to its nearest saved node."""
    if not isinstance(endpoint, dict):
        raise ValueError("An endpoint must be an object with node_id or longitude and latitude.")
    if set(endpoint) == {"node_id"}:
        node = endpoint["node_id"]
        if type(node) is not int or node not in graph:
            raise ValueError(f"Unknown road-network node ID: {node!r}.")
        distance = 0.0
    elif set(endpoint) == {"longitude", "latitude"}:
        longitude = finite_number(endpoint["longitude"], "Longitude")
        latitude = finite_number(endpoint["latitude"], "Latitude")
        if not study_area.covers(Point(longitude, latitude)):
            raise ValueError("Coordinates are outside the Prishtina study area.")

        node_ids, latitudes, longitudes = node_coordinates
        distances = ox.distance.great_circle(latitude, longitude, latitudes, longitudes)
        index = distances.argmin()
        distance = float(distances[index])
        if distance > SNAP_LIMIT_METERS:
            raise ValueError(f"No road-network node is within {SNAP_LIMIT_METERS} metres.")
        node = node_ids[index]
    else:
        raise ValueError("Supply either node_id or both longitude and latitude for each endpoint.")

    return {
        "node_id": node,
        "longitude": graph.nodes[node]["x"],
        "latitude": graph.nodes[node]["y"],
        "snap_distance_m": distance,
    }


def parse_optimization_request(payload, graph, study_area, node_coordinates):
    """Validate the JSON and resolve every OD pair before optimization."""
    if not isinstance(payload, dict):
        raise ValueError("Send a JSON object containing od_pairs.")
    pairs = payload.get("od_pairs")
    if not isinstance(pairs, list) or not pairs:
        raise ValueError("od_pairs must be a nonempty list.")

    demands = []
    resolved_pairs = []
    for index, pair in enumerate(pairs, start=1):
        try:
            if not isinstance(pair, dict):
                raise ValueError("The OD pair must be an object.")
            demand = finite_number(pair.get("demand_veh_per_hour"), "Demand")
            if demand <= 0:
                raise ValueError("Demand must be greater than zero vehicles per hour.")
            origin = resolve_endpoint(pair.get("origin"), graph, study_area, node_coordinates)
            destination = resolve_endpoint(pair.get("destination"), graph, study_area, node_coordinates)
            if origin["node_id"] == destination["node_id"]:
                raise ValueError("Origin and destination must resolve to different nodes.")
        except ValueError as error:
            raise ValueError(f"OD pair {index}: {error}") from error

        demands.append((origin["node_id"], destination["node_id"], demand))
        resolved_pairs.append({
            "origin": origin,
            "destination": destination,
            "demand_veh_per_hour": demand,
        })
    return demands, resolved_pairs


def build_optimization_response(result, resolved_pairs, edge_ids, execution_seconds):
    """Pair calculated traffic values with the edge IDs from /api/network."""
    edges = []
    for edge, capacity in result["edge_capacities"].items():
        initial_flow = result["initial_edge_flows"][edge]
        optimized_flow = result["optimized_edge_flows"][edge]
        edges.append({
            "edge_id": edge_ids[edge],
            "initial_flow_veh_per_hour": initial_flow,
            "optimized_flow_veh_per_hour": optimized_flow,
            "initial_travel_time_s": result["initial_edge_travel_times"][edge],
            "optimized_travel_time_s": result["optimized_edge_travel_times"][edge],
            "capacity_veh_per_hour": capacity,
            "initial_flow_to_capacity_ratio": initial_flow / capacity,
            "optimized_flow_to_capacity_ratio": optimized_flow / capacity,
        })

    group_routes = []
    for group in result["group_paths"]:
        demand = group["demand"]
        record = {"group": group["group"], "demand_veh_per_hour": demand}
        for field in ("initial_routes", "optimized_routes"):
            record[field] = [
                {
                    "edge_ids": [edge_ids[edge] for edge in route["edges"]],
                    "flow_veh_per_hour": route["flow"],
                    "demand_percentage": (route["flow"] / demand) * 100,
                }
                for route in group[field]
            ]
        group_routes.append(record)

    return {
        "period_hours": 1,
        "od_pairs": resolved_pairs,
        "edges": edges,
        "group_routes": group_routes,
        "assigned_demand_veh_per_hour": result["assigned_demand"],
        "initial_total_vehicle_hours": result["initial_total_vehicle_hours"],
        "optimized_total_vehicle_hours": result["optimized_total_vehicle_hours"],
        "initial_average_travel_time_s": result["initial_average_travel_time_s"],
        "optimized_average_travel_time_s": result["optimized_average_travel_time_s"],
        "initial_above_capacity_count": result["initial_above_capacity_count"],
        "optimized_above_capacity_count": result["optimized_above_capacity_count"],
        "improvement_percent": result["improvement_percent"],
        "iterations": result["iterations"],
        "status": result["status"],
        "final_relative_gap": result["history"][-1]["relative_gap"],
        "execution_seconds": execution_seconds,
        "history": result["history"],
    }


def create_app():
    """Create Flask routes, loading the road data once for this application."""
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.config["OPTIMIZATION_MAX_ITERATIONS"] = DEFAULT_MAX_ITERATIONS

    if not NETWORK_FILE.is_file():
        raise FileNotFoundError("Missing data/prishtina.graphml. Prepare the Phase 1 graph first.")
    graph = ox.load_graphml(NETWORK_FILE)
    study_area, _ = read_study_areas()["prishtina"]
    if graph.graph.get("study_polygon_wkt") != study_area.wkt:
        raise ValueError("The saved Prishtina graph and study boundary do not match.")
    capacities = {}
    edge_ids = {}
    for start, end, key, edge in graph.edges(keys=True, data=True):
        capacities[start, end, key] = estimate_capacity(edge)
        edge_ids[start, end, key] = f"{start}:{end}:{key}"

    node_ids = list(graph.nodes)
    node_coordinates = (
        node_ids,
        [graph.nodes[node]["y"] for node in node_ids],
        [graph.nodes[node]["x"] for node in node_ids],
    )
    network = build_network_response(graph, capacities, study_area, edge_ids)
    scenarios = load_scenarios()

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/network")
    def get_network():
        # jsonify turns the existing Python data into an application/json response.
        return jsonify(network)

    @app.get("/api/scenarios")
    def get_scenarios():
        return jsonify(scenarios)

    @app.post("/api/optimization")
    def optimize():
        # Flask reads JSON from the request body. Only validated OD pairs reach the solver.
        try:
            demands, resolved_pairs = parse_optimization_request(
                request.get_json(silent=True), graph, study_area, node_coordinates
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400

        for index, (origin, destination, _) in enumerate(demands, start=1):
            if not nx.has_path(graph, origin, destination):
                return jsonify({"error": f"OD pair {index}: destination is unreachable from the origin."}), 422

        try:
            start_time = perf_counter()
            result = frank_wolfe(
                graph, demands, edge_capacities=capacities,
                max_iterations=app.config["OPTIMIZATION_MAX_ITERATIONS"],
                track_od_paths=True,
            )
            execution_seconds = perf_counter() - start_time
            if result["status"] == "infeasible_demand":
                return jsonify({"error": result["message"]}), 422
            if result["status"] == "invalid_demand":
                return jsonify({"error": result["message"]}), 400
            response = build_optimization_response(result, resolved_pairs, edge_ids, execution_seconds)
            return jsonify(response)
        except OverflowError:
            return jsonify({"error": "Demand is too large for the numerical range of the model."}), 422
        except Exception:
            app.logger.exception("Traffic optimization failed.")
            return jsonify({"error": "Traffic optimization failed."}), 500

    return app
