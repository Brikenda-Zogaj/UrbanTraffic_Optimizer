"""Estimate road capacity and load one hour of demand on free-flow paths."""

from collections.abc import Mapping
from math import isfinite
from numbers import Real

import networkx as nx

from dijkstra import dijkstra


ALPHA = 0.15
BETA = 4

# Effective vehicles per hour per lane. Urban values are 1,900 times an
# assumed effective availability factor, as documented in Chapter 4.3.
CAPACITY_PER_LANE = {
    "motorway": 2200,
    "motorway_link": 1140,
    "trunk": 1140,
    "trunk_link": 950,
    "primary": 950,
    "primary_link": 950,
    "secondary": 950,
    "secondary_link": 950,
    "tertiary": 760,
    "tertiary_link": 760,
    "residential": 665,
    "unclassified": 665,
    "living_street": 475,
    "service": 475,
}
DEFAULT_CAPACITY_PER_LANE = 665


def _nonnegative_number(value, name):
    if isinstance(value, Real) and not isinstance(value, bool) and value >= 0:
        try:
            if isfinite(value):
                return float(value)
        except OverflowError:
            pass
    raise ValueError(f"{name} must be a finite, nonnegative number.")


def _lane_count(value):
    """Read a single integer OSM lane tag, leaving ambiguous values unknown."""
    text = str(value).strip()
    if text.isdecimal():
        return int(text)
    return None


def estimate_directional_lanes(edge):
    """Return effective lanes for this directed edge and how they were obtained."""
    total = _lane_count(edge.get("lanes"))
    forward = _lane_count(edge.get("lanes:forward"))
    backward = _lane_count(edge.get("lanes:backward"))

    if edge.get("oneway"):
        # A mapped total belongs to this carriageway. OSMnx normalizes
        # reverse one-way ways, so a sole positive directional count is
        # usable when the total is absent.
        if total:
            return float(total), "oneway_total"
        if forward and not backward:
            return float(forward), "directional"
        if backward and not forward:
            return float(backward), "directional"
    else:
        if edge.get("reversed"):
            directional, opposite = backward, forward
        else:
            directional, opposite = forward, backward
        if directional:
            return float(directional), "directional"

        shared = _lane_count(edge.get("lanes:both_ways")) or 0
        if total and total > shared:
            remaining = total - shared
            if opposite is not None and opposite < remaining:
                return float(remaining - opposite), "inferred_from_opposite"
            if opposite is None:
                return remaining / 2, "split_total"

    if edge.get("highway") == "motorway":
        return 2.0, "assumed"
    return 1.0, "assumed"


def estimate_capacity(edge):
    """Return estimated vehicles per hour for one directed road segment."""
    lanes, _ = estimate_directional_lanes(edge)
    per_lane = CAPACITY_PER_LANE.get(edge.get("highway"), DEFAULT_CAPACITY_PER_LANE)
    return lanes * per_lane


def flow_to_capacity_ratio(flow, capacity):
    """Return the dimensionless ratio x/c; values above one are allowed."""
    flow = _nonnegative_number(flow, "Flow")
    capacity = _nonnegative_number(capacity, "Capacity")
    if capacity == 0:
        raise ValueError("Capacity must be positive.")
    return flow / capacity


def bpr_travel_time(free_flow_time, flow, capacity, alpha=ALPHA, beta=BETA):
    """Return the ordinary BPR travel time in seconds per vehicle."""
    free_flow_time = _nonnegative_number(free_flow_time, "Free-flow time")
    alpha = _nonnegative_number(alpha, "Alpha")
    beta = _nonnegative_number(beta, "Beta")
    if beta == 0:
        raise ValueError("Beta must be positive.")
    ratio = flow_to_capacity_ratio(flow, capacity)
    return free_flow_time * (1 + alpha * ratio ** beta)


def marginal_travel_cost(free_flow_time, flow, capacity, alpha=ALPHA, beta=BETA):
    """Return d[x*t(x)]/dx in seconds, for the later system-optimal objective."""
    free_flow_time = _nonnegative_number(free_flow_time, "Free-flow time")
    alpha = _nonnegative_number(alpha, "Alpha")
    beta = _nonnegative_number(beta, "Beta")
    if beta == 0:
        raise ValueError("Beta must be positive.")
    ratio = flow_to_capacity_ratio(flow, capacity)
    # Differentiating x*t(x) multiplies the congestion term by beta + 1.
    return free_flow_time * (1 + alpha * (beta + 1) * ratio ** beta)


def total_system_travel_time(edge_flows, edge_travel_times):
    """Return vehicle-hours for one hour of flow and edge times in seconds."""
    if edge_flows.keys() != edge_travel_times.keys():
        raise ValueError("Flow and travel-time mappings must have the same edge keys.")
    vehicle_seconds = 0.0
    for edge, flow in edge_flows.items():
        flow = _nonnegative_number(flow, "Flow")
        travel_time = _nonnegative_number(edge_travel_times[edge], "Travel time")
        vehicle_seconds += flow * travel_time
    if not isfinite(vehicle_seconds):
        raise OverflowError("The total system travel time exceeds floating-point range.")
    return vehicle_seconds / 3600


def average_travel_time(total_vehicle_hours, assigned_demand):
    """Return seconds per assigned vehicle in the one-hour period."""
    total_vehicle_hours = _nonnegative_number(total_vehicle_hours, "Total vehicle-hours")
    assigned_demand = _nonnegative_number(assigned_demand, "Assigned demand")
    if assigned_demand == 0:
        if total_vehicle_hours != 0:
            raise ValueError("Zero assigned demand requires zero total vehicle-hours.")
        return 0.0
    return total_vehicle_hours * 3600 / assigned_demand


def initial_assignment(graph, od_demands, edge_capacities=None):
    """Load OD groups on free-flow paths using estimated or supplied capacities."""
    if not isinstance(graph, nx.MultiDiGraph):
        raise TypeError("Initial assignment requires a directed NetworkX MultiDiGraph.")

    edge_flows = dict.fromkeys(graph.edges(keys=True), 0.0)
    if edge_capacities is None:
        edge_capacities = {}
        for start, end, key, edge in graph.edges(keys=True, data=True):
            edge_capacities[start, end, key] = estimate_capacity(edge)
    else:
        if not isinstance(edge_capacities, Mapping):
            raise TypeError("Custom capacities must be a mapping keyed by (u, v, key).")
        if edge_capacities.keys() != edge_flows.keys():
            raise ValueError("Custom capacities must cover all of the graph's exact edge keys.")
        validated_capacities = {}
        for edge, capacity in edge_capacities.items():
            flow_to_capacity_ratio(0, capacity)
            validated_capacities[edge] = float(capacity)
        edge_capacities = validated_capacities

    od_results = []
    assigned_demand = 0.0
    unassigned_demand = 0.0
    for origin, destination, demand in od_demands:
        demand = _nonnegative_number(demand, "OD demand")
        if origin not in graph:
            raise nx.NodeNotFound(f"Origin {origin!r} is not in the graph.")
        if destination not in graph:
            raise nx.NodeNotFound(f"Destination {destination!r} is not in the graph.")

        nodes = []
        edges = []
        if demand == 0:
            status = "zero_demand"
        elif origin == destination:
            status = "same_node"
            nodes = [origin]
            assigned_demand += demand
        else:
            path = dijkstra(graph, origin, destination)
            if path is None:
                status = "unreachable"
                unassigned_demand += demand
            else:
                status = "assigned"
                nodes = path["nodes"]
                edges = path["edges"]
                assigned_demand += demand
                for edge in edges:
                    edge_flows[edge] += demand

        od_results.append({
            "origin": origin,
            "destination": destination,
            "demand": demand,
            "status": status,
            "nodes": nodes,
            "edges": edges,
        })

    # All routes were chosen at free flow. Congested times are evaluated once,
    # after summing all OD contributions on each exact directed edge.
    edge_travel_times = {}
    for edge, flow in edge_flows.items():
        travel_time = graph.edges[edge].get("travel_time")
        edge_travel_times[edge] = bpr_travel_time(travel_time, flow, edge_capacities[edge])

    total_vehicle_hours = total_system_travel_time(edge_flows, edge_travel_times)
    return {
        "edge_flows": edge_flows,
        "edge_capacities": edge_capacities,
        "edge_travel_times": edge_travel_times,
        "od_results": od_results,
        "assigned_demand": assigned_demand,
        "unassigned_demand": unassigned_demand,
        "total_vehicle_hours": total_vehicle_hours,
        "average_travel_time_s": average_travel_time(total_vehicle_hours, assigned_demand),
    }
