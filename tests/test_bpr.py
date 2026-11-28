"""Check BPR calculations, lane assumptions and free-flow initial assignment."""

import json
from pathlib import Path
import unittest

import networkx as nx
import osmnx as ox

from bpr import (
    average_travel_time,
    bpr_travel_time,
    estimate_capacity,
    estimate_directional_lanes,
    flow_to_capacity_ratio,
    initial_assignment,
    marginal_travel_cost,
    total_system_travel_time,
)


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


class BPRFormulaTests(unittest.TestCase):
    def test_zero_below_equal_and_above_capacity(self):
        examples = [
            (0, 0.0, 60.0, 60.0),
            (500, 0.5, 60.5625, 62.8125),
            (1000, 1.0, 69.0, 105.0),
            (1500, 1.5, 105.5625, 287.8125),
        ]
        for flow, ratio, time, marginal_cost in examples:
            with self.subTest(flow=flow):
                self.assertAlmostEqual(flow_to_capacity_ratio(flow, 1000), ratio)
                self.assertAlmostEqual(bpr_travel_time(60, flow, 1000), time)
                self.assertAlmostEqual(marginal_travel_cost(60, flow, 1000), marginal_cost)

    def test_marginal_cost_is_derivative_of_flow_times_travel_time(self):
        flow = 500
        change = 0.01
        below = flow - change
        above = flow + change
        time_below = bpr_travel_time(80, below, 1000, alpha=0.25, beta=2)
        time_above = bpr_travel_time(80, above, 1000, alpha=0.25, beta=2)
        numerical_derivative = (above * time_above - below * time_below) / (2 * change)
        marginal_cost = marginal_travel_cost(80, flow, 1000, alpha=0.25, beta=2)

        self.assertAlmostEqual(bpr_travel_time(80, flow, 1000, alpha=0.25, beta=2), 85)
        self.assertAlmostEqual(marginal_cost, 95)
        self.assertAlmostEqual(marginal_cost, numerical_derivative, places=6)

    def test_invalid_formula_inputs_are_rejected(self):
        invalid_arguments = [
            (-60, 200, 1000, 0.15, 4),
            (60, -200, 1000, 0.15, 4),
            (60, 200, 0, 0.15, 4),
            (60, 200, float("inf"), 0.15, 4),
            (60, 200, 1000, -0.15, 4),
            (60, 200, 1000, 0.15, 0),
            (60, 200, 1000, 0.15, -4),
            (60, float("nan"), 1000, 0.15, 4),
        ]
        for formula in (bpr_travel_time, marginal_travel_cost):
            for arguments in invalid_arguments:
                with self.subTest(formula=formula.__name__, arguments=arguments):
                    with self.assertRaises(ValueError):
                        formula(*arguments)

        with self.assertRaises(ValueError):
            flow_to_capacity_ratio(100, 0)
        with self.assertRaises(ValueError):
            flow_to_capacity_ratio(-100, 1000)

    def test_system_and_average_time_have_correct_units(self):
        flows = {("A", "B", 0): 50, ("A", "B", 1): 25, ("B", "A", 0): 0}
        travel_times = {("A", "B", 0): 60, ("A", "B", 1): 120, ("B", "A", 0): 150}

        total_vehicle_hours = total_system_travel_time(flows, travel_times)

        self.assertAlmostEqual(total_vehicle_hours, 6000 / 3600)
        self.assertAlmostEqual(average_travel_time(total_vehicle_hours, 75), 80)
        self.assertEqual(average_travel_time(0, 0), 0)

    def test_missing_edge_times_and_invalid_totals_are_rejected(self):
        with self.assertRaises(ValueError):
            total_system_travel_time({("A", "B", 0): 50}, {})
        with self.assertRaises(ValueError):
            total_system_travel_time({("A", "B", 0): 50}, {("A", "B", 0): -60})
        with self.assertRaises(ValueError):
            average_travel_time(2, -50)
        with self.assertRaises(ValueError):
            average_travel_time(2, 0)


class CapacityTests(unittest.TestCase):
    def test_one_way_and_two_way_lane_totals(self):
        one_way = {"highway": "secondary", "oneway": True, "lanes": "3"}
        two_way = {"highway": "primary", "oneway": False, "lanes": "3"}

        self.assertEqual(estimate_directional_lanes(one_way), (3, "oneway_total"))
        self.assertEqual(estimate_capacity(one_way), 2850)
        self.assertEqual(estimate_directional_lanes(two_way), (1.5, "split_total"))
        self.assertEqual(estimate_capacity(two_way), 1425)

    def test_shared_turning_lane_is_excluded_from_directional_capacity(self):
        edge = {"highway": "secondary", "oneway": False, "lanes": "3", "lanes:both_ways": "1"}

        self.assertEqual(estimate_directional_lanes(edge), (1, "split_total"))
        self.assertEqual(estimate_capacity(edge), 950)

    def test_observed_directional_tags_take_precedence(self):
        forward = {
            "highway": "secondary",
            "oneway": False,
            "reversed": False,
            "lanes": "4",
            "lanes:forward": "3",
            "lanes:backward": "1",
        }
        backward = {**forward, "reversed": True}

        self.assertEqual(estimate_directional_lanes(forward), (3, "directional"))
        self.assertEqual(estimate_capacity(forward), 2850)
        self.assertEqual(estimate_directional_lanes(backward), (1, "directional"))
        self.assertEqual(estimate_capacity(backward), 950)

    def test_infers_directional_count_from_total_and_opposite_tag(self):
        edge = {
            "highway": "secondary",
            "oneway": False,
            "reversed": True,
            "lanes": "4",
            "lanes:forward": "3",
        }

        self.assertEqual(estimate_directional_lanes(edge), (1, "inferred_from_opposite"))
        self.assertEqual(estimate_capacity(edge), 950)

    def test_missing_or_unusable_lane_tags_use_class_assumptions(self):
        residential = {"highway": "residential", "oneway": False, "lanes": "unknown"}
        motorway = {"highway": "motorway", "oneway": True}

        self.assertEqual(estimate_directional_lanes(residential), (1, "assumed"))
        self.assertEqual(estimate_capacity(residential), 665)
        self.assertEqual(estimate_directional_lanes(motorway), (2, "assumed"))
        self.assertEqual(estimate_capacity(motorway), 4400)


class InitialAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.graph = nx.MultiDiGraph()
        roads = [
            ("A", "B", 0, 60),
            ("A", "B", 1, 20),
            ("B", "C", 0, 40),
            ("A", "C", 0, 70),
        ]
        for start, end, key, seconds in roads:
            self.graph.add_edge(
                start, end, key=key, length=100, travel_time=seconds,
                highway="residential", oneway=True,
            )

    def test_directed_keyed_flows_aggregate_over_free_flow_paths(self):
        demands = [
            ("A", "C", 750), ("A", "B", 250), ("B", "C", 150),
            ("C", "A", 25), ("C", "C", 40), ("A", "C", 0),
        ]
        original_attributes = dict(self.graph.edges["A", "B", 1])

        result = initial_assignment(self.graph, demands)

        expected_flows = {
            ("A", "B", 0): 0, ("A", "B", 1): 1000, ("B", "C", 0): 900, ("A", "C", 0): 0,
        }
        self.assertEqual(result["edge_flows"], expected_flows)
        self.assertEqual(result["edge_capacities"], dict.fromkeys(expected_flows, 665))
        self.assertEqual(result["assigned_demand"], 1190)
        self.assertEqual(result["unassigned_demand"], 25)
        self.assertEqual(
            [pair["status"] for pair in result["od_results"]],
            ["assigned", "assigned", "assigned", "unreachable", "same_node", "zero_demand"],
        )
        self.assertEqual(result["od_results"][0]["edges"], [("A", "B", 1), ("B", "C", 0)])

        congested_ab = 20 * (1 + 0.15 * (1000 / 665) ** 4)
        congested_bc = 40 * (1 + 0.15 * (900 / 665) ** 4)
        expected_total = (1000 * congested_ab + 900 * congested_bc) / 3600
        self.assertAlmostEqual(result["edge_travel_times"]["A", "B", 1], congested_ab)
        self.assertEqual(result["edge_travel_times"]["A", "B", 0], 60)
        self.assertAlmostEqual(result["total_vehicle_hours"], expected_total)
        self.assertAlmostEqual(result["average_travel_time_s"], expected_total * 3600 / 1190)
        self.assertEqual(self.graph.edges["A", "B", 1], original_attributes)

    def test_zero_demand_keeps_free_flow_times(self):
        result = initial_assignment(self.graph, [("A", "C", 0)])

        self.assertEqual(result["assigned_demand"], 0)
        self.assertEqual(result["unassigned_demand"], 0)
        self.assertEqual(result["total_vehicle_hours"], 0)
        self.assertEqual(result["average_travel_time_s"], 0)
        self.assertEqual(result["edge_flows"], dict.fromkeys(self.graph.edges, 0))
        self.assertEqual(result["edge_travel_times"], nx.get_edge_attributes(self.graph, "travel_time"))

    def test_invalid_demands_and_nodes_are_rejected(self):
        for demand in (-1, float("nan"), float("inf"), "invalid"):
            with self.subTest(demand=demand):
                with self.assertRaises(ValueError):
                    initial_assignment(self.graph, [("A", "C", demand)])
        with self.assertRaises(nx.NodeNotFound):
            initial_assignment(self.graph, [("A", "missing", 0)])


class BPROpenStreetMapTests(unittest.TestCase):
    @unittest.skipUnless(
        (DATA_DIR / "teaching_area.graphml").is_file(), "Local teaching GraphML is unavailable."
    )
    def test_teaching_area_preserves_shared_directed_flows(self):
        graph = ox.load_graphml(DATA_DIR / "teaching_area.graphml")
        origin = 13668486183
        destination = 13203303789
        node_11 = 6277452352
        node_6 = 2857068306
        node_3 = 1388845958
        result = initial_assignment(
            graph, [(origin, destination, 500), (node_11, destination, 200), (node_6, node_3, 100)]
        )

        self.assertEqual(result["assigned_demand"], 800)
        self.assertEqual(result["unassigned_demand"], 0)
        self.assertEqual(result["edge_flows"][origin, node_11, 0], 500)
        self.assertEqual(result["edge_flows"][node_11, node_6, 0], 700)
        self.assertEqual(result["edge_flows"][node_6, node_3, 0], 800)
        self.assertEqual(result["edge_capacities"][node_6, node_3, 0], 1900)
        self.assertGreater(result["average_travel_time_s"], 0)

    @unittest.skipUnless(
        (DATA_DIR / "prishtina.graphml").is_file(), "Local Prishtina GraphML is unavailable."
    )
    def test_city_assignment_keeps_real_parallel_segments_separate(self):
        graph = ox.load_graphml(DATA_DIR / "prishtina.graphml")
        origin, destination = 2254738576, 2254738579
        result = initial_assignment(graph, [(origin, destination, 900)])
        selected = (origin, destination, 0)
        other = (origin, destination, 1)

        self.assertEqual(len(result["edge_flows"]), graph.number_of_edges())
        self.assertEqual(result["assigned_demand"], 900)
        self.assertEqual(result["edge_flows"][selected], 900)
        self.assertEqual(result["edge_flows"][other], 0)
        self.assertEqual(result["edge_capacities"][selected], 665)
        self.assertGreater(result["edge_travel_times"][selected], graph.edges[selected]["travel_time"])
        self.assertEqual(result["edge_travel_times"][other], graph.edges[other]["travel_time"])

    @unittest.skipUnless(
        (DATA_DIR / "prishtina.graphml").is_file(), "Local Prishtina GraphML is unavailable."
    )
    def test_saved_city_scenarios_scale_shared_flows_and_match_report(self):
        graph = ox.load_graphml(DATA_DIR / "prishtina.graphml")
        configuration = json.loads((DATA_DIR / "phase_3_demands.json").read_text(encoding="utf-8"))
        report_path = DATA_DIR.parent / "docs" / "bpr_results.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        saved_scenarios = report["prishtina"]["scenarios"]
        base_demands = configuration["prishtina_base_od"]
        scales = configuration["prishtina_scale"]
        self.assertEqual(len(base_demands), 5)
        self.assertEqual(scales, {"low": 1, "moderate": 2, "high": 4})
        self.assertEqual(report["osm_retrieved_at_utc"], graph.graph["osm_retrieved_at_utc"])

        base_flows = None
        for scenario in ("low", "moderate", "high"):
            with self.subTest(scenario=scenario):
                scale = scales[scenario]
                demands = []
                for od in base_demands:
                    demands.append((od["origin"], od["destination"], od["demand"] * scale))
                assignment = initial_assignment(graph, demands)
                saved = saved_scenarios[scenario]
                self.assertEqual(assignment["assigned_demand"], 700 * scale)
                self.assertEqual(assignment["unassigned_demand"], 0)
                self.assertEqual(assignment["assigned_demand"], saved["assigned_demand"])
                self.assertEqual(assignment["unassigned_demand"], saved["unassigned_demand"])

                flows = assignment["edge_flows"]
                if base_flows is None:
                    base_flows = flows
                self.assertEqual(flows, {edge: flow * scale for edge, flow in base_flows.items()})
                active_flows = {edge: flow for edge, flow in flows.items() if flow > 0}
                flows_from_paths = {}
                path_counts = {}
                for od in assignment["od_results"]:
                    self.assertEqual(od["status"], "assigned")
                    for edge in od["edges"]:
                        flows_from_paths[edge] = flows_from_paths.get(edge, 0) + od["demand"]
                        path_counts[edge] = path_counts.get(edge, 0) + 1
                self.assertEqual(active_flows, flows_from_paths)
                self.assertEqual(sum(count > 1 for count in path_counts.values()), 47)
                self.assertEqual(active_flows, {tuple(row["edge"]): row["flow"] for row in saved["edges"]})
                shkupi_edge = (6264751459, 2273716505, 0)
                self.assertEqual(active_flows[shkupi_edge], 400 * scale)

                total_vehicle_seconds = 0
                for edge, flow in active_flows.items():
                    free_flow = graph.edges[edge]["travel_time"]
                    capacity = assignment["edge_capacities"][edge]
                    total_vehicle_seconds += flow * free_flow * (1 + 0.15 * (flow / capacity) ** 4)
                total_hours = assignment["total_vehicle_hours"]
                average_seconds = assignment["average_travel_time_s"]
                self.assertAlmostEqual(total_hours, total_vehicle_seconds / 3600)
                self.assertAlmostEqual(average_seconds, total_vehicle_seconds / (700 * scale))
                self.assertAlmostEqual(total_hours, saved["total_vehicle_hours"])
                self.assertAlmostEqual(average_seconds, saved["average_travel_time_s"])


if __name__ == "__main__":
    unittest.main()
