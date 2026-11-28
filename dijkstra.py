"""Minimum-cost paths on the directed road network."""

from collections.abc import Mapping
from heapq import heappop, heappush
from itertools import count
from math import inf, isfinite
from numbers import Real

import networkx as nx


def _nonnegative_number(value, field, edge_id):
    """Require a finite, nonnegative numeric edge value."""
    if isinstance(value, Real) and not isinstance(value, bool) and value >= 0:
        try:
            number = float(value)
        except OverflowError:
            number = inf
        if isfinite(number):
            return number
    raise ValueError(f"Edge {edge_id!r} must have a finite, nonnegative {field}.")


def dijkstra(graph, origin, destination, edge_costs=None):
    """Return a minimum-cost path, or None if the destination is unreachable.

    Each edge must have length (metres) and travel_time (free-flow seconds).
    By default travel_time is the cost. Provide a mapping from (u, v, key)
    to numeric costs to use different weights. The mapping must cover every
    edge. The result contains nodes, edges, total_cost, distance_m, and
    free_flow_time_s. Unknown endpoints raise networkx.NodeNotFound. Invalid
    edge values raise ValueError. Totals outside floating-point range raise
    OverflowError.
    """
    if not isinstance(graph, nx.MultiDiGraph):
        raise TypeError("Dijkstra requires a directed NetworkX MultiDiGraph.")
    if origin not in graph:
        raise nx.NodeNotFound(f"Origin {origin!r} is not in the graph.")
    if destination not in graph:
        raise nx.NodeNotFound(f"Destination {destination!r} is not in the graph.")
    if edge_costs is not None and not isinstance(edge_costs, Mapping):
        raise TypeError("Custom edge costs must be a mapping keyed by (u, v, key).")

    # Validate before searching. Early stopping is valid only for nonnegative costs.
    costs = {}
    for start, end, key, edge in graph.edges(keys=True, data=True):
        edge_id = (start, end, key)
        _nonnegative_number(edge.get("length"), "length", edge_id)
        free_flow_time = _nonnegative_number(edge.get("travel_time"), "travel_time", edge_id)
        if edge_costs is None:
            costs[edge_id] = free_flow_time
        else:
            costs[edge_id] = _nonnegative_number(edge_costs.get(edge_id), "custom cost", edge_id)

    best_cost = {origin: 0.0}
    predecessor_edge = {}
    # Insertion order breaks ties without comparing node IDs.
    queue_order = count()
    queue = [(0.0, next(queue_order), origin)]

    while queue:
        current_cost, _, current_node = heappop(queue)
        if current_cost != best_cost[current_node]:
            continue  # A cheaper entry for this node was added later.
        if current_node == destination:
            break  # The cheapest remaining label is final.

        for start, end, key in graph.out_edges(current_node, keys=True):
            edge_id = (start, end, key)
            new_cost = current_cost + costs[edge_id]
            if end not in best_cost or new_cost < best_cost[end]:
                # Save the exact edge, even when several edges share both endpoints.
                best_cost[end] = new_cost
                predecessor_edge[end] = edge_id
                heappush(queue, (new_cost, next(queue_order), end))
    else:
        return None

    if not isfinite(best_cost[destination]):
        raise OverflowError("The minimum path cost exceeds floating-point range.")

    # Follow predecessor edges backwards, then put the route in travel order.
    nodes = [destination]
    edges = []
    current_node = destination
    while current_node != origin:
        edge_id = predecessor_edge[current_node]
        edges.append(edge_id)
        current_node = edge_id[0]
        nodes.append(current_node)
    nodes.reverse()
    edges.reverse()

    distance_m = 0.0
    free_flow_time_s = 0.0
    for start, end, key in edges:
        edge = graph.edges[start, end, key]
        distance_m += float(edge["length"])
        free_flow_time_s += float(edge["travel_time"])
    if not isfinite(distance_m) or not isfinite(free_flow_time_s):
        raise OverflowError("The path distance or free-flow time exceeds floating-point range.")

    return {
        "nodes": nodes,
        "edges": edges,
        "total_cost": best_cost[destination],
        "distance_m": distance_m,
        "free_flow_time_s": free_flow_time_s,
    }
