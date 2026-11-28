"""Generate the reproducible Phase 3 traffic scenarios and figures."""

import json
from pathlib import Path

import osmnx as ox

from bpr import (
    ALPHA,
    BETA,
    CAPACITY_PER_LANE,
    DEFAULT_CAPACITY_PER_LANE,
    bpr_travel_time,
    estimate_directional_lanes,
    flow_to_capacity_ratio,
    initial_assignment,
    marginal_travel_cost,
)
from dijkstra import dijkstra
from road_network import read_study_areas


PROJECT_DIR = Path(__file__).resolve().parent


def edge_result(graph, assignment, edge):
    """Record one keyed edge and its capacity assumptions."""
    attributes = graph.edges[edge]
    lanes, lane_source = estimate_directional_lanes(attributes)
    flow = assignment["edge_flows"][edge]
    capacity = assignment["edge_capacities"][edge]
    free_flow_time = attributes["travel_time"]
    travel_time = assignment["edge_travel_times"][edge]
    return {
        "edge": edge,
        "highway": attributes["highway"],
        "name": attributes.get("name"),
        "effective_lanes": lanes,
        "lane_source": lane_source,
        "flow": flow,
        "capacity": capacity,
        "ratio": flow_to_capacity_ratio(flow, capacity),
        "free_flow_time_s": free_flow_time,
        "travel_time_s": travel_time,
        "delay_s": travel_time - free_flow_time,
        "marginal_cost_s": marginal_travel_cost(free_flow_time, flow, capacity),
    }


def scenario_result(graph, demands):
    """Summarize one assignment and retain all active edges and OD paths."""
    assignment = initial_assignment(graph, demands)
    active_edges = []
    free_flow_vehicle_hours = 0.0
    vehicle_km = 0.0
    shared_edges = {}
    for od in assignment["od_results"]:
        for edge in od["edges"]:
            shared_edges[edge] = shared_edges.get(edge, 0) + 1

    for edge, flow in assignment["edge_flows"].items():
        if flow > 0:
            active_edges.append(edge_result(graph, assignment, edge))
            free_flow_vehicle_hours += flow * graph.edges[edge]["travel_time"] / 3600
            vehicle_km += flow * graph.edges[edge]["length"] / 1000

    return {
        "assigned_demand": assignment["assigned_demand"],
        "unassigned_demand": assignment["unassigned_demand"],
        "total_vehicle_hours": assignment["total_vehicle_hours"],
        "free_flow_vehicle_hours": free_flow_vehicle_hours,
        "delay_vehicle_hours": assignment["total_vehicle_hours"] - free_flow_vehicle_hours,
        "average_travel_time_s": assignment["average_travel_time_s"],
        "vehicle_km": vehicle_km,
        "active_edge_count": len(active_edges),
        "shared_edge_count": sum(count > 1 for count in shared_edges.values()),
        "above_capacity_edge_count": sum(row["ratio"] > 1 for row in active_edges),
        "max_flow_to_capacity": max((row["ratio"] for row in active_edges), default=0.0),
        "ods": assignment["od_results"],
        "edges": active_edges,
    }


def teaching_results(graph, origin, destination, configuration, teaching_statistics):
    """Use the saved endpoints and evaluate the two verified route options."""
    route = dijkstra(graph, origin, destination)
    if route is None:
        raise ValueError("The teaching origin and destination must be reachable.")

    node_ids = teaching_statistics["osm_node_ids_by_figure_label"]
    alternative = []
    for labels in teaching_statistics["example_directed_routes_by_figure_label"]:
        nodes = [node_ids[label] for label in labels]
        if nodes != route["nodes"]:
            for start, end in zip(nodes, nodes[1:]):
                parallel_edges = graph[start][end]
                key = min(parallel_edges, key=lambda key: parallel_edges[key]["travel_time"])
                alternative.append((start, end, key))
            break
    if not alternative:
        raise ValueError("The Phase 1 report must identify an alternative teaching path.")

    sweep = []
    for demand in configuration["teaching_demands_veh_per_hour"]:
        baseline = initial_assignment(graph, [(origin, destination, demand)])
        # Evaluate the alternative with existing baseline loads and with this
        # entire OD group moved to it, leaving the actual baseline untouched.
        alternative_loaded_time = 0.0
        alternative_if_all_assigned_time = 0.0
        alternative_marginal_cost = 0.0
        for edge in alternative:
            alternative_loaded_time += baseline["edge_travel_times"][edge]
            alternative_marginal_cost += marginal_travel_cost(
                graph.edges[edge]["travel_time"], baseline["edge_flows"][edge],
                baseline["edge_capacities"][edge],
            )
            alternative_if_all_assigned_time += bpr_travel_time(
                graph.edges[edge]["travel_time"], demand, baseline["edge_capacities"][edge]
            )
        edge_rows = [edge_result(graph, baseline, edge) for edge in route["edges"]]
        route_travel_time = sum(row["travel_time_s"] for row in edge_rows)
        sweep.append({
            "demand": demand,
            "route_travel_time_s": route_travel_time,
            "route_delay_s": route_travel_time - route["free_flow_time_s"],
            "route_marginal_cost_s": sum(row["marginal_cost_s"] for row in edge_rows),
            "max_flow_to_capacity": max(row["ratio"] for row in edge_rows),
            "alternative_loaded_time_s": alternative_loaded_time,
            "alternative_if_all_assigned_time_s": alternative_if_all_assigned_time,
            "alternative_marginal_cost_s": alternative_marginal_cost,
            "edges": edge_rows,
        })

    shared_demands = []
    for od in configuration["teaching_multiple_od"]:
        shared_demands.append(
            (node_ids[od["origin_label"]], node_ids[od["destination_label"]], od["demand"])
        )
    return {
        "origin": origin,
        "destination": destination,
        "nodes": route["nodes"],
        "route": route["edges"],
        "route_free_flow_time_s": route["free_flow_time_s"],
        "alternative_route": alternative,
        "alternative_free_flow_time_s": sum(graph.edges[edge]["travel_time"] for edge in alternative),
        "demand_sweep": sweep,
        "multiple_od": scenario_result(graph, shared_demands),
    }


def main():
    from report_bpr_figures import generate_figures

    data_dir = PROJECT_DIR / "data"
    docs_dir = PROJECT_DIR / "docs"
    configuration = json.loads((data_dir / "phase_3_demands.json").read_text(encoding="utf-8"))
    if configuration["period_hours"] != 1:
        raise ValueError("Phase 3 scenarios use a one-hour modeling period.")
    statistics = json.loads((docs_dir / "network_statistics.json").read_text(encoding="utf-8"))
    _, teaching_area = read_study_areas()["teaching_area"]
    teaching_graph = ox.load_graphml(data_dir / "teaching_area.graphml")
    full_graph = ox.load_graphml(data_dir / "prishtina.graphml")

    scenarios = {}
    for name, scale in configuration["prishtina_scale"].items():
        demands = []
        for od in configuration["prishtina_base_od"]:
            demands.append((od["origin"], od["destination"], od["demand"] * scale))
        scenarios[name] = scenario_result(full_graph, demands)

    results = {
        "alpha": ALPHA,
        "beta": BETA,
        "period_hours": configuration["period_hours"],
        "demand_type": configuration["demand_type"],
        "demand_configuration": "data/phase_3_demands.json",
        "osm_retrieved_at_utc": full_graph.graph["osm_retrieved_at_utc"],
        "capacity_per_lane": CAPACITY_PER_LANE,
        "default_capacity_per_lane": DEFAULT_CAPACITY_PER_LANE,
        "inactive_edge_convention": "Omitted in scenario lists. Flow is zero; time and marginal cost equal free-flow time.",
        "teaching": teaching_results(
            teaching_graph, teaching_area["origin"], teaching_area["destination"],
            configuration, statistics["teaching_area"],
        ),
        "prishtina": {"scenarios": scenarios},
    }
    (docs_dir / "bpr_results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    generate_figures(results)
    print("Saved docs/bpr_results.json and four Phase 3 figures.")


if __name__ == "__main__":
    main()
