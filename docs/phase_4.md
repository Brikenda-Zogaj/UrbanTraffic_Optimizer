# Chapter 4.4 · System-optimal assignment with Frank–Wolfe

## Purpose and objective

This phase redistributes the simulated demand from Phase 3 across the saved directed Prishtina road network. It minimizes the total time spent by all modeled vehicles in the one-hour period. Initial routes use free-flow travel time, and auxiliary routes use marginal costs. Dijkstra and BPR are reused directly.

Let \(x_e\) be the assigned flow in vehicles per hour, \(c_e\) the estimated capacity in the same units, and \(t_{0,e}\) the free-flow time in seconds. The ordinary BPR travel time and the objective are

\[
t_e(x_e) = t_{0,e}\left[1 + 0.15(x_e/c_e)^4\right],
\qquad
F(x) = \sum_e x_e t_e(x_e).
\]

The one-hour total in vehicle-hours is \(F(x)/3600\). The cost needed for system-optimal path selection is the derivative of the contribution from each edge:

\[
m_e(x_e) = \frac{d}{dx_e}\big[x_e t_e(x_e)\big]
          = t_e(x_e) + x_e t'_e(x_e)
          = t_{0,e}\left[1 + 0.75(x_e/c_e)^4\right].
\]

Ordinary time \(t_e\) describes one vehicle’s travel time. Marginal cost \(m_e\) also accounts for the extra time experienced by vehicles already using the edge. The implementation obtains both values from [the Phase 3 BPR code](../bpr.py). [Capacity assumptions](phase_3.md)

## Algorithm and code

**Initial assignment.** Load each positive-demand OD group onto its free-flow Dijkstra path. Preserve each exact directed edge identifier `(u, v, key)`, including parallel edges. Positive demand without a directed path returns `infeasible_demand` and gives the amount that could not be assigned. Malformed demand rows, invalid volumes, and unknown endpoints return `invalid_demand`. Valid zero demand leaves all edge flows at zero. Same-node trips count towards assigned demand and use no edges.

**Auxiliary assignment.** At the current flows \(x\), find a minimum marginal-cost path for each OD pair and assign that pair’s full demand to the path. Adding the paths gives the auxiliary flow vector \(y\). The search direction on each edge is \(d_e=y_e-x_e\).

```python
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
```

**Line search.** Along the direction, evaluate the derivative \(\sum_e d_e m_e(x_e+\lambda d_e)\). The derivative is nondecreasing because the BPR system objective is convex. If the derivative is nonnegative at 0, stay at 0. If it is nonpositive at 1, take the full step. Otherwise, bisect the interval for up to 40 steps to find its zero.

```python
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
```

**Flow update.** The update is \(x^{\mathrm{new}}=(1-\lambda)x+\lambda y\). For each OD pair, scale its current feasible path amounts by \(1-\lambda\) and add \(\lambda\) times its demand to the auxiliary path. This explains why the aggregate update preserves every pair’s demand, nonnegative flows and directed node balance. The objective and convergence calculations use the aggregate edge flows.

The web application enables `track_od_paths` to record that same convex update for each group. It starts with the exact initial Dijkstra path, retains the auxiliary path already found at each accepted step, and combines route shares only when their ordered directed edge keys match. Groups with identical endpoints keep separate allocations. The solver checks path continuity, demand per group, and agreement with every aggregate edge flow before returning the initial and final routes. These routes are the feasible decomposition produced by the solver run. [Group view](phase_6.md#individual-od-groups)

```python
def update_flows(current_flows, auxiliary_flows, step_size):
    """Take a convex combination of two feasible assignments."""
    step_size = _nonnegative_number(step_size, "Step size")
    if step_size > 1:
        raise ValueError("Step size must be at most one.")
    updated_flows = {}
    for edge, current_flow in current_flows.items():
        updated_flows[edge] = (1 - step_size) * current_flow + step_size * auxiliary_flows[edge]
    return updated_flows
```

### Convergence criterion

Since the auxiliary assignment minimizes the current linear objective over all feasible assignments, the absolute Frank–Wolfe gap is

\[
g(x) = \frac{1}{3600}\sum_e m_e(x_e)(x_e-y_e).
\]

In vehicle-hours, this gap bounds the difference between the current and optimal objective under the model. The relative gap divides it by the current total in vehicle-hours. If both objective and gap are zero, the relative gap is zero. The chosen tolerance is **0.0001**, or **0.01% of the current objective**, with at most **500 flow updates**. Each history row stores objective and gaps evaluated at the same flow state. Its step size is the step used to reach that state. The baseline row uses iteration 0 and step 0. The code checks for objective increases beyond a relative numerical allowance of \(10^{-12}\) with a one vehicle-hour floor for the scaling.

```python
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
```

A qualifying initial assignment returns `initial_optimal`; qualifying after an update returns `converged`. If the update limit is reached while the gap is still above tolerance, the status is `iteration_limit`. [Full implementation](../frank_wolfe.py)

The final review added a numerical-range check. An unrepresentable gap is reported as an overflow, which the Flask API handles as HTTP 422. [Final verification](final_report.md)

## Hand-verifiable parallel-road example

The two directed roads have identical 60 s free-flow times and capacity of 100 veh/h each. Both connect O to D and differ by their edge keys. With a demand of 100 veh/h, the free-flow tie gives the initial flows **100 and 0**. The loaded road has ordinary time 69 s and marginal cost 105 s. The other road has ordinary and marginal cost 60 s. The auxiliary assignment therefore puts all 100 vehicles on the second road. The direction is \((-100,100)\).

Along that direction the derivative vanishes at equal marginal costs. Because the road cost curves are identical and increasing at positive flows, this occurs at \(\lambda=0.5\), giving **50 and 50 veh/h**. Each road then has travel time 60.5625 s and marginal cost 62.8125 s. The implemented result matches the hand calculation.

| Measure | Initial | Optimized |
| --- | ---: | ---: |
| System objective over one hour (vehicle-seconds) | 6,900.00 | 6,056.25 |
| Total vehicle-hours | 1.916667 | 1.682292 |
| Absolute gap (vehicle-hours) | 1.25 | 0 |
| Mean travel time (s) | 69.0000 | 60.5625 |

Convergence took one update, with a **12.2283%** reduction in total travel time. [Parallel-road figure](figures/frank_wolfe_parallel_example.png)

## Dardania–Ulpiana teaching area

The same endpoints and five demand levels from Phase 3 were used. The report enumerates all **three simple directed edge paths** in this small graph, including a hybrid path in addition to the two routes previously discussed. Positive edge costs imply that a cycle cannot improve a path.

| Demand (veh/h) | Baseline and final total (vehicle-hours) | Robert Doll marginal cost (s) | Bill Klinton marginal cost (s) | Hybrid marginal cost (s) |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 0.000000 | 16.438 | 48.078 | 55.589 |
| 200 | 0.913309 | 16.445 | 48.078 | 55.590 |
| 500 | 2.290258 | 16.696 | 48.078 | 55.603 |
| 800 | 3.728108 | 18.129 | 48.078 | 55.676 |
| 1,200 | 6.050200 | 25.000 | 48.078 | 56.027 |

For every positive demand, the loaded Robert Doll path still minimizes marginal cost among all three paths. The auxiliary step gives the same flows and a zero gap. The original 800-vehicle multiple-OD example also meets the stopping criterion at initialization, at **3.232226 vehicle-hours**. Its three OD pairs have three, two and two simple paths respectively; each selected path minimizes its marginal cost. The JSON stores the checked paths and costs for both experiments.

## Prishtina experiments

The report verified each scenario’s initial demand, total and mean time, number of overloaded edges, exact active edge keys, capacities, flows and BPR times against Phase 3. All scenarios use the same saved OD pattern and one-hour period.

| Scenario | Assigned vehicles | Total vehicle-hours | Mean travel time (s) | Edges above capacity | Reduction | Updates | Status | Final relative gap | Runtime (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| Low | 700 | 59.137768 → 59.137768 | 304.137 → 304.137 | 0 → 0 | 0.0000% | 0 | Initial criterion met | 0 | 0.407 |
| Moderate | 1,400 | 118.789305 → 118.767723 | 305.458 → 305.403 | 0 → 0 | 0.0182% | 1 | Converged | 1.57 × 10⁻¹⁵ | 0.486 |
| High | 2,800 | 254.019195 → 245.539610 | 326.596 → 315.694 | 11 → 8 | 3.3382% | 4 | Converged | 6.647 × 10⁻⁵ | 1.149 |

Runtime is the measured wall-clock time for each solver call in one run on the cloud environment, including initial assignment and final gap evaluation. Graph loading, output writing and plotting are outside this timing. The high-demand gap fell from 0.18859 to 0.00006647 relative, with a non-increasing objective. The final absolute gap was about 0.01632 vehicle-hours, placing the model optimum between 245.52329 and 245.53961 vehicle-hours.

### Representative high-demand flow changes

| Directed edge | Exact edge key | Initial → optimized (veh/h) |
| --- | --- | ---: |
| Eqrem Çabej | `(29675910, 13668529505, 0)` | 1,680.0 → 900.3 |
| Rrethi i Flamurit | `(1212551875, 1212552393, 0)` | 1,600.0 → 820.3 |
| Rrethi i Spitalit | `(6786799132, 6786799085, 0)` | 0.0 → 779.7 |
| Xhevë Lladrovci | `(6786799117, 29675554, 0)` | 0.0 → 779.7 |

The improvement reflects lower total travel time across the network. The number of edges above estimated capacity is a diagnostic and can rise during an update even when the objective falls. Eight edges remain above estimated capacity in the final high scenario.

## Figures, results and verification

- [Parallel-road example before and after](figures/frank_wolfe_parallel_example.png)
- [Convergence across the three scenarios](figures/frank_wolfe_convergence.png)
- [High-demand traffic maps on one extent and flow scale](figures/frank_wolfe_prishtina_maps.png)
- [Baseline and optimized scenario comparison](figures/frank_wolfe_comparison.png)

All four figures were exported at 300 dpi. The [results JSON](frank_wolfe_results.json) preserves each experiment, timed solver call, objective and gap history, and exact directed edges active before or after optimization. Other edges have zero flow at both states and keep their free-flow time and their Phase 3 capacity. The solver’s Python result includes all directed edges.

All **56 tests passed**, with zero skipped. The 11 Phase 4 tests cover the analytical solution, marginal cost, direction and flow updates, both line-search endpoints, feasibility and convergence statuses. The real-data tests check teaching alternatives, all three saved baselines, objective nonincrease, node balance and final gaps using independent NetworkX marginal-cost shortest paths. Checksum comparisons confirmed preservation of the Phase 1–3 code, graphs, figures, documentation and tests. [Test suite](../tests/test_frank_wolfe.py)

Run the following commands from the repository root with the Phase 1 dependencies and saved GraphML files available.

```sh
python report_frank_wolfe.py
python -m unittest discover -s tests -v
```

## Limitations

Demand is simulated and capacities and BPR coefficients are uncalibrated assumptions. Fractional edge flows represent one-hour averages. BPR permits flow above estimated capacity and represents the resulting cost with a static curve. Queue spillback, signal cycles, and time-dependent congestion are outside this model. The optimization result has the same study boundary, road access rules and graph representation as Phases 1–3.
