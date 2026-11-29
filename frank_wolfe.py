"""System-optimal traffic assignment using Frank–Wolfe and the BPR model."""

from math import fsum, isfinite

import networkx as nx

from bpr import (
    _nonnegative_number,
    average_travel_time,
    bpr_travel_time,
    initial_assignment,
    marginal_travel_cost,
    total_system_travel_time,
)
from dijkstra import dijkstra


DEFAULT_TOLERANCE = 1e-4
DEFAULT_MAX_ITERATIONS = 500


def calculate_search_direction(current_flows, auxiliary_flows):
    """Return the edge-by-edge direction from current to auxiliary flows."""
    direction = {}
    for edge, current_flow in current_flows.items():
        direction[edge] = auxiliary_flows[edge] - current_flow
    return direction


def line_search(current_flows, direction, free_flow_times, capacities):
    """Minimize the BPR system objective over steps in [0, 1]."""
    changed_edges = [edge for edge, change in direction.items() if change != 0]

    def slope(step):
        # By the chain rule, each edge contributes its marginal cost times
        # its flow change. The derivative is nondecreasing along this line.
        terms = []
        for edge in changed_edges:
            flow = current_flows[edge] + step * direction[edge]
            cost = marginal_travel_cost(free_flow_times[edge], flow, capacities[edge])
            terms.append(direction[edge] * cost)
        return fsum(terms)

    if slope(0) >= 0:
        return 0.0
    if slope(1) <= 0:
        return 1.0

    lower = 0.0
    upper = 1.0
    for _ in range(40):
        midpoint = (lower + upper) / 2
        derivative = slope(midpoint)
        if derivative == 0:
            return midpoint
        if derivative < 0:
            lower = midpoint
        else:
            upper = midpoint
    return (lower + upper) / 2


def update_flows(current_flows, auxiliary_flows, step_size):
    """Take a convex combination of two feasible assignments."""
    step_size = _nonnegative_number(step_size, "Step size")
    if step_size > 1:
        raise ValueError("Step size must be at most one.")
    updated_flows = {}
    for edge, current_flow in current_flows.items():
        updated_flows[edge] = (1 - step_size) * current_flow + step_size * auxiliary_flows[edge]
    return updated_flows


def _auxiliary_assignment(graph, demands, marginal_costs):
    """Load positive OD demand on minimum marginal-cost paths."""
    auxiliary_flows = dict.fromkeys(marginal_costs, 0.0)
    for origin, destination, demand in demands:
        if demand == 0 or origin == destination:
            continue
        path = dijkstra(graph, origin, destination, edge_costs=marginal_costs)
        if path is None:
            raise RuntimeError("A previously reachable OD pair became unreachable.")
        for edge in path["edges"]:
            auxiliary_flows[edge] += demand
    return auxiliary_flows


def _measure_assignment(flows, free_flow_times, capacities):
    """Evaluate ordinary travel times and the one-hour system objective."""
    travel_times = {}
    for edge, flow in flows.items():
        if flow == 0:
            travel_times[edge] = free_flow_times[edge]
        else:
            travel_times[edge] = bpr_travel_time(free_flow_times[edge], flow, capacities[edge])
    return travel_times, total_system_travel_time(flows, travel_times)


def frank_wolfe(
    graph, od_demands, tolerance=DEFAULT_TOLERANCE,
    max_iterations=DEFAULT_MAX_ITERATIONS, edge_capacities=None,
):
    """Return aggregate directed-edge flows and convergence history.

    OD rows are (origin, destination, vehicles/hour). Capacities default to
    the Phase 3 estimates. An optional complete mapping allows reuse of
    precomputed capacities. Invalid demand and positive unreachable demand
    return a status and message. Zero demand and same-node trips place no
    flow on edges.
    """
    if not isinstance(graph, nx.MultiDiGraph):
        raise TypeError("Frank–Wolfe requires a directed NetworkX MultiDiGraph.")
    tolerance = _nonnegative_number(tolerance, "Relative gap tolerance")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 0:
        raise ValueError("The maximum number of iterations must be a nonnegative integer.")

    demands = []
    try:
        for origin, destination, demand in od_demands:
            demand = _nonnegative_number(demand, "OD demand")
            if origin not in graph or destination not in graph:
                raise ValueError(f"OD pair {(origin, destination)!r} contains an unknown node.")
            demands.append((origin, destination, demand))
    except (TypeError, ValueError) as error:
        return {"status": "invalid_demand", "message": str(error)}

    initial = initial_assignment(graph, demands, edge_capacities=edge_capacities)
    if initial["unassigned_demand"] > 0:
        return {
            "status": "infeasible_demand",
            "message": "At least one positive-demand OD pair has no directed path.",
            "assigned_demand": initial["assigned_demand"],
            "unassigned_demand": initial["unassigned_demand"],
        }

    capacities = initial["edge_capacities"]
    initial_flows = initial["edge_flows"]
    initial_times = initial["edge_travel_times"]
    initial_total = initial["total_vehicle_hours"]
    free_flow_times = nx.get_edge_attributes(graph, "travel_time")

    assigned_demand = initial["assigned_demand"]
    current_flows = initial_flows.copy()
    travel_times = initial_times
    total = initial_total
    history = []
    step_size = 0.0

    for iteration in range(max_iterations + 1):
        marginal_costs = {}
        for edge, flow in current_flows.items():
            if flow == 0:
                marginal_costs[edge] = free_flow_times[edge]
            else:
                marginal_costs[edge] = marginal_travel_cost(
                    free_flow_times[edge], flow, capacities[edge]
                )

        auxiliary_flows = _auxiliary_assignment(graph, demands, marginal_costs)
        direction = calculate_search_direction(current_flows, auxiliary_flows)

        # A linear minimum over the feasible set bounds how far the current
        # convex objective can be from optimality. Divide by 3600 for veh-h.
        try:
            gap = fsum(-change * marginal_costs[edge] for edge, change in direction.items()) / 3600
        except ValueError as error:
            # fsum raises ValueError when opposite infinite terms occur.
            raise OverflowError("The optimality gap exceeds floating-point range.") from error
        if not isfinite(gap):
            raise OverflowError("The optimality gap exceeds floating-point range.")
        numerical_tolerance = 1e-12 * max(1.0, total)
        if gap < -numerical_tolerance:
            raise RuntimeError("The marginal-cost assignment gave a negative optimality gap.")
        gap = max(0.0, gap)
        relative_gap = gap / total if total > 0 else 0.0
        history.append({
            "iteration": iteration,
            "total_vehicle_hours": total,
            "step_size": step_size,
            "optimality_gap": gap,
            "relative_gap": relative_gap,
        })
        if relative_gap <= tolerance:
            status = "initial_optimal" if iteration == 0 else "converged"
            break
        if iteration == max_iterations:
            status = "iteration_limit"
            break

        step_size = line_search(current_flows, direction, free_flow_times, capacities)
        current_flows = update_flows(current_flows, auxiliary_flows, step_size)
        travel_times, updated_total = _measure_assignment(current_flows, free_flow_times, capacities)
        if updated_total > total + numerical_tolerance:
            raise RuntimeError("The line search increased total system travel time.")
        total = updated_total

    return {
        "initial_edge_flows": initial_flows,
        "optimized_edge_flows": current_flows,
        "initial_edge_travel_times": initial_times,
        "optimized_edge_travel_times": travel_times,
        "edge_capacities": capacities,
        "assigned_demand": assigned_demand,
        "initial_total_vehicle_hours": initial_total,
        "optimized_total_vehicle_hours": total,
        "initial_average_travel_time_s": average_travel_time(initial_total, assigned_demand),
        "optimized_average_travel_time_s": average_travel_time(total, assigned_demand),
        "initial_above_capacity_count": sum(flow > capacities[edge] for edge, flow in initial_flows.items()),
        "optimized_above_capacity_count": sum(flow > capacities[edge] for edge, flow in current_flows.items()),
        "improvement_percent": 100 * (initial_total - total) / initial_total if initial_total > 0 else 0.0,
        "iterations": iteration,
        "status": status,
        "history": history,
    }
