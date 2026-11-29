"""Verify system-optimal assignment against analytical and saved network cases."""

import json
import math
from pathlib import Path
import unittest

import networkx as nx
import osmnx as ox

from frank_wolfe import (
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_TOLERANCE,
    calculate_search_direction,
    frank_wolfe,
    line_search,
    update_flows,
)


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def add_road(graph, start, end, key, free_flow_time):
    graph.add_edge(
        start, end, key=key, length=100.0, travel_time=free_flow_time,
        highway="residential", oneway=True,
    )


def make_parallel_roads(*free_flow_times):
    graph = nx.MultiDiGraph()
    for key, time in enumerate(free_flow_times):
        add_road(graph, "O", "D", key, time)
    return graph


class FrankWolfeTests(unittest.TestCase):
    def test_search_direction_and_convex_flow_update_are_keyed(self):
        first = ("O", "D", 0)
        second = ("O", "D", 1)
        reverse = ("D", "O", 0)
        current = {first: 100, second: 0, reverse: 10}
        auxiliary = {first: 0, second: 100, reverse: 10}

        self.assertEqual(calculate_search_direction(current, auxiliary), {
            first: -100, second: 100, reverse: 0,
        })
        self.assertEqual(update_flows(current, auxiliary, 0.25), {
            first: 75, second: 25, reverse: 10,
        })
        self.assertEqual(update_flows(current, auxiliary, 0), current)
        self.assertEqual(update_flows(current, auxiliary, 1), auxiliary)
        self.assertEqual(current[first], 100)
        self.assertEqual(auxiliary[second], 100)

    def test_line_search_splits_identical_parallel_roads_in_half(self):
        first = ("O", "D", 0)
        second = ("O", "D", 1)
        times = {first: 60, second: 60}
        capacities = {first: 100, second: 100}
        current = {first: 100, second: 0}
        direction = {first: -100, second: 100}

        self.assertAlmostEqual(line_search(current, direction, times, capacities), 0.5)

    def test_line_search_can_choose_either_boundary(self):
        fast = ("O", "D", 0)
        slow = ("O", "D", 1)
        times = {fast: 60, slow: 100}
        capacities = {fast: 1000, slow: 1000}
        all_fast = {fast: 100, slow: 0}
        all_slow = {fast: 0, slow: 100}

        toward_slow = calculate_search_direction(all_fast, all_slow)
        toward_fast = calculate_search_direction(all_slow, all_fast)
        self.assertEqual(line_search(all_fast, toward_slow, times, capacities), 0)
        self.assertEqual(line_search(all_slow, toward_fast, times, capacities), 1)

    def test_analytical_parallel_optimum_and_marginal_gap(self):
        graph = make_parallel_roads(60, 60)
        capacities = dict.fromkeys(graph.edges(keys=True), 100)

        result = frank_wolfe(graph, [("O", "D", 100)], edge_capacities=capacities)

        initial = result["initial_edge_flows"]
        optimized = result["optimized_edge_flows"]
        self.assertEqual(sorted(initial.values()), [0, 100])
        self.assertEqual(set(optimized), set(initial))
        for flow in optimized.values():
            self.assertAlmostEqual(flow, 50)
        self.assertEqual(result["edge_capacities"], capacities)
        self.assertEqual(result["assigned_demand"], 100)
        self.assertAlmostEqual(result["initial_total_vehicle_hours"], 6900 / 3600)
        self.assertAlmostEqual(result["optimized_total_vehicle_hours"], 6056.25 / 3600)
        self.assertAlmostEqual(result["initial_average_travel_time_s"], 69)
        self.assertAlmostEqual(result["optimized_average_travel_time_s"], 60.5625)
        self.assertAlmostEqual(result["improvement_percent"], 100 * (6900 - 6056.25) / 6900)
        # Initial loaded and unused edges have marginal costs of 105 and 60 s.
        # Using ordinary costs (69 and 60 s) would give a different gap.
        self.assertAlmostEqual(result["history"][0]["optimality_gap"], 4500 / 3600)
        self.assertAlmostEqual(result["history"][0]["relative_gap"], 4500 / 6900)
        self.assertAlmostEqual(result["history"][-1]["optimality_gap"], 0)
        self.assertEqual(result["status"], "converged")

    def test_route_tracking_splits_duplicate_groups_without_mixing_edge_ids(self):
        graph = make_parallel_roads(60, 60)
        add_road(graph, "D", "O", 0, 60)
        capacities = dict.fromkeys(graph.edges(keys=True), 100)
        demands = [("O", "D", 60), ("O", "D", 40), ("D", "O", 20)]
        initial_key = (("O", "D", 0),)
        parallel_key = (("O", "D", 1),)
        reverse_key = (("D", "O", 0),)

        legacy = frank_wolfe(graph, demands, edge_capacities=capacities)
        result = frank_wolfe(graph, demands, edge_capacities=capacities, track_od_paths=True)

        self.assertNotIn("group_paths", legacy)
        self.assertEqual({name: value for name, value in result.items() if name != "group_paths"}, legacy)
        expected = [
            ({initial_key: 60}, {initial_key: 30, parallel_key: 30}),
            ({initial_key: 40}, {initial_key: 20, parallel_key: 20}),
            ({reverse_key: 20}, {reverse_key: 20}),
        ]
        for group, (initial, optimized) in zip(result["group_paths"], expected):
            for phase, expected_flows in (("initial", initial), ("optimized", optimized)):
                actual_flows = {tuple(route["edges"]): route["flow"] for route in group[f"{phase}_routes"]}
                self.assertEqual(actual_flows.keys(), expected_flows.keys())
                for path, flow in expected_flows.items():
                    self.assertAlmostEqual(actual_flows[path], flow)
        assert_tracked_paths(self, graph, demands, result)

    def test_route_tracking_distinguishes_zero_demand_from_same_node_trips(self):
        graph = make_parallel_roads(60, 60)
        demands = [("O", "D", 0), ("D", "D", 20)]
        result = frank_wolfe(graph, demands, track_od_paths=True)

        self.assertEqual(result["status"], "initial_optimal")
        self.assertEqual(result["assigned_demand"], 20)
        self.assertEqual(result["optimized_total_vehicle_hours"], 0)
        for phase in ("initial", "optimized"):
            self.assertEqual(result["group_paths"][0][f"{phase}_routes"], [])
            same_node_routes = result["group_paths"][1][f"{phase}_routes"]
            self.assertEqual(len(same_node_routes), 1)
            self.assertEqual(len(same_node_routes[0]["edges"]), 0)
            self.assertEqual(same_node_routes[0]["flow"], 20)
        assert_tracked_paths(self, graph, demands, result)

    def test_iteration_limit_reports_gap_after_the_last_flow_update(self):
        graph = make_parallel_roads(60, 60, 60)
        capacities = dict.fromkeys(graph.edges(keys=True), 100)
        result = frank_wolfe(
            graph, [("O", "D", 100)], tolerance=1e-8, max_iterations=1,
            edge_capacities=capacities,
        )

        self.assertEqual(result["status"], "iteration_limit")
        self.assertEqual(result["iterations"], 1)
        final_row = result["history"][-1]
        self.assertEqual(final_row["iteration"], 1)
        self.assertAlmostEqual(final_row["step_size"], 0.5)
        self.assertAlmostEqual(final_row["total_vehicle_hours"], 6056.25 / 3600)
        # Two links now carry 50 veh/h at a marginal cost of 62.8125 s
        # each. The unused third link is the 60 s marginal alternative.
        self.assertAlmostEqual(final_row["optimality_gap"], 281.25 / 3600)
        self.assertAlmostEqual(final_row["relative_gap"], 281.25 / 6056.25)

    def test_feasible_shared_flow_on_a_directed_network(self):
        graph = make_parallel_roads(60, 60)
        add_road(graph, "D", "T", 0, 30)
        add_road(graph, "P", "D", 0, 20)
        add_road(graph, "D", "O", 0, 60)
        demands = [("O", "T", 100), ("P", "T", 60)]
        capacities = dict.fromkeys(graph.edges(keys=True), 100)

        result = frank_wolfe(graph, demands, edge_capacities=capacities)

        self.assertEqual(result["assigned_demand"], 160)
        flows = result["optimized_edge_flows"]
        self.assertAlmostEqual(flows["O", "D", 0] + flows["O", "D", 1], 100)
        self.assertAlmostEqual(flows["D", "T", 0], 160)
        self.assertAlmostEqual(flows["P", "D", 0], 60)
        self.assertEqual(flows["D", "O", 0], 0)
        assert_feasible_flows(self, graph, demands, result["initial_edge_flows"])
        assert_feasible_flows(self, graph, demands, flows)

    def test_invalid_and_unreachable_demand_are_distinct(self):
        graph = make_parallel_roads(60, 60)

        for demand in [("missing", "D", 100), ("O", "D", -1), ("O", "D", float("nan"))]:
            with self.subTest(demand=demand):
                result = frank_wolfe(graph, [demand])
                self.assertEqual(result["status"], "invalid_demand")
                self.assertTrue(result["message"])

        # A feasible OD group must not hide a simultaneous unreachable one.
        unreachable = frank_wolfe(graph, [("O", "D", 100), ("D", "O", 20)])
        self.assertEqual(unreachable["status"], "infeasible_demand")
        self.assertTrue(unreachable["message"])

    def test_zero_demand_has_zero_cost_and_is_initially_optimal(self):
        graph = make_parallel_roads(60, 60)

        result = frank_wolfe(graph, [("O", "D", 0)])

        self.assertEqual(result["status"], "initial_optimal")
        self.assertEqual(result["iterations"], 0)
        self.assertEqual(result["assigned_demand"], 0)
        self.assertEqual(result["optimized_edge_flows"], dict.fromkeys(graph.edges(keys=True), 0))
        self.assertEqual(result["optimized_total_vehicle_hours"], 0)
        self.assertEqual(result["optimized_average_travel_time_s"], 0)
        self.assertEqual(result["improvement_percent"], 0)
        self.assertEqual(result["history"][0]["relative_gap"], 0)

    def test_positive_demand_can_be_initially_optimal(self):
        graph = make_parallel_roads(60, 120)
        capacities = dict.fromkeys(graph.edges(keys=True), 100)

        result = frank_wolfe(graph, [("O", "D", 30)], edge_capacities=capacities)

        self.assertEqual(result["status"], "initial_optimal")
        self.assertEqual(result["iterations"], 0)
        self.assertEqual(result["initial_edge_flows"], result["optimized_edge_flows"])
        self.assertEqual(result["history"][0]["optimality_gap"], 0)


def assert_feasible_flows(test, graph, demands, flows):
    """Compare net outgoing edge flow with the OD balance at every node."""
    test.assertEqual(set(flows), set(graph.edges(keys=True)))
    expected_balance = dict.fromkeys(graph, 0.0)
    for origin, destination, demand in demands:
        expected_balance[origin] += demand
        expected_balance[destination] -= demand

    actual_balance = dict.fromkeys(graph, 0.0)
    for (start, end, _), flow in flows.items():
        test.assertTrue(math.isfinite(flow))
        test.assertGreaterEqual(flow, 0)
        actual_balance[start] += flow
        actual_balance[end] -= flow
    for node in graph:
        test.assertAlmostEqual(actual_balance[node], expected_balance[node], places=6)


def assert_tracked_paths(test, graph, demands, result):
    """Rebuild both edge assignments from the ordered group allocations."""
    groups = result["group_paths"]
    test.assertEqual(len(groups), len(demands))
    for phase in ("initial", "optimized"):
        contributed_flows = {}
        for index, (group, demand_row) in enumerate(zip(groups, demands), start=1):
            origin, destination, demand = demand_row
            test.assertEqual(group["group"], index)
            test.assertEqual((group["origin"], group["destination"], group["demand"]), demand_row)
            group_flow = 0.0
            distinct_paths = set()
            for route in group[f"{phase}_routes"]:
                path = tuple(route["edges"])
                flow = route["flow"]
                test.assertTrue(math.isfinite(flow))
                test.assertGreater(flow, 0)
                test.assertNotIn(path, distinct_paths)
                distinct_paths.add(path)
                current_node = origin
                for edge in path:
                    test.assertIn(edge, graph.edges)
                    start, end, _ = edge
                    test.assertEqual(start, current_node)
                    current_node = end
                    contributed_flows[edge] = contributed_flows.get(edge, 0) + flow
                test.assertEqual(current_node, destination)
                group_flow += flow
            test.assertAlmostEqual(group_flow, demand, places=7)

        active_flows = {edge: flow for edge, flow in result[f"{phase}_edge_flows"].items() if flow > 0}
        test.assertEqual(contributed_flows.keys(), active_flows.keys())
        for edge, flow in active_flows.items():
            test.assertAlmostEqual(contributed_flows[edge], flow, places=7)


def assert_terminal_gap(test, graph, demands, result):
    """Check the last gap with an independent NetworkX linear minimization."""
    flows = result["optimized_edge_flows"]
    capacities = result["edge_capacities"]
    marginal_costs = {}
    vehicle_seconds = 0
    above_capacity_count = 0
    for edge, flow in flows.items():
        free_flow_time = graph.edges[edge]["travel_time"]
        ratio = flow / capacities[edge]
        marginal_costs[edge] = free_flow_time * (1 + 0.75 * ratio ** 4)
        ordinary_time = free_flow_time * (1 + 0.15 * ratio ** 4)
        test.assertAlmostEqual(result["optimized_edge_travel_times"][edge], ordinary_time)
        vehicle_seconds += flow * ordinary_time
        if ratio > 1:
            above_capacity_count += 1

    def parallel_minimum(start, end, edges):
        return min(marginal_costs[start, end, key] for key in edges)

    auxiliary_cost = 0
    for origin, destination, demand in demands:
        shortest_cost = nx.shortest_path_length(graph, origin, destination, weight=parallel_minimum)
        auxiliary_cost += demand * shortest_cost

    current_cost = math.fsum(flows[edge] * cost for edge, cost in marginal_costs.items())
    expected_gap = max(0.0, (current_cost - auxiliary_cost) / 3600)
    objective = result["optimized_total_vehicle_hours"]
    test.assertAlmostEqual(objective, vehicle_seconds / 3600)
    test.assertEqual(result["optimized_above_capacity_count"], above_capacity_count)
    expected_relative_gap = expected_gap / objective if objective > 0 else 0
    test.assertAlmostEqual(result["history"][-1]["optimality_gap"], expected_gap, places=8)
    test.assertAlmostEqual(result["history"][-1]["relative_gap"], expected_relative_gap, places=10)


class FrankWolfeOpenStreetMapTests(unittest.TestCase):
    @unittest.skipUnless(
        (DATA_DIR / "teaching_area.graphml").is_file(), "Local teaching GraphML is unavailable."
    )
    def test_dardania_ulpiana_checks_every_directed_simple_route(self):
        graph = ox.load_graphml(DATA_DIR / "teaching_area.graphml")
        configuration = json.loads((DATA_DIR / "phase_3_demands.json").read_text(encoding="utf-8"))
        origin, destination = 13668486183, 13203303789
        paths = list(nx.all_simple_edge_paths(graph, origin, destination))
        self.assertEqual(len(paths), 3)

        for demand in configuration["teaching_demands_veh_per_hour"]:
            with self.subTest(demand=demand):
                result = frank_wolfe(graph, [(origin, destination, demand)])
                flows = result["initial_edge_flows"]
                capacities = result["edge_capacities"]
                self.assertEqual(result["status"], "initial_optimal")
                self.assertEqual(result["optimized_edge_flows"], flows)
                self.assertAlmostEqual(result["history"][0]["relative_gap"], 0)
                if demand > 0:
                    path_costs = []
                    loaded_path_cost = None
                    for path in paths:
                        marginal_cost = sum(
                            graph.edges[edge]["travel_time"] * (1 + 0.75 * (flows[edge] / capacities[edge]) ** 4)
                            for edge in path
                        )
                        path_costs.append(marginal_cost)
                        if all(flows[edge] == demand for edge in path):
                            loaded_path_cost = marginal_cost
                    self.assertIsNotNone(loaded_path_cost)
                    self.assertAlmostEqual(loaded_path_cost, min(path_costs))

    @unittest.skipUnless(
        (DATA_DIR / "prishtina.graphml").is_file(), "Local Prishtina GraphML is unavailable."
    )
    def test_saved_city_scenarios_preserve_baselines_and_feasibility(self):
        graph = ox.load_graphml(DATA_DIR / "prishtina.graphml")
        configuration = json.loads((DATA_DIR / "phase_3_demands.json").read_text(encoding="utf-8"))
        saved_path = DATA_DIR.parent / "docs" / "bpr_results.json"
        saved = json.loads(saved_path.read_text(encoding="utf-8"))["prishtina"]["scenarios"]
        tolerance = DEFAULT_TOLERANCE
        iteration_budget = DEFAULT_MAX_ITERATIONS

        for name, scale in configuration["prishtina_scale"].items():
            with self.subTest(scenario=name):
                demands = []
                for od in configuration["prishtina_base_od"]:
                    demands.append((od["origin"], od["destination"], od["demand"] * scale))
                legacy = frank_wolfe(graph, demands, tolerance, iteration_budget)
                result = frank_wolfe(graph, demands, tolerance, iteration_budget, track_od_paths=True)
                self.assertEqual({field: value for field, value in result.items() if field != "group_paths"}, legacy)
                assert_tracked_paths(self, graph, demands, result)
                baseline = saved[name]
                self.assertAlmostEqual(result["initial_total_vehicle_hours"], baseline["total_vehicle_hours"])
                self.assertAlmostEqual(result["initial_average_travel_time_s"], baseline["average_travel_time_s"])
                self.assertEqual(result["assigned_demand"], baseline["assigned_demand"])
                self.assertEqual(result["initial_above_capacity_count"], baseline["above_capacity_edge_count"])

                initial = result["initial_edge_flows"]
                optimized = result["optimized_edge_flows"]
                active_initial = {edge: flow for edge, flow in initial.items() if flow > 0}
                saved_flows = {tuple(edge["edge"]): edge["flow"] for edge in baseline["edges"]}
                self.assertEqual(active_initial, saved_flows)
                assert_feasible_flows(self, graph, demands, initial)
                assert_feasible_flows(self, graph, demands, optimized)
                assert_terminal_gap(self, graph, demands, result)

                history = result["history"]
                self.assertEqual([row["iteration"] for row in history], list(range(result["iterations"] + 1)))
                self.assertAlmostEqual(history[0]["total_vehicle_hours"], result["initial_total_vehicle_hours"])
                self.assertAlmostEqual(history[-1]["total_vehicle_hours"], result["optimized_total_vehicle_hours"])
                for previous, current in zip(history, history[1:]):
                    self.assertLessEqual(current["total_vehicle_hours"], previous["total_vehicle_hours"] + 1e-8)
                    self.assertGreaterEqual(current["step_size"], 0)
                    self.assertLessEqual(current["step_size"], 1)
                    self.assertGreaterEqual(current["optimality_gap"], 0)
                if result["status"] == "iteration_limit":
                    self.assertEqual(result["iterations"], iteration_budget)
                    self.assertGreater(history[-1]["relative_gap"], tolerance)
                else:
                    self.assertIn(result["status"], ("converged", "initial_optimal"))
                    self.assertLessEqual(history[-1]["relative_gap"], tolerance)


if __name__ == "__main__":
    unittest.main()
