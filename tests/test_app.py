"""Exercise the Flask API against the saved Prishtina graph and thesis results."""

import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch

from app import create_app


PROJECT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_DIR / "data"
DOCS_DIR = PROJECT_DIR / "docs"

# A real residential road has two parallel links and two travel directions.
WEST_NODE = 2254738576
EAST_NODE = 2254738579
WEST_COORDINATES = (21.1267422, 42.6415455)
EAST_COORDINATES = (21.1280614, 42.6415988)
ISOLATED_COMPONENT_NODE = 1282710278


def node_endpoint(node):
    return {"node_id": node}


def coordinate_endpoint(longitude, latitude):
    return {"longitude": longitude, "latitude": latitude}


def od_pair(origin, destination, demand):
    return {"origin": origin, "destination": destination, "demand_veh_per_hour": demand}


@unittest.skipUnless(
    (DATA_DIR / "prishtina.graphml").is_file(), "Local Prishtina GraphML is unavailable."
)
class FlaskApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config["TESTING"] = True
        client = cls.app.test_client()
        network = client.get("/api/network").get_json()
        cls.network_ids = {feature["properties"]["edge_id"] for feature in network["features"]}
        scenarios = client.get("/api/scenarios").get_json()
        cls.scenarios = {scenario["name"]: scenario for scenario in scenarios["scenarios"]}

    def setUp(self):
        self.client = self.app.test_client()

    def post_pairs(self, pairs):
        return self.client.post("/api/optimization", json={"od_pairs": pairs})

    def assert_error(self, response, status_code):
        self.assertEqual(response.status_code, status_code, response.get_json())
        body = response.get_json()
        self.assertIn("error", body)
        self.assertIsInstance(body["error"], str)
        self.assertTrue(body["error"].strip())

    def assert_group_route_response(self, result):
        """Check that ordered group routes reproduce the aggregate API flows."""
        groups = result["group_routes"]
        pairs = result["od_pairs"]
        self.assertEqual(len(groups), len(pairs))
        for phase in ("initial", "optimized"):
            contributed_flows = {}
            for index, (group, pair) in enumerate(zip(groups, pairs), start=1):
                self.assertEqual(group["group"], index)
                demand = pair["demand_veh_per_hour"]
                self.assertEqual(group["demand_veh_per_hour"], demand)
                total_percentage = 0.0
                total_flow = 0.0
                for route in group[f"{phase}_routes"]:
                    flow = route["flow_veh_per_hour"]
                    percentage = route["demand_percentage"]
                    self.assertGreater(flow, 0)
                    self.assertAlmostEqual(percentage, 100 * flow / demand, places=7)
                    current_node = str(pair["origin"]["node_id"])
                    for edge_id in route["edge_ids"]:
                        self.assertIn(edge_id, self.network_ids)
                        start, end, _ = edge_id.split(":")
                        self.assertEqual(current_node, start)
                        current_node = end
                        contributed_flows[edge_id] = contributed_flows.get(edge_id, 0) + flow
                    self.assertEqual(current_node, str(pair["destination"]["node_id"]))
                    total_percentage += percentage
                    total_flow += flow
                self.assertAlmostEqual(total_percentage, 100, places=7)
                self.assertAlmostEqual(total_flow, demand, places=7)

            active_flows = {
                row["edge_id"]: row[f"{phase}_flow_veh_per_hour"] for row in result["edges"]
                if row[f"{phase}_flow_veh_per_hour"] > 0
            }
            self.assertEqual(contributed_flows.keys(), active_flows.keys())
            for edge_id, flow in active_flows.items():
                self.assertAlmostEqual(contributed_flows[edge_id], flow, places=7)

    def test_network_returns_actual_geojson_with_unique_directed_ids(self):
        response = self.client.get("/api/network")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_json)
        network = response.get_json()
        self.assertEqual(network["type"], "FeatureCollection")
        self.assertEqual(network["study_area"]["type"], "Polygon")
        west, south, east, north = network["bbox"]
        self.assertLess(west, east)
        self.assertLess(south, north)
        self.assertTrue(west <= WEST_COORDINATES[0] < east)
        self.assertTrue(south <= WEST_COORDINATES[1] < north)

        actual = {}
        for feature in network["features"]:
            self.assertEqual(feature["type"], "Feature")
            self.assertEqual(feature["geometry"]["type"], "LineString")
            self.assertGreaterEqual(len(feature["geometry"]["coordinates"]), 2)
            properties = feature["properties"]
            edge_id = properties["edge_id"]
            self.assertEqual(edge_id, f"{properties['u']}:{properties['v']}:{properties['key']}")
            self.assertEqual(feature["id"], edge_id)
            self.assertNotIn(edge_id, actual)
            self.assertIn("name", properties)
            self.assertTrue(properties["highway"])
            self.assertGreaterEqual(properties["length_m"], 0)
            self.assertGreaterEqual(properties["free_flow_time_s"], 0)
            self.assertGreater(properties["capacity_veh_per_hour"], 0)
            actual[edge_id] = feature

        saved_stats = json.loads((DOCS_DIR / "network_statistics.json").read_text(encoding="utf-8"))
        statistics = network["statistics"]
        self.assertEqual(statistics["directed_edges"], len(actual))
        self.assertEqual(statistics["directed_edges"], saved_stats["prishtina"]["directed_edges"])
        self.assertEqual(statistics["nodes"], saved_stats["prishtina"]["nodes"])
        forward = actual[f"{WEST_NODE}:{EAST_NODE}:0"]
        alternative = actual[f"{WEST_NODE}:{EAST_NODE}:1"]
        reverse = actual[f"{EAST_NODE}:{WEST_NODE}:0"]
        self.assertEqual(forward["geometry"]["coordinates"][0], list(WEST_COORDINATES))
        self.assertEqual(forward["geometry"]["coordinates"][-1], list(EAST_COORDINATES))
        self.assertEqual(reverse["geometry"]["coordinates"][0], list(EAST_COORDINATES))
        self.assertEqual(reverse["geometry"]["coordinates"][-1], list(WEST_COORDINATES))
        self.assertNotEqual(forward["geometry"], alternative["geometry"])

    def test_scenario_api_preserves_original_od_pairs_and_demands(self):
        response = self.client.get("/api/scenarios")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_json)
        configuration = json.loads((DATA_DIR / "phase_3_demands.json").read_text(encoding="utf-8"))
        payload = response.get_json()
        self.assertEqual(payload["period_hours"], configuration["period_hours"])
        self.assertEqual(payload["demand_type"], configuration["demand_type"])
        self.assertEqual(set(self.scenarios), {"low", "moderate", "high"})
        for name, total in (("low", 700), ("moderate", 1400), ("high", 2800)):
            with self.subTest(scenario=name):
                actual = self.scenarios[name]
                scale = configuration["prishtina_scale"][name]
                expected_pairs = []
                for saved in configuration["prishtina_base_od"]:
                    pair = od_pair(
                        node_endpoint(saved["origin"]), node_endpoint(saved["destination"]),
                        saved["demand"] * scale,
                    )
                    pair["description"] = saved["description"]
                    expected_pairs.append(pair)
                self.assertEqual(actual["total_demand_veh_per_hour"], total)
                self.assertEqual(actual["od_pairs"], expected_pairs)

    def test_custom_multiple_od_pairs_and_response_units(self):
        requests = [
            od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), 100),
            od_pair(node_endpoint(EAST_NODE), node_endpoint(WEST_NODE), 40),
        ]
        response = self.post_pairs(requests)
        self.assertEqual(response.status_code, 200, response.get_json())
        result = response.get_json()
        self.assertEqual(result["period_hours"], 1)
        self.assertEqual(result["assigned_demand_veh_per_hour"], 140)
        self.assertEqual(len(result["od_pairs"]), 2)
        self.assertEqual(result["od_pairs"][0]["origin"]["node_id"], WEST_NODE)
        self.assertEqual(result["od_pairs"][0]["origin"]["snap_distance_m"], 0)
        self.assertEqual(result["od_pairs"][1]["demand_veh_per_hour"], 40)
        self.assertTrue(math.isfinite(result["execution_seconds"]))
        self.assertGreaterEqual(result["execution_seconds"], 0)
        edges = {row["edge_id"]: row for row in result["edges"]}
        self.assertEqual(len(result["edges"]), len(edges))
        self.assertEqual(set(edges), self.network_ids)
        self.assertTrue(all("geometry" not in row for row in edges.values()))
        forward = edges[f"{WEST_NODE}:{EAST_NODE}:0"]
        alternative = edges[f"{WEST_NODE}:{EAST_NODE}:1"]
        reverse = edges[f"{EAST_NODE}:{WEST_NODE}:0"]
        self.assertEqual(forward["initial_flow_veh_per_hour"], 100)
        self.assertEqual(reverse["initial_flow_veh_per_hour"], 40)
        self.assertEqual(alternative["initial_flow_veh_per_hour"], 0)
        self.assertEqual(forward["capacity_veh_per_hour"], 665)
        self.assertAlmostEqual(forward["initial_flow_to_capacity_ratio"], 100 / 665)
        self.assertAlmostEqual(forward["initial_travel_time_s"], 12.9681104653 * (1 + 0.15 * (100 / 665) ** 4))
        vehicle_seconds = sum(
            row["initial_flow_veh_per_hour"] * row["initial_travel_time_s"] for row in edges.values()
        )
        self.assertAlmostEqual(result["initial_total_vehicle_hours"], vehicle_seconds / 3600)
        self.assertAlmostEqual(result["initial_average_travel_time_s"], vehicle_seconds / 140)
        self.assertAlmostEqual(result["final_relative_gap"], result["history"][-1]["relative_gap"])
        self.assert_group_route_response(result)
        self.assertEqual(result["group_routes"][0]["initial_routes"][0]["edge_ids"], [
            f"{WEST_NODE}:{EAST_NODE}:0",
        ])
        self.assertEqual(result["group_routes"][1]["initial_routes"][0]["edge_ids"], [
            f"{EAST_NODE}:{WEST_NODE}:0",
        ])

    def test_group_routes_keep_duplicate_od_rows_separate(self):
        pairs = [
            od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), demand)
            for demand in (60, 40)
        ]
        response = self.post_pairs(pairs)
        self.assertEqual(response.status_code, 200, response.get_json())
        result = response.get_json()
        self.assert_group_route_response(result)
        edge_id = f"{WEST_NODE}:{EAST_NODE}:0"
        groups = result["group_routes"]
        for group, demand in zip(groups, (60, 40)):
            expected = [{"edge_ids": [edge_id], "flow_veh_per_hour": demand, "demand_percentage": 100}]
            self.assertEqual(group["initial_routes"], expected)
            self.assertEqual(group["optimized_routes"], expected)

    def test_coordinates_snap_to_actual_road_node(self):
        longitude, latitude = WEST_COORDINATES
        response = self.post_pairs([
            od_pair(coordinate_endpoint(longitude + 0.00001, latitude), node_endpoint(EAST_NODE), 100)
        ])
        self.assertEqual(response.status_code, 200, response.get_json())
        resolved = response.get_json()["od_pairs"][0]
        self.assertEqual(resolved["origin"]["node_id"], WEST_NODE)
        self.assertEqual(resolved["origin"]["longitude"], longitude)
        self.assertEqual(resolved["origin"]["latitude"], latitude)
        self.assertGreater(resolved["origin"]["snap_distance_m"], 0)
        self.assertLess(resolved["origin"]["snap_distance_m"], 2)
        self.assertEqual(resolved["destination"]["node_id"], EAST_NODE)
        self.assertEqual(resolved["destination"]["longitude"], EAST_COORDINATES[0])
        self.assertEqual(resolved["destination"]["latitude"], EAST_COORDINATES[1])

    def test_missing_malformed_and_empty_requests(self):
        self.assert_error(self.client.post("/api/optimization"), 400)
        malformed = self.client.post("/api/optimization", data="{bad", content_type="application/json")
        self.assert_error(malformed, 400)
        for body in ({}, [], {"od_pairs": []}, {"od_pairs": "invalid"}, {"od_pairs": [None]}):
            with self.subTest(body=body):
                response = self.client.post("/api/optimization", json=body)
                self.assert_error(response, 400)

    def test_invalid_demands_are_rejected_before_solver(self):
        with patch("app.frank_wolfe") as solver:
            for demand in (-1, 0, "100", True, None, float("nan"), float("inf")):
                with self.subTest(demand=demand):
                    response = self.post_pairs([
                        od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), demand)
                    ])
                    self.assert_error(response, 400)
            solver.assert_not_called()

    def test_finite_demand_exceeding_numeric_range_returns_422(self):
        for demand in (6e63, 1e70):
            with self.subTest(demand=demand):
                response = self.post_pairs([
                    od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), demand)
                ])
                self.assert_error(response, 422)
                self.assertIn("numerical range", response.get_json()["error"])

    def test_unknown_node_bad_coordinates_and_same_node_are_rejected(self):
        invalid_pairs = [
            od_pair(node_endpoint(-1), node_endpoint(EAST_NODE), 100),
            od_pair(coordinate_endpoint(0, 0), node_endpoint(EAST_NODE), 100),
            od_pair(coordinate_endpoint(21.1357, 42.6948), node_endpoint(EAST_NODE), 100),
            od_pair(coordinate_endpoint(float("nan"), 42.65), node_endpoint(EAST_NODE), 100),
            od_pair(node_endpoint(WEST_NODE), coordinate_endpoint(*WEST_COORDINATES), 100),
        ]
        with patch("app.frank_wolfe") as solver:
            for pair in invalid_pairs:
                with self.subTest(pair=pair):
                    self.assert_error(self.post_pairs([pair]), 400)
            solver.assert_not_called()

    def test_unreachable_od_returns_422_for_whole_request(self):
        pairs = [
            od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), 100),
            od_pair(node_endpoint(WEST_NODE), node_endpoint(ISOLATED_COMPONENT_NODE), 40),
        ]
        with patch("app.frank_wolfe") as solver:
            self.assert_error(self.post_pairs(pairs), 422)
            solver.assert_not_called()

    def test_zero_improvement_and_iteration_limit_are_successes(self):
        response = self.post_pairs([od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), 100)])
        self.assertEqual(response.status_code, 200)
        zero = response.get_json()
        self.assertEqual(zero["status"], "initial_optimal")
        self.assertEqual(zero["improvement_percent"], 0)
        self.assertEqual(zero["iterations"], 0)
        self.assertEqual(zero["initial_total_vehicle_hours"], zero["optimized_total_vehicle_hours"])

        with patch.dict(self.app.config, {"OPTIMIZATION_MAX_ITERATIONS": 0}):
            response = self.post_pairs(self.scenarios["high"]["od_pairs"])
        self.assertEqual(response.status_code, 200)
        limited = response.get_json()
        self.assertEqual(limited["status"], "iteration_limit")
        self.assertEqual(limited["iterations"], 0)
        self.assertEqual(limited["assigned_demand_veh_per_hour"], 2800)
        self.assertGreater(limited["final_relative_gap"], 0)
        self.assertEqual(limited["initial_total_vehicle_hours"], limited["optimized_total_vehicle_hours"])
        self.assert_group_route_response(limited)
        for group in limited["group_routes"]:
            self.assertEqual(group["optimized_routes"], group["initial_routes"])

    def test_consecutive_requests_reuse_data_without_accumulating_flow(self):
        def request(demand):
            response = self.post_pairs([
                od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), demand)
            ])
            self.assertEqual(response.status_code, 200, response.get_json())
            result = response.get_json()
            result.pop("execution_seconds")
            return result

        with (
            patch("osmnx.load_graphml", side_effect=AssertionError("Graph was reloaded")),
            patch("app.estimate_capacity", side_effect=AssertionError("Capacity was recalculated")),
            patch("bpr.estimate_capacity", side_effect=AssertionError("Capacity was recalculated")),
        ):
            first = request(100)
            middle = request(600)
            repeated = request(100)

        self.assertEqual(first["assigned_demand_veh_per_hour"], 100)
        self.assertEqual(middle["assigned_demand_veh_per_hour"], 600)
        self.assertNotEqual(first["initial_total_vehicle_hours"], middle["initial_total_vehicle_hours"])
        self.assertEqual(first, repeated)

    def test_unexpected_optimizer_errors_return_json_500(self):
        with (
            patch("app.frank_wolfe", side_effect=RuntimeError("internal optimizer detail")),
            patch.object(self.app.logger, "exception"),
        ):
            response = self.post_pairs([
                od_pair(node_endpoint(WEST_NODE), node_endpoint(EAST_NODE), 100)
            ])
        self.assert_error(response, 500)
        self.assertNotIn("internal optimizer detail", response.get_json()["error"])

    def test_all_saved_scenarios_match_phase_4_results(self):
        report_path = DOCS_DIR / "frank_wolfe_results.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        for name, saved in report["prishtina"]["scenarios"].items():
            with self.subTest(scenario=name):
                response = self.post_pairs(self.scenarios[name]["od_pairs"])
                self.assertEqual(response.status_code, 200, response.get_json())
                result = response.get_json()
                self.assert_group_route_response(result)
                self.assertEqual(result["assigned_demand_veh_per_hour"], saved["assigned_demand"])
                self.assertEqual(result["status"], saved["status"])
                self.assertEqual(result["iterations"], saved["iterations"])
                for field in (
                    "initial_total_vehicle_hours", "optimized_total_vehicle_hours",
                    "initial_average_travel_time_s", "optimized_average_travel_time_s",
                    "initial_above_capacity_count", "optimized_above_capacity_count",
                    "improvement_percent",
                ):
                    self.assertAlmostEqual(result[field], saved[field], places=8)
                self.assertAlmostEqual(result["final_relative_gap"], saved["history"][-1]["relative_gap"])
                self.assertEqual(len(result["history"]), len(saved["history"]))
                for actual_row, saved_row in zip(result["history"], saved["history"]):
                    for field in ("iteration", "total_vehicle_hours", "step_size", "optimality_gap", "relative_gap"):
                        self.assertAlmostEqual(actual_row[field], saved_row[field], places=8)

                actual = {row["edge_id"]: row for row in result["edges"]}
                self.assertEqual(set(actual), self.network_ids)
                reported_active_ids = set()
                for expected in saved["edges"]:
                    edge_id = ":".join(str(part) for part in expected["edge"])
                    reported_active_ids.add(edge_id)
                    row = actual[edge_id]
                    for phase in ("initial", "optimized"):
                        expected_flow = expected[f"{phase}_flow"]
                        self.assertAlmostEqual(row[f"{phase}_flow_veh_per_hour"], expected_flow)
                        self.assertAlmostEqual(row[f"{phase}_travel_time_s"], expected[f"{phase}_travel_time_s"])
                        self.assertAlmostEqual(
                            row[f"{phase}_flow_to_capacity_ratio"], expected_flow / expected["capacity"]
                        )
                    self.assertAlmostEqual(row["capacity_veh_per_hour"], expected["capacity"])
                actual_active_ids = {
                    edge_id for edge_id, row in actual.items()
                    if row["initial_flow_veh_per_hour"] > 0 or row["optimized_flow_veh_per_hour"] > 0
                }
                self.assertEqual(actual_active_ids, reported_active_ids)
                if name == "high":
                    shkupi = "6264751459:2273716505:0"
                    initial_contributions = {}
                    for group in result["group_routes"]:
                        for route in group["initial_routes"]:
                            if shkupi in route["edge_ids"]:
                                initial_contributions[group["group"]] = route["flow_veh_per_hour"]
                    self.assertEqual(initial_contributions, {3: 720, 4: 480, 5: 400})


if __name__ == "__main__":
    unittest.main()
