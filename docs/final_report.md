# Final verification and evaluation · Urban Traffic Optimizer

This document supports academic submission of the Prishtina case study. It records the model, the verified setup, and the final experiments. All OD demands are **simulated**. Road capacities and travel times are **estimates**, and reductions refer to the static model’s objective for one modeled hour.

## 1. Geographic and computational methodology

The study uses the saved OpenStreetMap snapshot retrieved on 26 November 2026. The final city graph contains **5,417 nodes and 11,532 directed edges**, 39 weakly connected components, and a largest strongly connected component of 5,141 nodes. The Dardania–Ulpiana teaching graph contains 16 nodes and 26 directed edges. Each road edge retains its ordered endpoints and parallel-edge key `(u, v, key)`, along with its geometry and free-flow time. One-way and parallel road examples were verified against the bundled candidate graph. [Road network and access decisions](phase_1.md) · [Data provenance and license](../data/README.md)

Dijkstra uses a priority queue and relaxes outgoing keyed edges. The predecessor chain stores the chosen edge key as well as the endpoints. This allows the same solver to calculate minimum free-flow paths and minimum marginal-cost paths. Unit and graph-based tests compare its exact keyed paths or their costs with independent NetworkX references. [Dijkstra implementation and examples](phase_2.md)

Capacities combine mapped lane and direction tags with per-lane parameters by class. The fallback assumed two lanes per motorway direction and one elsewhere where the case lacked usable lane information. It applied to 8,860 directed edges. For hourly flow \(x\), estimated capacity \(c\), and free-flow time \(t_0\), the ordinary BPR travel time is

\[
t(x)=t_0\big[1+0.15(x/c)^4\big].
\]

The system-optimal objective is \(F(x)=\sum_e x_e t_e(x_e)\), which is divided by 3,600 for vehicle-hours over the modeled hour. Its edge derivative is \(t_0[1+0.75(x/c)^4]\). The initial assignment puts each OD group’s demand on its free-flow path. Frank–Wolfe assigns that demand to marginal-cost shortest paths to find the auxiliary flow vector, then minimizes the system objective along the direction to that vector. The bisection line search checks both interval endpoints before testing an interior step. Convex combinations of feasible assignments preserve OD demand, nonnegative flows, and node balance. [Capacity estimates and BPR](phase_3.md) · [System-optimal formulation](phase_4.md)

Each history row records the objective and the Frank–Wolfe gap at the same iterate. The relative gap is the absolute gap divided by the current objective, evaluated in consistent units. The tolerance is **0.0001** with at most 500 updates. The hand-verifiable parallel-edge example moved from a 100/0 split to 50/50 in one update. Its objective moved from 6,900 to 6,056.25 vehicle-seconds, matching the analytical solution.

## 2. Application and review

Flask loads the bundled graph and estimates capacities at startup. The optimization API validates OD endpoints and demand before passing them to the computational model. The HTML, CSS, vanilla JavaScript and local Leaflet assets display the same network and initial/optimized edge values using stable edge IDs. Both panes use the same flow-to-capacity thresholds. For coincident geometry, the visible stroke reflects the highest utilization among the displayed directed edges and the popup exposes the individual keys. The API also records feasible route allocations during the same solver run, letting the browser display an individual OD group while keeping the aggregate metrics. [Group view](phase_6.md#individual-od-groups)

The code review checked geographic clipping, direction and key preservation, numeric validation, capacity provenance, units, request isolation and matching between API fields and displayed metrics. It also checked early termination in Dijkstra, the BPR derivative, the line-search boundary cases, node balance, and the independently calculated terminal Frank–Wolfe gap. Two numerical-range problems were reproduced using the real API. A finite demand outside the model’s representable range could overflow the accumulated travel-time objective or the optimality gap. The affected calculations now raise an overflow error handled by Flask as **HTTP 422**. A regression test covers both failure modes. The mathematical model and its results at the saved demands were preserved. [BPR range check](../bpr.py) · [Gap range check](../frank_wolfe.py) · [API tests](../tests/test_app.py)

The verified city, teaching and candidate GraphML files are included. The offline rebuild from the candidate produced byte-identical processed graphs in a temporary directory. Phase documentation now explains the bundled snapshot and distinguishes the Phase 5 JSON root from the current HTML root. Copied code excerpts were checked against the current sources, and the tables, local links and figure files were checked against saved outputs. [Flask API](phase_5.md) · [Interface and browser screenshots](phase_6.md)

## 3. Final experiments

The original low, moderate, and high requests came from the scenario API. Three additional fixed requests use verified node IDs on the same full city graph. They illustrate a local trip, concurrent demand on the western approach, and a mix of southern and hospital approaches. These are sensitivity cases using simulated inputs.

| Custom request | OD pairs and simulated veh/h |
| --- | --- |
| Dardania local | Bulevardi Bill Klinton / Robert Doll → Besa Imami / Robert Doll, 500 |
| Western approach | Lidhja e Pejës / Dervish Collaku → Agim Ramadani / Tringë Smajli, 850. Lidhja e Pejës / Hyrije Hana → Edmond Hoxha / Enver Maloku, 600. |
| Southern approach | Kadri Zeka / Rrafshi i Kosovës → Bill Klinton / Dëshmorët e Kombit / Eqrem Çabej, 700. Shkupi / Qendra Spitalore → Agim Ramadani / Tringë Smajli, 350. |

For each case, the evaluation sent one warm-up request and **seven timed requests** through Flask’s test client on the clean Linux x86-64 installation with Python 3.12.14. Times are medians of the API’s solver measurement. They exclude graph startup, request validation, and JSON serialization. The timings recorded here precede the addition of OD-route bookkeeping to the web response. Absolute timings depend on the execution environment. The recorded OD inputs, iteration histories and samples are available for reuse. [Evaluation script](../evaluate_project.py) · [Full-precision results and timings](final_evaluation.json)

| Scenario | Assigned vehicles | Vehicle-hours before → after | Mean seconds before → after | Directed edges over capacity | Reduction | Updates, status | Final relative gap | Median solver (s) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| Low | 700 | 59.138 → 59.138 | 304.14 → 304.14 | 0 → 0 | 0.000% | 0, initial criterion met | 0 | 0.292 |
| Moderate | 1,400 | 118.789 → 118.768 | 305.46 → 305.40 | 0 → 0 | 0.018% | 1, converged | 1.57 × 10⁻¹⁵ | 0.437 |
| High | 2,800 | 254.019 → 245.540 | 326.60 → 315.69 | 11 → 8 | 3.338% | 4, converged | 6.65 × 10⁻⁵ | 0.965 |
| Dardania local | 500 | 2.290 → 2.290 | 16.49 → 16.49 | 0 → 0 | 0.000% | 0, initial criterion met | 0 | 0.103 |
| Western approach | 1,450 | 139.641 → 135.682 | 346.69 → 336.87 | 7 → 0 | 2.835% | 1, converged | 2.00 × 10⁻¹⁴ | 0.252 |
| Southern approach | 1,050 | 62.445 → 62.262 | 214.10 → 213.47 | 2 → 2 | 0.293% | 7, converged | 9.01 × 10⁻⁵ | 0.719 |

All six cases met the stopping criterion. The script reconciled assigned demand and directed node balance for the initial and final flows, checked nonnegative edge flows and non-increasing objective histories, and matched the three previously saved cases. The high case saved **8.480 modeled vehicle-hours**. The southern case reduced the objective with two edges still over capacity. The optimized objective measures total system time, so the edge count is a separate diagnostic.

## 4. Representative changes in the high scenario

Values refer to one exact direction and edge key per row. Capacity and times are model estimates.

| Road | Directed edge ID | Capacity (veh/h) | Flow before → after (veh/h) | Utilization before → after | Time before → after (s) |
| --- | --- | ---: | ---: | ---: | ---: |
| Shkupi | `6264751459:2273716505:0` | 950 | 1,600.0 → 1,003.6 | 168.4% → 105.6% | 7.47 → 4.02 |
| Eqrem Çabej | `29675910:13668529505:0` | 1,900 | 1,680.0 → 900.3 | 88.4% → 47.4% | 3.31 → 3.06 |
| Rrethi i Flamurit | `1212551875:1212552393:0` | 2,850 | 1,600.0 → 820.3 | 56.1% → 28.8% | 3.70 → 3.65 |
| Rrethi i Spitalit | `6786799132:6786799085:0` | 2,850 | 0.0 → 779.7 | 0.0% → 27.4% | 2.68 → 2.68 |
| Xhevë Lladrovci | `6786799117:29675554:0` | 1,900 | 0.0 → 779.7 | 0.0% → 41.0% | 23.09 → 23.19 |

The selected Shkupi direction loses 596.4 veh/h of assigned flow and remains slightly above its estimated capacity. Other edges gain flow at lower utilization. These changes describe the aggregate network assignment. [High-demand maps](figures/frank_wolfe_prishtina_maps.png) · [Actual Shkupi popup](figures/phase_6_road_popup.png)

## 5. Verification and readiness

- A clean Python 3.12 virtual environment was created using the files eligible for repository inclusion. Dependency installation and `pip check` passed. Flask started from the included snapshot and served the HTML page, 11,532 road features, saved scenarios and a successful high-demand optimization over HTTP.
- **69 automated tests passed with zero skipped** in the clean installation, including the real-graph tests using the bundled candidate and both processed networks.
- Chromium 156 browser verification passed at 1366 × 768, 1440 × 900, 1920 × 1080 and 390 × 844. Checks covered real low, moderate, high and custom requests, coordinate snapping, synchronized maps, numbered shared markers, directed-edge inspection, loading and error recovery, and accessible controls. No unexpected browser or request errors were observed.
- All 14 scientific figures were checked at 300 dpi. The five browser screenshots were checked at their captured pixel dimensions. The academic phase evidence remains linked from the README.

The documented workflow was verified on Linux. The README gives Windows PowerShell commands using the virtual environment’s interpreter. [Installation, tests and reproduction](../README.md) · [Quoted source and browser evidence](phase_6.md)

## 6. Limitations and references

The study uses a fixed OSM snapshot and a bounded network. Boundary truncation, mapping completeness, simplified road access, and the omission of individual turn restrictions affect the routes. Static BPR costs approximate congestion and allow ratios above 1. The model does not simulate queues, signal timing, spillback, time-varying activity, or observed traffic operations. Estimated lane capacities, conventional BPR coefficients, and simulated OD demand are uncalibrated for Prishtina. Conclusions apply to the tested scenarios under these assumptions.

- Dijkstra, E. W. (1959). *A note on two problems in connexion with graphs*. [DOI](https://doi.org/10.1007/BF01386390)
- Frank, M. and Wolfe, P. (1956). *An algorithm for quadratic programming*. [DOI](https://doi.org/10.1002/nav.3800030109)
- U.S. Bureau of Public Roads (1964). *Traffic Assignment Manual*. Further capacity sources, including the *Highway Capacity Manual* and FHWA’s *Traffic Signal Timing Manual*, are cited in [Phase 3](phase_3.md).
- OpenStreetMap contributors. [Data attribution and ODbL](https://www.openstreetmap.org/copyright)
