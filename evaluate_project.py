"""Reproduce the final one-hour scenario evaluation through the Flask API."""

from collections import defaultdict
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import platform
from statistics import median

from app import create_app
from road_network import NETWORK_FILE


PROJECT_DIR = Path(__file__).resolve().parent
REPETITIONS = 7

CUSTOM_DEMANDS = {
    "dardania_local": [(13668486183, 13203303789, 500)],
    "western_approach": [(2253173887, 29675458, 850), (4144018817, 638878384, 600)],
    "southern_approach": [(606937197, 6778301804, 700), (11358466298, 29675458, 350)],
}

SELECTED_EDGES = {
    "Shkupi": "6264751459:2273716505:0",
    "Eqrem Çabej": "29675910:13668529505:0",
    "Rrethi i Flamurit": "1212551875:1212552393:0",
    "Rrethi i Spitalit": "6786799132:6786799085:0",
    "Xhevë Lladrovci": "6786799117:29675554:0",
}

SUMMARY_FIELDS = (
    "assigned_demand_veh_per_hour",
    "initial_total_vehicle_hours",
    "optimized_total_vehicle_hours",
    "initial_average_travel_time_s",
    "optimized_average_travel_time_s",
    "initial_above_capacity_count",
    "optimized_above_capacity_count",
    "improvement_percent",
    "iterations",
    "status",
    "final_relative_gap",
)


def request_assignment(client, pairs):
    response = client.post("/api/optimization", json={"od_pairs": pairs})
    result = response.get_json()
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}: {result}")
    return result


def verify_assignment(result, pairs):
    """Reconcile assigned demand and the two directed flow balances."""
    expected_balance = defaultdict(float)
    total_demand = 0.0
    for pair in pairs:
        demand = pair["demand_veh_per_hour"]
        total_demand += demand
        expected_balance[pair["origin"]["node_id"]] += demand
        expected_balance[pair["destination"]["node_id"]] -= demand
    if not isclose(result["assigned_demand_veh_per_hour"], total_demand, abs_tol=1e-8):
        raise ValueError("Assigned traffic differs from requested demand.")

    for field in ("initial_flow_veh_per_hour", "optimized_flow_veh_per_hour"):
        balance = defaultdict(float)
        for edge in result["edges"]:
            start, end, _ = map(int, edge["edge_id"].split(":"))
            flow = edge[field]
            if not isfinite(flow) or flow < 0:
                raise ValueError(f"Invalid flow on {edge['edge_id']}.")
            balance[start] += flow
            balance[end] -= flow
        for node in balance.keys() | expected_balance.keys():
            if not isclose(balance[node], expected_balance[node], rel_tol=0, abs_tol=1e-8):
                raise ValueError(f"Flow is not conserved at node {node}.")

    history = result["history"]
    for previous, current in zip(history, history[1:]):
        if current["total_vehicle_hours"] > previous["total_vehicle_hours"] + 1e-9:
            raise ValueError("System travel time increased along the recorded history.")


def compare_saved_baseline(name, summary, phase_4):
    saved = phase_4[name]
    for field in SUMMARY_FIELDS:
        if field == "assigned_demand_veh_per_hour":
            expected = saved["assigned_demand"]
        elif field == "final_relative_gap":
            expected = saved["history"][-1]["relative_gap"]
        else:
            expected = saved[field]
        actual = summary[field]
        if isinstance(expected, str):
            matches = actual == expected
        else:
            matches = isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10)
        if not matches:
            raise ValueError(f"{name} no longer matches Phase 4 for {field}.")


def main():
    app = create_app()
    client = app.test_client()
    scenarios = client.get("/api/scenarios").get_json()["scenarios"]
    cases = {scenario["name"]: scenario["od_pairs"] for scenario in scenarios}
    phase_4_file = PROJECT_DIR / "docs" / "frank_wolfe_results.json"
    phase_4 = json.loads(phase_4_file.read_text(encoding="utf-8"))["prishtina"]["scenarios"]

    for name, demands in CUSTOM_DEMANDS.items():
        cases[name] = []
        for origin, destination, demand in demands:
            cases[name].append({
                "origin": {"node_id": origin},
                "destination": {"node_id": destination},
                "demand_veh_per_hour": demand,
            })

    report = {
        "period_hours": 1,
        "demand_type": "simulated",
        "city_graph_sha256": sha256(NETWORK_FILE.read_bytes()).hexdigest(),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "repetitions": REPETITIONS,
        "warmups_per_scenario": 1,
        "timing": "Flask's solver execution_seconds, excluding graph startup, request validation and JSON serialization.",
        "scenarios": {},
    }
    for name, pairs in cases.items():
        warmup = request_assignment(client, pairs)
        verify_assignment(warmup, pairs)
        summary = {key: warmup[key] for key in SUMMARY_FIELDS}
        if name in phase_4:
            compare_saved_baseline(name, summary, phase_4)

        timings = []
        for _ in range(REPETITIONS):
            result = request_assignment(client, pairs)
            if any(result[field] != summary[field] for field in SUMMARY_FIELDS):
                raise ValueError(f"Repeated results differed for scenario {name}.")
            timings.append(result["execution_seconds"])

        summary["od_pairs"] = pairs
        summary["trial_seconds"] = timings
        summary["median_solver_seconds"] = median(timings)
        summary["history"] = warmup["history"]
        report["scenarios"][name] = summary
        print(f"{name}: {summary['status']}, {summary['iterations']} updates, "
              f"median {summary['median_solver_seconds']:.3f} s", flush=True)

        if name == "high":
            active_edges = {edge["edge_id"]: edge for edge in warmup["edges"]}
            report["high_scenario_edges"] = {}
            for road, edge_id in SELECTED_EDGES.items():
                report["high_scenario_edges"][road] = active_edges[edge_id]

    result_file = PROJECT_DIR / "docs" / "final_evaluation.json"
    result_file.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                           encoding="utf-8")
    print(f"Saved {result_file.relative_to(PROJECT_DIR)}")


if __name__ == "__main__":
    main()
