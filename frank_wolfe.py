"""System-optimal traffic assignment using Frank–Wolfe and the BPR model."""

from math import fsum, isclose, isfinite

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


def _auxiliary_assignment(graph, demands, marginal_costs, selected_paths=None):
    """Load positive OD demand on minimum marginal-cost paths."""
    auxiliary_flows = dict.fromkeys(marginal_costs, 0.0)
    for index, (origin, destination, demand) in enumerate(demands):
        if demand == 0 or origin == destination:
            continue
        path = dijkstra(graph, origin, destination, edge_costs=marginal_costs)
        if path is None:
            raise RuntimeError("A previously reachable OD pair became unreachable.")
        for edge in path["edges"]:
            auxiliary_flows[edge] += demand
        if selected_paths is not None:
            selected_paths[index] = tuple(path["edges"])
    return auxiliary_flows


def _update_route_flows(route_flows, selected_paths, demands, step_size):
    """Apply the accepted edge-flow step to the routes for each OD group."""
    for index, selected_path in selected_paths.items():
        # Zero-demand and same-node groups have no auxiliary road path.
        remaining_flows = {}
        for path, flow in route_flows[index].items():
            remaining = (1 - step_size) * flow
            if remaining > 0:
                remaining_flows[path] = remaining
        moved_flow = step_size * demands[index][2]
        if moved_flow > 0:
            remaining_flows[selected_path] = remaining_flows.get(selected_path, 0.0) + moved_flow
        route_flows[index] = remaining_flows


def _route_records(route_flows, demands, edge_flows):
    """Check group demand and rebuild exact directed-edge totals from routes."""
    records = []
    reconstructed = dict.fromkeys(edge_flows, 0.0)
    for index, (origin, destination, demand) in enumerate(demands):
        routes = route_flows[index]
        if not isclose(fsum(routes.values()), demand, rel_tol=1e-10, abs_tol=1e-12):
            raise RuntimeError(f"Tracked routes do not preserve demand for group {index + 1}.")
        group_records = []
        for path, flow in routes.items():
            if not isfinite(flow) or flow <= 0:
                raise RuntimeError(f"Tracked route flow is invalid for group {index + 1}.")
            current_node = origin
            for edge in path:
                start, end, _ = edge
                if start != current_node or edge not in reconstructed:
                    raise RuntimeError(f"Tracked route is disconnected for group {index + 1}.")
                reconstructed[edge] += flow
                current_node = end
            if current_node != destination:
                raise RuntimeError(f"Tracked route ends at the wrong node for group {index + 1}.")
            group_records.append({"edges": list(path), "flow": flow})
        records.append(group_records)

    for edge, expected_flow in edge_flows.items():
        if not isclose(reconstructed[edge], expected_flow, rel_tol=1e-10, abs_tol=1e-12):
            raise RuntimeError(f"Tracked routes do not match the aggregate flow on edge {edge}.")
    return records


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
    max_iterations=DEFAULT_MAX_ITERATIONS, edge_capacities=None, *, track_od_paths=False,
):
    """Return aggregate directed-edge flows and convergence history.

    OD rows are (origin, destination, vehicles/hour). Capacities default to
    the Phase 3 estimates. An optional complete mapping allows reuse of
    precomputed capacities. Invalid demand and positive unreachable demand
    return a status and message. Zero demand and same-node trips place no
    flow on edges. Enable track_od_paths to record the initial and final
    feasible path allocations for each input group.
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
    if track_od_paths:
        initial_route_flows = []
        for od in initial["od_results"]:
            routes = {}
            if od["demand"] > 0:
                routes[tuple(od["edges"])] = od["demand"]
            initial_route_flows.append(routes)
        current_route_flows = [routes.copy() for routes in initial_route_flows]

    for iteration in range(max_iterations + 1):
        marginal_costs = {}
        for edge, flow in current_flows.items():
            if flow == 0:
                marginal_costs[edge] = free_flow_times[edge]
            else:
                marginal_costs[edge] = marginal_travel_cost(
                    free_flow_times[edge], flow, capacities[edge]
                )

        selected_paths = {} if track_od_paths else None
        auxiliary_flows = _auxiliary_assignment(graph, demands, marginal_costs, selected_paths)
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
        if track_od_paths and step_size > 0:
            _update_route_flows(current_route_flows, selected_paths, demands, step_size)

    result = {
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
    if track_od_paths:
        initial_routes = _route_records(initial_route_flows, demands, initial_flows)
        optimized_routes = _route_records(current_route_flows, demands, current_flows)
        result["group_paths"] = []
        for index, (origin, destination, demand) in enumerate(demands):
            result["group_paths"].append({
                "group": index + 1,
                "origin": origin,
                "destination": destination,
                "demand": demand,
                "initial_routes": initial_routes[index],
                "optimized_routes": optimized_routes[index],
            })
    return result
