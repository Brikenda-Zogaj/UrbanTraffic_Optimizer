"""Dijkstra checks using manual routes and the saved OpenStreetMap graphs."""

from pathlib import Path
import sys
import unittest

import networkx as nx
import osmnx as ox

from dijkstra import dijkstra
from road_network import read_study_areas


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def add_road(graph, start, end, seconds, *, key=0):
    graph.add_edge(start, end, key=key, length=10 * seconds, travel_time=seconds)


class DijkstraTests(unittest.TestCase):
    def test_manual_example_replaces_an_earlier_label(self):
        graph = nx.MultiDiGraph()
        roads = [
            ("O", "A", 4),
            ("O", "B", 2),
            ("B", "A", 1),
            ("A", "C", 3),
            ("B", "C", 6),
            ("A", "D", 7),
            ("C", "D", 2),
            ("B", "D", 10),
        ]
        for start, end, seconds in roads:
            add_road(graph, start, end, seconds)

        route = dijkstra(graph, "O", "D")

        self.assertEqual(route["nodes"], ["O", "B", "A", "C", "D"])
        self.assertEqual(
            route["edges"], [("O", "B", 0), ("B", "A", 0), ("A", "C", 0), ("C", "D", 0)]
        )
        self.assertEqual(route["total_cost"], 8)
        self.assertEqual(route["distance_m"], 80)
        self.assertEqual(route["free_flow_time_s"], 8)
        reference_cost = nx.shortest_path_length(graph, "O", "D", weight="travel_time")
        self.assertEqual(route["total_cost"], reference_cost)

    def test_one_way_and_disconnected_destinations_are_unreachable(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 3)
        graph.add_node("isolated")

        self.assertIsNotNone(dijkstra(graph, "A", "B"))
        self.assertIsNone(dijkstra(graph, "B", "A"))
        self.assertIsNone(dijkstra(graph, "A", "isolated"))

    def test_parallel_edges_preserve_the_selected_key(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 15, key=0)
        add_road(graph, "A", "B", 4, key=7)
        add_road(graph, "B", "C", 2)

        route = dijkstra(graph, "A", "C")

        self.assertEqual(route["edges"], [("A", "B", 7), ("B", "C", 0)])
        self.assertEqual(route["total_cost"], 6)
        self.assertEqual(route["distance_m"], 60)
        self.assertEqual(route["free_flow_time_s"], 6)

    def test_equal_endpoints_return_an_empty_route(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 3)

        route = dijkstra(graph, "A", "A")

        self.assertEqual(route["nodes"], ["A"])
        self.assertEqual(route["edges"], [])
        self.assertEqual(route["total_cost"], 0)
        self.assertEqual(route["distance_m"], 0)
        self.assertEqual(route["free_flow_time_s"], 0)

    def test_custom_costs_change_the_route_without_changing_physical_totals(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 4)
        add_road(graph, "A", "B", 9, key=5)
        add_road(graph, "B", "C", 3)
        add_road(graph, "A", "C", 5)
        custom_costs = {
            ("A", "B", 0): 10,
            ("A", "B", 5): 1,
            ("B", "C", 0): 1,
            ("A", "C", 0): 8,
        }

        route = dijkstra(graph, "A", "C", edge_costs=custom_costs)

        self.assertEqual(route["nodes"], ["A", "B", "C"])
        self.assertEqual(route["edges"], [("A", "B", 5), ("B", "C", 0)])
        self.assertEqual(route["total_cost"], 2)
        self.assertEqual(route["distance_m"], 120)
        self.assertEqual(route["free_flow_time_s"], 12)

        def reference_weight(start, end, parallel_edges):
            return min(custom_costs[start, end, key] for key in parallel_edges)

        reference_cost = nx.shortest_path_length(graph, "A", "C", weight=reference_weight)
        self.assertEqual(route["total_cost"], reference_cost)
        default_route = dijkstra(graph, "A", "C")
        self.assertEqual(default_route["edges"], [("A", "C", 0)])
        self.assertEqual(default_route["total_cost"], 5)

    def test_zero_cost_loop_and_equal_queue_costs_are_valid(self):
        graph = nx.MultiDiGraph()
        intermediate = 2
        add_road(graph, "A", "A", 0)
        add_road(graph, "A", "B", 0)
        add_road(graph, "A", intermediate, 0)
        add_road(graph, intermediate, "D", 1)
        add_road(graph, "B", "D", 2)

        route = dijkstra(graph, "A", "D")

        self.assertEqual(route["edges"], [("A", intermediate, 0), (intermediate, "D", 0)])
        self.assertEqual(route["total_cost"], 1)

    def test_unknown_endpoint_raises_node_not_found(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 3)

        for origin, destination in (("missing", "B"), ("A", "missing")):
            with self.subTest(origin=origin, destination=destination):
                with self.assertRaises(nx.NodeNotFound):
                    dijkstra(graph, origin, destination)

    def test_invalid_default_travel_times_are_rejected(self):
        for invalid_cost in (-1, float("nan"), float("inf"), "invalid"):
            with self.subTest(cost=invalid_cost):
                graph = nx.MultiDiGraph()
                graph.add_edge("A", "B", length=25, travel_time=invalid_cost)

                with self.assertRaises(ValueError):
                    dijkstra(graph, "A", "B")

    def test_missing_cost_and_invalid_length_are_rejected(self):
        graph = nx.MultiDiGraph()
        graph.add_edge("A", "B", length=25)
        with self.assertRaises(ValueError):
            dijkstra(graph, "A", "B")

        graph.edges["A", "B", 0]["travel_time"] = 4
        graph.edges["A", "B", 0]["length"] = -25
        with self.assertRaises(ValueError):
            dijkstra(graph, "A", "B")

    def test_custom_costs_must_supply_valid_values_for_every_edge(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 2)
        add_road(graph, "C", "D", 3)
        with self.assertRaises(ValueError):
            dijkstra(graph, "A", "B", edge_costs={("A", "B", 0): 2})

        for invalid_cost in (-1, float("nan"), float("inf"), "invalid"):
            with self.subTest(cost=invalid_cost):
                custom_costs = {("A", "B", 0): 2, ("C", "D", 0): invalid_cost}
                with self.assertRaises(ValueError):
                    dijkstra(graph, "A", "B", edge_costs=custom_costs)

    def test_oversized_path_cost_does_not_hide_a_finite_alternative(self):
        graph = nx.MultiDiGraph()
        add_road(graph, "A", "B", 1)
        add_road(graph, "B", "C", 1)
        costs = {("A", "B", 0): sys.float_info.max, ("B", "C", 0): sys.float_info.max}

        with self.assertRaises(OverflowError):
            dijkstra(graph, "A", "C", edge_costs=costs)

        add_road(graph, "A", "C", 4)
        costs["A", "C", 0] = 4
        self.assertEqual(dijkstra(graph, "A", "C", edge_costs=costs)["total_cost"], 4)


class DijkstraOpenStreetMapTests(unittest.TestCase):
    def assert_route_matches_networkx(self, graph, origin, destination):
        route = dijkstra(graph, origin, destination)
        reference_cost = nx.shortest_path_length(graph, origin, destination, weight="travel_time")

        self.assertIsNotNone(route)
        self.assertEqual(route["nodes"][0], origin)
        self.assertEqual(route["nodes"][-1], destination)
        self.assertEqual(
            [(start, end) for start, end, _ in route["edges"]],
            list(zip(route["nodes"], route["nodes"][1:])),
        )
        distance = 0
        free_flow_time = 0
        for edge in route["edges"]:
            self.assertIn(edge, graph.edges)
            distance += graph.edges[edge]["length"]
            free_flow_time += graph.edges[edge]["travel_time"]
        self.assertAlmostEqual(route["total_cost"], reference_cost, places=8)
        self.assertAlmostEqual(route["distance_m"], distance, places=8)
        self.assertAlmostEqual(route["free_flow_time_s"], free_flow_time, places=8)

    @unittest.skipUnless(
        (DATA_DIR / "teaching_area.graphml").is_file(), "Local teaching GraphML is unavailable."
    )
    def test_dardania_ulpiana_matches_networkx(self):
        graph = ox.load_graphml(DATA_DIR / "teaching_area.graphml")
        _, properties = read_study_areas()["teaching_area"]
        self.assert_route_matches_networkx(graph, properties["origin"], properties["destination"])

    @unittest.skipUnless(
        (DATA_DIR / "prishtina.graphml").is_file(), "Local Prishtina GraphML is unavailable."
    )
    def test_prishtina_cross_city_and_parallel_pairs_match_networkx(self):
        graph = ox.load_graphml(DATA_DIR / "prishtina.graphml")
        pairs = [
            (5982988990, 639143639),  # Western study edge to Dëshmorët e Marecit
            (6347707215, 4089042136),  # Agim Osaj to Ismajl Maliqi and Qazim Bajraktari
            (2254738576, 2254738579),  # Parallel edges in the southwestern network
        ]
        for origin, destination in pairs:
            with self.subTest(origin=origin, destination=destination):
                self.assert_route_matches_networkx(graph, origin, destination)


if __name__ == "__main__":
    unittest.main()
