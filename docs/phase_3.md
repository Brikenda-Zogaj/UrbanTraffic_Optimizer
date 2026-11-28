# Chapter 4.3 · BPR travel time and initial traffic assignment

## Purpose

Phase 3 estimates the capacity of each directed road segment, places simulated demand on the free-flow paths computed in Phase 2, and calculates the resulting congestion. The assignment is the baseline for later system-optimal optimization. It represents one hour using the saved 26 November 2026 OpenStreetMap network for Prishtina and the Phase 1 Dardania–Ulpiana teaching area.

## Estimating directed capacity

For an edge, estimated capacity is the effective number of lanes in its direction multiplied by the modeled hourly capacity per lane. The input **road class, direction and available lane tags** come from OpenStreetMap. The effective lane count can involve assumptions, and the per-lane figures are **model parameters**.

- On a one-way road, a usable total lane tag belongs to the one permitted direction. If the total is missing, a single usable directional count can provide the lane count. When both directional tags are positive and the total is missing, the model uses the class fallback because the original direction of a reverse one-way can be ambiguous after normalization.
- On a two-way way, OSMnx’s `reversed` flag indicates which of `lanes:forward` and `lanes:backward` applies to an edge. When only the opposite count is available, subtract it from a usable total after accounting for any mapped shared turn lanes. With a total and neither direction specified, split the remaining lanes equally. A three-lane total thus gives 1.5 effective lanes per direction as a capacity approximation.
- For missing, ambiguous, or unusable lane information, assume **two lanes per direction for motorways** and **one lane per direction elsewhere**. Parallel edges retain separate keys and capacities.

This produced 934 directed edges using one-way totals, 210 using explicit directional counts, 1,528 using a split total, and 8,860 using assumed lanes in the full graph. The saved graph contains no shared-turn lane tags, so the shared-lane adjustment was unavailable for this baseline. The results record the lane-count source for every active edge.

| Road class | Vehicles per hour per effective lane | Basis |
| --- | ---: | --- |
| Motorway | 2,200 | Fixed basic-freeway benchmark from the HCM relationship at 50 mph free-flow speed |
| Motorway links and trunk | 1,140 | 1,900 × 0.60 |
| Trunk links, primary and secondary, including their links | 950 | 1,900 × 0.50 |
| Tertiary and tertiary links | 760 | 1,900 × 0.40 |
| Residential, unclassified and other classes | 665 | 1,900 × 0.35 |
| Living streets and service roads | 475 | 1,900 × 0.25 |

The approach borrows the signal-capacity idea of multiplying a saturation flow by an effective availability factor. The HCM includes a reference saturation flow of 1,900 passenger cars per hour per lane under metro base conditions. The factors above are assigned by class for this study. They approximate increasingly interrupted operation and use one passenger-car equivalent per simulated vehicle. The fixed freeway benchmark and the urban factors are uncalibrated for Prishtina.

- Transportation Research Board (2022), *Highway Capacity Manual*, 7th ed., chapters 12 and 19, including the basic-freeway capacity relationship and the saturation-flow and effective-green capacity relationship. [National Academies Press](https://doi.org/10.17226/26432)
- Federal Highway Administration (2008), *Traffic Signal Timing Manual*, FHWA-HOP-08-024. [FHWA publication](https://ops.fhwa.dot.gov/publications/fhwahop08024/)
- OpenStreetMap Wiki, lane tagging conventions. [Total lanes](https://wiki.openstreetmap.org/wiki/Key:lanes) · [Directional lanes](https://wiki.openstreetmap.org/wiki/Key:lanes:forward)

### Source excerpt · Capacity from lane count

```python
def estimate_capacity(edge):
    """Return estimated vehicles per hour for one directed road segment."""
    lanes, _ = estimate_directional_lanes(edge)
    per_lane = CAPACITY_PER_LANE.get(edge.get("highway"), DEFAULT_CAPACITY_PER_LANE)
    return lanes * per_lane
```

`estimate_directional_lanes()` applies the tag rules above and returns the effective lane count and its source. `estimate_capacity()` multiplies that count by the per-lane class parameter. [Capacity and lane code](../bpr.py)

## Travel time and the system objective

For flow \(x\) in vehicles per hour, capacity \(c\) in vehicles per hour, and free-flow time \(t_0\) in seconds per vehicle, the standard BPR function is

\[
t(x) = t_0\left[1 + \alpha(x/c)^\beta\right],\qquad \alpha=0.15,\quad \beta=4.
\]

The parameters are the conventional starting values requested for this study. The ratio \(x/c\) is dimensionless. At zero flow the time is \(t_0\), and at capacity it is \(1.15t_0\). The historical formulation is from the U.S. Bureau of Public Roads, *Traffic Assignment Manual* (1964).

Over the one-hour period, the numerical value of each hourly edge flow corresponds to the number of vehicles using that edge. Total system travel time is \(\sum_e x_e t_e(x_e)/3600\) in vehicle-hours. Average travel time is that total converted to vehicle-seconds and divided by the number of assigned vehicles. Each trip can contribute time to several edges, but it appears only once in the denominator.

The marginal cost used by a later system-optimal step is the derivative of \(x\,t(x)\):

\[
m(x) = \frac{d[x\,t(x)]}{dx}
     = t(x) + x\,t'(x)
     = t_0\left[1 + \alpha(\beta+1)(x/c)^\beta\right].
\]

Marginal cost measures the increment in the system objective per additional vehicle. Ordinary travel time measures the time experienced by one vehicle. With \(t_0=10\) s and \(x=c\), they are 17.5 s and 11.5 s respectively. The common time conversion factor does not affect later path comparisons.

### Source excerpt · Ordinary and marginal cost formulas

```python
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
```

## Initial all-or-nothing assignment

Each positive-demand OD group with distinct endpoints is assigned in full to its minimum-time path from Dijkstra. The path uses the original free-flow weights. The algorithm adds the OD demand to each exact directed edge on that path. Only after all OD groups are loaded does the model evaluate BPR times. A second OD group can add flow to the same road, and its route is still chosen at free flow.

Zero demand adds no flow. Same-node demand is counted as assigned with zero road travel. Unreachable groups are listed separately as unassigned and excluded from the average. Invalid nodes and invalid demands raise errors. Assigned plus unassigned demand accounts for all input demand. Flow is conserved by node for each OD path and therefore for their sum.

### Source excerpt · Accumulating traffic and calculating BPR times

```python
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
```

## Dardania–Ulpiana results

The baseline uses the verified Phase 2 endpoints and selects **O → N11 → N6 → N3 → N1 → D**, via Robert Doll and Besa Imami. The four Robert Doll edges have mapped totals of two lanes each in their one-way direction, giving 1,900 veh/h each. The final Besa Imami edge has an assumed single lane in its direction and a capacity of 665 veh/h. The route's free-flow time is 16.438 s.

| Simulated demand and assigned flow on each route edge (veh/h) | Maximum edge \(x/c\) | Route BPR time (s) | Added time (s) |
| ---: | ---: | ---: | ---: |
| 0 | 0.000 | 16.438 | 0.000 |
| 200 | 0.301 | 16.440 | 0.001 |
| 500 | 0.752 | 16.490 | 0.052 |
| 800 | 1.203 | 16.776 | 0.338 |
| 1,200 | 1.805 | 18.151 | 1.712 |

At 1,200 veh/h, the Besa Imami edge rises from 0.843 to 2.183 s. Its high ratio has a limited effect on total route time because the segment is short. The separate verified alternative via Bulevardi Bill Klinton and Musa Tolaj remains at 48.078 s under these baseline loads, since its edges are unused. Assigning all 1,200 vehicles to that alternative would yield about 109.72 s. At the busiest tested baseline, the selected route's sum of marginal costs is about 25.00 s, below the alternative's 48.08 s. The two-path comparison therefore gives no modeled incentive to transfer traffic to this alternative at the tested demands. It does not evaluate all possible network redistributions.

For the shared-flow example, O → D contributes 500 veh/h, N11 → D contributes 200 veh/h, and N6 → N3 contributes 100 veh/h. **N6 → N3 carries 800 veh/h**, the sum of all three groups. Other shared edges carry 700 veh/h where only the first two groups overlap. All 800 vehicles are assigned, giving **3.232 vehicle-hours** and **14.545 s per vehicle**.

## Prishtina baseline scenarios

Five reachable OD pairs represent west-to-centre, west-to-east and Veternik and hospital-area approaches. They share 47 exact directed edges. The demand file lists the selected OSM node IDs, corridor descriptions and base volumes. The three scenarios scale the same pattern by 1, 2, and 4. All trip counts are simulated. [Scenario inputs](../data/phase_3_demands.json)

| Scenario | Assigned vehicles | Unassigned vehicles | Total vehicle-hours | Delay vehicle-hours | Mean travel time (s) | Highest \(x/c\) | Edges above capacity |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Low | 700 | 0 | 59.138 | 0.017 | 304.14 | 0.421 | 0 |
| Moderate | 1,400 | 0 | 118.789 | 0.548 | 305.46 | 0.842 | 0 |
| High | 2,800 | 0 | 254.019 | 17.537 | 326.60 | 1.684 | 11 |

In the high scenario, a one-lane section of Shkupi carries 1,600 veh/h against an estimated 950 veh/h. A flow-to-capacity ratio above one represents excess demand in the static model. The model does not simulate queues, signal cycles, spillback, or the number of vehicles physically discharged in that hour.

## Figures and reproducibility

- [BPR curve for a teaching-area edge](figures/bpr_curve.png)
- [Directed teaching graph with assigned flows and capacity](figures/bpr_teaching_flows.png)
- [Geographical Prishtina baseline distribution](figures/bpr_prishtina_distribution.png)
- [OD contributions to shared directed edges](figures/bpr_shared_flows.png)

The [results JSON](bpr_results.json) stores OD paths, counts and edge results by exact edge key. Unlisted edges have zero assigned flow and their travel time and marginal cost both equal the original free-flow time. Their capacities are reproducible from the saved graph and the capacity code. To regenerate the results and 300 dpi figures, run from the repository root with the Phase 1 dependencies and local GraphML files available.

```sh
python report_bpr.py
python -m unittest discover -s tests -v
```

## Verification and limitations

All **45 tests passed**, with zero skipped. The 16 Phase 3 tests cover BPR at zero, below, at and above capacity, invalid inputs, a finite-difference check of the marginal derivative, system totals and averages, shared flow conservation, direction and parallel keys, and the actual teaching and Prishtina graphs. The full-network check reruns the saved low, moderate, and high scenarios and checks the assigned flows and baseline metrics. The 29 Phase 1 and 2 tests also passed. A separate run reproduced the results JSON and all four 300 dpi figures byte for byte on the same environment. [Phase 3 tests](../tests/test_bpr.py)

Results inherit the Phase 1 boundary, access and free-flow assumptions. Estimated capacities depend strongly on the lane assumptions, especially where OSM has no usable counts. The fixed BPR coefficients and simulated demand are scenario inputs. The results describe a reproducible baseline under these assumptions.
