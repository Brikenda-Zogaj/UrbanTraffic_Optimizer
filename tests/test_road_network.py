"""Small in-memory cases for Phase 1. No network access is required."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import networkx as nx
import osmnx as ox
from shapely.geometry import LineString, box

from road_network import (
    build_teaching_graph,
    estimate_travel_times,
    save_network,
    simplify_network,
)


def make_graph(coordinates):
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node, (longitude, latitude) in coordinates.items():
        graph.add_node(node, x=longitude, y=latitude)
    return graph


def add_road(graph, start, end, way_id, **tags):
    attributes = {"osmid": way_id, "oneway": True, "highway": "residential", "length": 100.0}
    attributes.update(tags)
    return graph.add_edge(start, end, **attributes)


class TravelTimeTests(unittest.TestCase):
    def test_posted_speed_and_units(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0), 3: (0.002, 0)})
        add_road(graph, 1, 2, 10, maxspeed="36 km/h", lanes="2")
        add_road(graph, 2, 3, 11, maxspeed="25 mph")

        estimate_travel_times(graph)

        kilometres_per_hour = graph.edges[1, 2, 0]
        miles_per_hour = graph.edges[2, 3, 0]
        self.assertEqual(kilometres_per_hour["speed_source"], "posted")
        self.assertEqual(kilometres_per_hour["speed_kph"], 36)
        self.assertEqual(kilometres_per_hour["travel_time"], 10)
        self.assertEqual(kilometres_per_hour["maxspeed"], "36 km/h")
        self.assertEqual(kilometres_per_hour["lanes"], "2")
        self.assertEqual(miles_per_hour["speed_source"], "posted")
        self.assertAlmostEqual(miles_per_hour["speed_kph"], 40.2336)
        self.assertAlmostEqual(miles_per_hour["travel_time"], 360 / 40.2336)

    def test_class_median_counts_each_posted_way_once(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0), 3: (0.002, 0), 4: (0.003, 0)})
        add_road(graph, 1, 2, 10, maxspeed="20", oneway=False)
        add_road(graph, 2, 1, 10, maxspeed="20", oneway=False)
        add_road(graph, 2, 3, 10, maxspeed="20", oneway=False)
        add_road(graph, 3, 2, 10, maxspeed="20", oneway=False)
        add_road(graph, 3, 4, 11, maxspeed="40")
        add_road(graph, 4, 3, 12, maxspeed="signals")

        estimate_travel_times(graph)

        estimated = graph.edges[4, 3, 0]
        self.assertEqual(estimated["speed_source"], "class_median")
        self.assertEqual(estimated["speed_kph"], 30)
        self.assertEqual(estimated["travel_time"], 12)
        self.assertEqual(estimated["maxspeed"], "signals")
        self.assertNotIn("lanes", estimated)

    def test_class_without_observations_uses_fallback(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0)})
        add_road(graph, 1, 2, 10, highway="service")

        estimate_travel_times(graph)

        estimated = graph.edges[1, 2, 0]
        self.assertEqual(estimated["speed_source"], "fallback")
        self.assertGreater(estimated["speed_kph"], 0)
        self.assertAlmostEqual(estimated["travel_time"], 360 / estimated["speed_kph"])
        self.assertNotIn("maxspeed", estimated)

    def test_coincident_osm_nodes_can_have_zero_length(self):
        graph = make_graph({1: (0, 0), 2: (0, 0)})
        add_road(graph, 1, 2, 10, length=0, maxspeed="30")

        estimate_travel_times(graph)

        self.assertEqual(graph.edges[1, 2, 0]["travel_time"], 0)


class SimplificationTests(unittest.TestCase):
    def test_joined_one_way_segments_keep_curve_length_and_time(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0.001), 3: (0.002, 0)})
        add_road(graph, 1, 2, 10, maxspeed="36", length=120)
        add_road(graph, 2, 3, 10, maxspeed="36", length=150)
        estimate_travel_times(graph)

        simplified = simplify_network(graph)

        self.assertEqual(set(simplified), {1, 3})
        self.assertFalse(simplified.has_edge(3, 1))
        attributes = next(iter(simplified.get_edge_data(1, 3).values()))
        self.assertEqual(attributes["length"], 270)
        self.assertAlmostEqual(attributes["travel_time"], 27)
        self.assertEqual(list(attributes["geometry"].coords), [(0, 0), (0.001, 0.001), (0.002, 0)])
        self.assertEqual(set(graph), {1, 2, 3})

    def test_nodes_with_speed_or_lane_changes_are_kept(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0), 3: (0.002, 0), 4: (0.003, 0)})
        add_road(graph, 1, 2, 10, maxspeed="30", lanes="1")
        add_road(graph, 2, 3, 10, maxspeed="40", lanes="1")
        add_road(graph, 3, 4, 10, maxspeed="40", lanes="2")
        estimate_travel_times(graph)

        simplified = simplify_network(graph)

        self.assertEqual(set(simplified), {1, 2, 3, 4})
        self.assertEqual(simplified.edges[2, 3, 0]["maxspeed"], "40")
        self.assertEqual(simplified.edges[3, 4, 0]["lanes"], "2")

    def test_existing_parallel_edges_keep_their_identity(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0), 3: (0.002, 0), 4: (0.003, 0)})
        add_road(graph, 1, 2, 10)
        add_road(graph, 1, 2, 10)
        first = add_road(graph, 2, 3, 10, length=100)
        second = add_road(graph, 2, 3, 10, length=130)
        add_road(graph, 3, 4, 10)
        add_road(graph, 3, 4, 10)
        estimate_travel_times(graph)

        simplified = simplify_network(graph)

        self.assertEqual(set(simplified.edges(keys=True)), set(graph.edges(keys=True)))
        self.assertEqual(simplified.edges[2, 3, first]["length"], 100)
        self.assertEqual(simplified.edges[2, 3, second]["length"], 130)
        self.assertFalse(simplified.has_edge(3, 2))

    def test_isolated_directed_ring_is_retained(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0.001), 3: (0.002, 0)})
        add_road(graph, 1, 2, 10)
        add_road(graph, 2, 3, 10)
        add_road(graph, 3, 1, 10)
        estimate_travel_times(graph)

        simplified = simplify_network(graph)

        self.assertGreater(simplified.number_of_edges(), 0)
        self.assertTrue(nx.is_strongly_connected(simplified))
        self.assertAlmostEqual(sum(nx.get_edge_attributes(simplified, "length").values()), 300)


class TeachingAndStorageTests(unittest.TestCase):
    def test_teaching_subset_uses_only_edges_inside_polygon(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0.001), 3: (0.001, -0.001), 4: (0.002, 0)})
        add_road(graph, 1, 2, 10)
        add_road(graph, 2, 4, 11)
        add_road(graph, 1, 3, 12)
        add_road(graph, 3, 4, 13)
        outside_curve = LineString([(0, 0), (0.001, 0.004), (0.002, 0)])
        add_road(graph, 1, 4, 14, geometry=outside_curve)
        estimate_travel_times(graph)
        full_graph = simplify_network(graph)
        bounds = box(-0.001, -0.002, 0.003, 0.002)

        teaching = build_teaching_graph(full_graph, bounds, 1, 4)

        paths = {tuple(path) for path in nx.all_simple_paths(teaching, 1, 4)}
        self.assertEqual(paths, {(1, 2, 4), (1, 3, 4)})
        self.assertEqual(teaching.edges[1, 2, 0], full_graph.edges[1, 2, 0])
        self.assertTrue(full_graph.has_edge(1, 4))

    def test_parallel_edges_alone_do_not_create_two_distinct_node_routes(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0)})
        add_road(graph, 1, 2, 10)
        add_road(graph, 1, 2, 11)
        estimate_travel_times(graph)
        full_graph = simplify_network(graph)

        with self.assertRaises(ValueError):
            build_teaching_graph(full_graph, box(-0.001, -0.001, 0.002, 0.001), 1, 2)

    def test_graphml_round_trip_preserves_attributes_and_parallel_keys(self):
        graph = make_graph({1: (0, 0), 2: (0.001, 0)})
        geometry = LineString([(0, 0), (0.0005, 0.0002), (0.001, 0)])
        first = add_road(graph, 1, 2, 10, geometry=geometry, maxspeed="36", lanes="2")
        second = add_road(graph, 1, 2, 11, length=125, maxspeed="20")
        estimate_travel_times(graph)

        with TemporaryDirectory() as directory:
            graphml_path = Path(directory) / "network.graphml"
            save_network(graph, graphml_path)
            restored = ox.load_graphml(graphml_path)

        self.assertIsInstance(restored, nx.MultiDiGraph)
        self.assertEqual(set(restored.edges(keys=True)), {(1, 2, first), (1, 2, second)})
        attributes = restored.edges[1, 2, first]
        self.assertIs(attributes["oneway"], True)
        self.assertEqual(attributes["geometry"], geometry)
        self.assertEqual(attributes["lanes"], "2")
        self.assertEqual(attributes["speed_source"], "posted")
        self.assertIsInstance(attributes["speed_kph"], float)
        self.assertAlmostEqual(attributes["travel_time"], 10)


if __name__ == "__main__":
    unittest.main()
