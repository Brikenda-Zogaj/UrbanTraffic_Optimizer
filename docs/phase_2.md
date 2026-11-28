# Chapter 4.2 · Dijkstra’s algorithm

## Role in traffic assignment

Dijkstra finds a minimum-cost directed path between an origin and a destination in the road network prepared in Phase 1. This phase uses the free-flow travel time in seconds as the cost. The same function accepts a mapping from directed edge identifiers to numerical costs. A later traffic assignment step can supply updated marginal costs through that mapping. The function is a computational component of the traffic model.

## Graph and implementation

The input is a NetworkX `MultiDiGraph`. Each directed edge has a key, so `(u, v, key)` identifies a specific road segment even when several share the same endpoints. The function checks that both endpoints exist and that every edge has finite, nonnegative inputs. It also checks the free-flow time and length when custom costs are supplied, because both physical totals are part of the result.

The priority queue stores the best known cost at the origin, initially zero. Each iteration pops the lowest queued cost. Entries made obsolete by a later improvement are skipped. If the destination is popped with its current best cost, the search is complete. With nonnegative costs, a later path through a node still waiting in the queue cannot improve that destination cost.

### Source excerpt 1 · Queue and relaxation

```python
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
```

Relaxation means checking whether continuing through an outgoing edge lowers the best known cost to its endpoint. On an improvement, the code records the **edge key as well as the endpoints**. A counter breaks queue ties without requiring node identifiers to be comparable.

### Source excerpt 2 · Exact path reconstruction

```python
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
```

The predecessor chain is followed from the destination back to the origin. The function then reverses both lists and sums the original physical attributes on the selected edges. This gives the distance in metres and the free-flow time in seconds. The total cost is the value minimized by the queue. With the default weights it equals the free-flow time. With custom weights the physical totals are still calculated from the same selected edges. See the [full implementation](../dijkstra.py).

An unreachable destination returns `None`. An origin equal to the destination returns that single node, an empty edge list, and zero totals. Unknown endpoints raise `networkx.NodeNotFound`. Missing, negative, or nonfinite edge values raise `ValueError`. A custom cost mapping must provide a cost for every directed edge using its exact key.

## Hand-worked example

In the [weighted example](figures/dijkstra_example.png), the number on each arrow is its cost in seconds. The values below are the best labels updated when each node is settled.

| Settled node | Settled cost (s) | Labels updated |
| --- | ---: | --- |
| O | 0 | A = 4, B = 2 |
| B | 2 | A = 3, C = 8, D = 12 |
| A | 3 | C = 6, D = 10 |
| C | 6 | D = 8 |
| D | 8 | Destination reached |

Following the predecessors yields **O → B → A → C → D**, with total cost **2 + 1 + 3 + 2 = 8 s**.

## Dardania–Ulpiana case study

The experiment uses the saved Phase 1 teaching graph and the endpoints recorded in [study_areas.geojson](../data/study_areas.geojson). The origin is OSM node `13668486183` at Bulevardi Bill Klinton and Robert Doll. The destination is OSM node `13203303789` at Besa Imami and Robert Doll. The program reads these IDs, executes Dijkstra, and obtains the path and its totals from the returned edges.

| Path | Length (m) | Free-flow time (s) |
| --- | ---: | ---: |
| Calculated path via Robert Doll and Besa Imami | 180.306598 | 16.438242 |
| Previously verified alternative via Bulevardi Bill Klinton, Musa Tolaj, and Besa Imami | 426.620017 | 48.078104 |

The calculated path is **O → N11 → N6 → N3 → N1 → D**. It matches the expected Robert Doll route. Its five directed edges have OSM node IDs and keys recorded in the [saved result](dijkstra_result.json). The map plots the stored geometry for those exact edges. The schematic uses the same labels and shows the free-flow weight on each directed edge.

- [Directed teaching graph with the calculated path](figures/dijkstra_teaching_graph.png) · 300 dpi
- [Geographical map with the calculated route](figures/dijkstra_teaching_map.png) · 300 dpi

## Tests and verification

The full suite passed **29 tests** with zero skipped, including all 16 Phase 1 tests. The Phase 2 tests cover the manual graph, one-way roads, parallel edges, unreachable and identical endpoints, custom costs, invalid inputs, and real OSM routes. The real-data tests independently compare minimum costs and check that the reported edge keys and totals agree with the graph.

| Graph | Origin OSM ID | Destination OSM ID | Calculated cost (s) | NetworkX reference (s) |
| --- | ---: | ---: | ---: | ---: |
| Dardania–Ulpiana | 13668486183 | 13203303789 | 16.438242 | 16.438242 |
| Prishtina | 5982988990 | 639143639 | 698.935156 | 698.935156 |
| Prishtina | 6347707215 | 4089042136 | 895.949340 | 895.949340 |
| Prishtina, parallel edges | 2254738576 | 2254738579 | 12.968110 | 12.968110 |

From the repository root with the Phase 1 dependencies installed and both local GraphML files available, run

```sh
python -m unittest discover -s tests -v
python report_dijkstra.py
```

## Assumptions and limitations

Costs stay fixed for a call and must be nonnegative. The implementation uses Python floating-point arithmetic and raises `OverflowError` if a returned total would exceed its range. When several paths have the same minimum cost, queue and edge order determine which one is returned. The calculation inherits the Phase 1 network boundary, mapped directions and access rules, and the limitations of free-flow travel time estimates. All edge inputs are validated on each call, so validation scans the whole supplied graph even when the destination is reached early.
