"""Integration checks for downloaded, locally cached OpenStreetMap graphs."""

from datetime import datetime, timedelta
import unittest

import networkx as nx
import osmnx as ox

from report_network import verify_network, verify_teaching_area
from road_network import CANDIDATE_FILE, NETWORK_FILE, TEACHING_FILE, read_study_areas


@unittest.skipUnless(
    NETWORK_FILE.is_file() and TEACHING_FILE.is_file(),
    "The local Prishtina and teaching GraphML files have not been built.",
)
class PrishtinaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full_graph = ox.load_graphml(NETWORK_FILE)
        cls.teaching_graph = ox.load_graphml(TEACHING_FILE)
        cls.areas = read_study_areas()

    def test_verified_statistics_cover_all_directed_edges(self):
        for graph in (self.full_graph, self.teaching_graph):
            with self.subTest(area=graph.graph["study_area"]):
                stats = verify_network(graph)
                self.assertEqual(stats["nodes"], graph.number_of_nodes())
                self.assertEqual(stats["directed_edges"], graph.number_of_edges())
                self.assertEqual(sum(stats["edges_by_speed_source"].values()), stats["directed_edges"])
                self.assertEqual(sum(stats["edges_by_highway_class"].values()), stats["directed_edges"])
                self.assertGreater(stats["directed_edge_length_km"], 0)
                self.assertGreater(stats["largest_weak_component_nodes"], 1)
                self.assertNotIn("busway", stats["edges_by_highway_class"])

    def test_both_graphs_record_the_same_osm_retrieval(self):
        self.assertEqual(self.full_graph.graph["crs"].lower(), "epsg:4326")
        self.assertEqual(self.teaching_graph.graph["crs"], self.full_graph.graph["crs"])
        retrieved_at = self.full_graph.graph["osm_retrieved_at_utc"]
        self.assertEqual(datetime.fromisoformat(retrieved_at).utcoffset(), timedelta(0))
        self.assertEqual(self.teaching_graph.graph["osm_retrieved_at_utc"], retrieved_at)
        endpoint = self.full_graph.graph["osm_endpoint"]
        self.assertTrue(endpoint.startswith("https://"))
        self.assertEqual(self.teaching_graph.graph["osm_endpoint"], endpoint)
        self.assertEqual(self.full_graph.graph["network_type"], "drive")

    def test_teaching_area_has_two_directed_routes_inside_its_boundary(self):
        polygon, properties = self.areas["teaching_area"]
        self.assertEqual(self.teaching_graph.graph["study_polygon_wkt"], polygon.wkt)
        routes = verify_teaching_area(
            self.full_graph, self.teaching_graph, properties["origin"], properties["destination"]
        )
        self.assertEqual(len(routes), 2)
        self.assertNotEqual(routes[0], routes[1])
        for _, _, edge in self.teaching_graph.edges(data=True):
            self.assertTrue(polygon.covers(edge["geometry"]))

    def test_verified_access_restrictions_for_the_downloaded_snapshot(self):
        if self.full_graph.graph["osm_retrieved_at_utc"] != "2026-11-26T20:47:19+00:00":
            self.skipTest("The source access check applies to the November 26 snapshot.")
        restricted_edges = [
            edge for _, _, edge in self.full_graph.edges(data=True)
            if edge.get("access") == "no"
        ]
        self.assertEqual(len(restricted_edges), 5)
        for edge in restricted_edges:
            self.assertEqual(edge["osmid"], 1357075064)
            self.assertEqual(edge["motor_vehicle"], "yes")
        self.assertFalse(any(
            edge["osmid"] == 1293709015 for _, _, edge in self.full_graph.edges(data=True)
        ))

    @unittest.skipUnless(CANDIDATE_FILE.is_file(), "The original OSM candidate cache is unavailable.")
    def test_sample_one_way_and_existing_parallel_edges_match_raw_osm(self):
        raw_graph = ox.load_graphml(CANDIDATE_FILE)
        self.assertEqual(
            raw_graph.graph["osm_retrieved_at_utc"], self.full_graph.graph["osm_retrieved_at_utc"]
        )
        one_way_edges = [
            edge for _, _, edge in self.full_graph.edges(data=True) if edge["oneway"]
        ]
        self.assertTrue(one_way_edges, "Expected an OSM one-way road in urban Prishtina.")
        sample_edge = max(one_way_edges, key=lambda edge: len(edge["geometry"].coords))
        sample_way_id = sample_edge["osmid"]

        raw_segments = set()
        for start, end, edge in raw_graph.edges(data=True):
            if edge["osmid"] == sample_way_id and edge["oneway"]:
                start_node = raw_graph.nodes[start]
                end_node = raw_graph.nodes[end]
                raw_segments.add(((start_node["x"], start_node["y"]), (end_node["x"], end_node["y"])))
        coordinates = list(sample_edge["geometry"].coords)
        for start, end in zip(coordinates, coordinates[1:]):
            self.assertIn((start, end), raw_segments)

        polygon, _ = self.areas["prishtina"]
        inside_graph = ox.truncate.truncate_graph_polygon(raw_graph, polygon)
        for start, end in nx.DiGraph(inside_graph).edges:
            parallel_edges = inside_graph.get_edge_data(start, end)
            if len(parallel_edges) > 1:
                for key, edge in parallel_edges.items():
                    car_access = edge.get("access")
                    for tag in ("vehicle", "motor_vehicle", "motorcar"):
                        if tag in edge:
                            car_access = edge[tag]
                    if edge["highway"] == "busway" or car_access in {"no", "private"}:
                        continue
                    saved = self.full_graph.get_edge_data(start, end, key)
                    self.assertIsNotNone(saved, f"Missing raw parallel edge {(start, end, key)}")
                    self.assertEqual(saved["osmid"], edge["osmid"])
                    self.assertEqual(saved["oneway"], edge["oneway"])
                    self.assertEqual(saved["length"], edge["length"])


if __name__ == "__main__":
    unittest.main()
