"""Run the Phase 4 experiments and save the results and thesis figures."""

import json
from math import isclose
from pathlib import Path
from time import perf_counter

import networkx as nx
import osmnx as ox

from bpr import marginal_travel_cost
from frank_wolfe import DEFAULT_MAX_ITERATIONS, DEFAULT_TOLERANCE, frank_wolfe
from road_network import read_study_areas


PROJECT_DIR = Path(__file__).resolve().parent


def run_scenario(graph, demands, capacities=None):
    """Time a solver run and serialize exact keys for its active edges."""
    start_time = perf_counter()
    result = frank_wolfe(graph, demands, edge_capacities=capacities)
    execution_seconds = perf_counter() - start_time
    if result["status"] in {"invalid_demand", "infeasible_demand"}:
        raise ValueError(result["message"])

    edges = []
    for edge, initial_flow in result["initial_edge_flows"].items():
        optimized_flow = result["optimized_edge_flows"][edge]
        if initial_flow > 0 or optimized_flow > 0:
            attributes = graph.edges[edge]
            edges.append({
                "edge": edge,
                "name": attributes.get("name"),
                "initial_flow": initial_flow,
                "optimized_flow": optimized_flow,
                "capacity": result["edge_capacities"][edge],
                "free_flow_time_s": attributes["travel_time"],
                "initial_travel_time_s": result["initial_edge_travel_times"][edge],
                "optimized_travel_time_s": result["optimized_edge_travel_times"][edge],
            })

    summary = {}
    for field, value in result.items():
        if not isinstance(value, dict):
            summary[field] = value
    summary["execution_seconds"] = execution_seconds
    summary["demands"] = demands
    summary["edges"] = edges
    return summary


def verify_baseline(result, saved):
    """Check the original objective, average and exact active edges against Phase 3."""
    for current, original in (
        ("assigned_demand", "assigned_demand"),
        ("initial_total_vehicle_hours", "total_vehicle_hours"),
        ("initial_average_travel_time_s", "average_travel_time_s"),
        ("initial_above_capacity_count", "above_capacity_edge_count"),
    ):
        if not isclose(result[current], saved[original], rel_tol=1e-10, abs_tol=1e-10):
            raise ValueError(f"The optimization baseline disagrees with Phase 3 for {original}.")

    initial_edges = {row["edge"]: row for row in result["edges"] if row["initial_flow"] > 0}
    if set(initial_edges) != {tuple(row["edge"]) for row in saved["edges"]}:
        raise ValueError("The Phase 3 and Phase 4 baselines have different active edge keys.")
    for row in saved["edges"]:
        current = initial_edges[tuple(row["edge"])]
        for actual, expected in (
            ("initial_flow", "flow"),
            ("capacity", "capacity"),
            ("initial_travel_time_s", "travel_time_s"),
        ):
            if not isclose(current[actual], row[expected], rel_tol=1e-10, abs_tol=1e-10):
                raise ValueError(f"Baseline mismatch for edge {row['edge']} and {expected}.")


def path_costs(graph, scenario, origin, destination):
    """Check every simple directed edge path in the small teaching graph."""
    active_edges = {row["edge"]: row for row in scenario["edges"]}
    paths = []
    for path in nx.all_simple_edge_paths(graph, origin, destination):
        free_flow_time = 0.0
        marginal_time = 0.0
        for edge in path:
            free_flow = graph.edges[edge]["travel_time"]
            free_flow_time += free_flow
            row = active_edges.get(edge)
            if row is None:
                marginal_time += free_flow
            else:
                marginal_time += marginal_travel_cost(
                    free_flow, row["initial_flow"], row["capacity"]
                )
        paths.append({
            "nodes": [origin] + [edge[1] for edge in path],
            "edges": path,
            "free_flow_time_s": free_flow_time,
            "initial_marginal_cost_s": marginal_time,
        })
    paths.sort(key=lambda path: path["free_flow_time_s"])
    return paths


def teaching_experiments(graph, configuration, phase_3, area, labels_to_nodes):
    """Evaluate each saved teaching demand and the original three-OD example."""
    origin = area["origin"]
    destination = area["destination"]
    scenarios = {}
    phase_3_sweep = {row["demand"]: row for row in phase_3["demand_sweep"]}
    for demand in configuration["teaching_demands_veh_per_hour"]:
        scenario = run_scenario(graph, [(origin, destination, demand)])
        expected = phase_3_sweep[demand]["route_travel_time_s"] * demand / 3600
        if not isclose(scenario["initial_total_vehicle_hours"], expected, abs_tol=1e-10):
            raise ValueError(f"The teaching baseline changed at demand {demand}.")
        scenario["all_simple_paths"] = path_costs(graph, scenario, origin, destination)
        scenarios[str(demand)] = scenario

    multiple_demands = []
    for row in configuration["teaching_multiple_od"]:
        multiple_demands.append((
            labels_to_nodes[row["origin_label"]], labels_to_nodes[row["destination_label"]],
            row["demand"],
        ))
    multiple_od = run_scenario(graph, multiple_demands)
    verify_baseline(multiple_od, phase_3["multiple_od"])
    for origin, destination, _ in multiple_demands:
        paths = path_costs(graph, multiple_od, origin, destination)
        multiple_od.setdefault("all_simple_paths_by_od", []).append({
            "origin": origin, "destination": destination, "paths": paths,
        })
    return {"scenarios": scenarios, "multiple_od": multiple_od}


def main():
    from report_frank_wolfe_figures import generate_figures

    data_dir = PROJECT_DIR / "data"
    docs_dir = PROJECT_DIR / "docs"
    configuration = json.loads((data_dir / "phase_3_demands.json").read_text(encoding="utf-8"))
    phase_3 = json.loads((docs_dir / "bpr_results.json").read_text(encoding="utf-8"))
    network_statistics = json.loads((docs_dir / "network_statistics.json").read_text(encoding="utf-8"))
    full_graph = ox.load_graphml(data_dir / "prishtina.graphml")
    teaching_graph = ox.load_graphml(data_dir / "teaching_area.graphml")
    _, teaching_area = read_study_areas()["teaching_area"]
    if configuration["period_hours"] != 1:
        raise ValueError("Phase 4 compares assignments over the same one-hour period.")
    if full_graph.graph["osm_retrieved_at_utc"] != phase_3["osm_retrieved_at_utc"]:
        raise ValueError("The Prishtina GraphML snapshot differs from the Phase 3 baseline.")

    manual_graph = nx.MultiDiGraph()
    for key in (0, 1):
        manual_graph.add_edge("O", "D", key=key, travel_time=60.0, length=600.0)
    manual = run_scenario(
        manual_graph, [("O", "D", 100)], {("O", "D", 0): 100, ("O", "D", 1): 100}
    )

    print("Running the unchanged teaching demand cases.")
    teaching = teaching_experiments(
        teaching_graph, configuration, phase_3["teaching"], teaching_area,
        network_statistics["teaching_area"]["osm_node_ids_by_figure_label"],
    )
    scenarios = {}
    for name, scale in configuration["prishtina_scale"].items():
        print(f"Running the Prishtina {name} scenario.")
        demands = []
        for row in configuration["prishtina_base_od"]:
            demands.append((row["origin"], row["destination"], row["demand"] * scale))
        scenario = run_scenario(full_graph, demands)
        verify_baseline(scenario, phase_3["prishtina"]["scenarios"][name])
        scenarios[name] = scenario

    results = {
        "period_hours": configuration["period_hours"],
        "demand_type": configuration["demand_type"],
        "osm_retrieved_at_utc": phase_3["osm_retrieved_at_utc"],
        "tolerance": DEFAULT_TOLERANCE,
        "max_iterations": DEFAULT_MAX_ITERATIONS,
        "inactive_edge_convention": (
            "Unlisted edges have zero initial and optimized flow, free-flow travel times, "
            "and the same estimated capacity as in Phase 3."
        ),
        "manual": manual,
        "teaching": teaching,
        "prishtina": {"scenarios": scenarios},
    }
    (docs_dir / "frank_wolfe_results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    generate_figures(results)
    print("Saved docs/frank_wolfe_results.json and four 300 dpi figures.")


if __name__ == "__main__":
    main()
