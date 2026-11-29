# Phase 1 · Road network modeling

## Study extent and data source

The starting rectangle spans 42.61–42.71° N and 21.09–21.22° E. It returned 34,377 original nodes and 64,317 directed edges. Inspection of the downloaded roads showed the dense urban street network and the main approach corridors. The final 73.55 km² polygon retains the urban core, the R6/R7 interchange and western bypass, the N9 connection via Lidhja e Pejës, and sections of the N2, N25, and N25.2 approaches. Its west and southeast limits cut out most of Fushë Kosovë’s local grid and the more peripheral southeastern roads. The boundary is specific to this traffic study. The exact polygons are stored as longitude and latitude in the [WGS84 GeoJSON](../data/study_areas.geojson).

The OSMnx 2.2.0 download completed on **26 November 2026 at 20:47:19 UTC** using `https://overpass-api.de/api`. This is the retrieval time. Individual road features can have older edit dates. OSMnx requested its `drive` network and cached the original unsimplified directed graph in GraphML. The modeling step excludes roads mapped as dedicated `busway` for this ordinary motor-traffic study. The default drive filter already excludes some service and private-access roads. [OpenStreetMap attribution and ODbL license](https://www.openstreetmap.org/copyright) · [OSMnx documentation](https://osmnx.readthedocs.io/)

The repository includes the exact [Prishtina graph](../data/prishtina.graphml), [teaching graph](../data/teaching_area.graphml), and [unsimplified candidate graph](../data/.osm-cache/prishtina_candidate.graphml). The candidate includes the verified motor-vehicle access override described below. These files support local startup, reporting, and source-graph checks without another download. A deliberate refresh can change graph features and the resulting traffic assignments as OpenStreetMap is edited.

## Road preparation

`read_study_areas` reads and checks the polygons. The build keeps the city polygon’s original OSM nodes and the in-scope road segments connecting them, then removes isolated nodes. For ordinary cars, the most specific available access tag takes precedence, from `motorcar` through `motor_vehicle` and `vehicle` to `access`. The build excludes edges whose effective value is `no` or `private`. Boundary clipping can terminate a modeled road at its last included OSM node. The build preserves disconnected road components that still contain edges.

`estimate_travel_times` attaches estimated speed in kilometres per hour and free-flow time in seconds to each original directed edge. It bases the estimate on the road’s general `maxspeed` tag, followed by the median of usable speeds from distinct OSM ways of the same highway class inside the city study area, followed by the fallback table below. Counting a way once avoids giving more influence to longer, more finely digitized, or two-way roads. Numeric OSM values without a unit are interpreted as km/h. Explicit mph values are converted using 1 mi = 1.609344 km. Conditional, symbolic, and multiple-value tags are retained as text where present and use the estimation hierarchy when the general limit is unusable.

Every edge carries `speed_source` with one of the values `posted`, `class_median`, or `fallback`. The original `maxspeed` and `lanes` tags, and their forward/backward variants if supplied, are kept separately. The model uses the general limit for both directions when it is usable. Missing lane values are left absent. Lane tags remain descriptive and may refer to a whole OSM way.

| Fallback speed (km/h) | OSM highway classes |
| --- | --- |
| 100 | motorway |
| 70 | trunk |
| 50 | motorway_link, primary, secondary |
| 40 | trunk_link, primary_link, secondary_link, tertiary |
| 30 | tertiary_link, unclassified, residential, and any class absent from the table |
| 20 | service |
| 10 | living_street |

These values are modeling assumptions for classes with no usable local sample. The free-flow time of a segment with length $L$ in metres and speed $v$ in km/h is $t = 3.6 L / v$ seconds. OSMnx calculates original segment lengths using the great-circle distance between successive OSM nodes. Summing these lengths along a curve preserves the measured path length.

## Directed graph and simplification

`simplify_network` uses OSMnx to replace chains of shape points with single edges. Road junctions, dead ends, OSM way boundaries, and changes in the preserved road class, speed, and lane tags remain graph endpoints. Parallel raw edges have both ends explicitly protected. Isolated rings are retained. Each contracted edge keeps the ordered line geometry and the sum of the original lengths and times. The build checks that each original directed segment is accounted for once and that the total lengths and times are conserved.

The result is a NetworkX `MultiDiGraph`. A node ID identifies an OSM point, and a directed edge uses the start ID, end ID, and an edge key. The separate key keeps parallel segments distinct. The model uses the direction encoded by OSMnx, which interprets OSM oneway tags, reverse one-way ways and roundabouts. `save_network` reloads each GraphML file before replacing the local copy and checks that coordinates, edge identifiers, and edge attributes survive serialization.

## Teaching area and reporting

The selected Dardania–Ulpiana blocks span 21.1531–21.1561° E and 42.6546–42.6568° N, about 0.060 km². The origin (OSM node `13668486183`) joins Bulevardi Bill Klinton and Robert Doll. The destination (OSM node `13203303789`) joins Besa Imami and Robert Doll. Two verified directed routes share only their endpoints. The distances and estimated free-flow times below are the sums of the saved road-edge values.

| Roads used | Node labels in the figures | Length (m) | Estimated free-flow time (s) |
| --- | --- | ---: | ---: |
| Bulevardi Bill Klinton, Musa Tolaj, Besa Imami | O → N2 → N4 → N5 → D | 426.620 | 48.08 |
| Robert Doll, Besa Imami | O → N11 → N6 → N3 → N1 → D | 180.307 | 16.44 |

`build_teaching_graph` keeps complete road geometries covered by the smaller polygon, including their original keys, and checks two different directed node sequences. This excludes roads cut by the teaching boundary. The teaching area map and graph use matching node labels. The graph diagram uses arrows and separates reciprocal and parallel directions.

`report_network.py` loads the saved files, verifies attributes and free-flow weights, checks the teaching subgraph against the city graph, and writes the statistics and figures. The map views use the stored road geometry. The schematic positions nodes for readability and draws each directed edge separately. The geographic map uses leader lines near tightly spaced nodes.

- [Figure 1. Prishtina study road network](figures/prishtina_network.png) · 2,640 × 2,400 pixels at 300 dpi
- [Figure 2. Dardania–Ulpiana teaching area map](figures/teaching_area_map.png) · 2,400 × 1,950 pixels at 300 dpi
- [Figure 3. Directed road graph of the teaching area](figures/teaching_area_graph.png) · 2,400 × 1,950 pixels at 300 dpi

## Verified network statistics

| Measure | Prishtina | Teaching area |
| --- | ---: | ---: |
| Nodes | 5,417 | 16 |
| Directed edges | 11,532 | 26 |
| Directed edge length (km) | 1,180.947 | 1.212 |
| One-way edges | 1,254 | 14 |
| Ordered endpoint pairs with parallel edges | 27 | 0 |
| Weak components | 39 | 1 |
| Largest weak component (nodes) | 5,233 | 16 |
| Strong components | 97 | 1 |
| Largest strong component (nodes) | 5,141 | 16 |
| Edges with a general OSM speed-limit tag | 1,874 | 10 |
| Edges with a general OSM lane tag | 2,687 | 13 |
| Speeds from usable posted limits | 1,867 | 10 |
| Speeds from road-class medians | 9,659 | 16 |
| Speeds from fallback values | 6 | 0 |

Directed road length sums edge lengths in both directions, which can count a two-way street twice. Weak components measure connectivity when direction is ignored. Strong components measure mutual reachability with directions enforced. The full road-class counts, tag coverage, and node-label mapping are in the [statistics export](network_statistics.json).

## Verification and limitations

A speed limit approximates free-flow speed. Travel times omit intersection delay, congestion and observed operating speeds. A shared graph node makes consecutive directed edges connectable. Individual turn restrictions and time-dependent access rules are outside the model. OpenStreetMap coverage and tag completeness vary. Boundary cuts can remove otherwise possible routes.

The preliminary simplified study graph contained seven directed edges with `access=no`. A historical Overpass query at the retrieval timestamp verified their two source ways. Vehap Shita (way 1293709015, version 3) had no motor-vehicle exception, so its two edges were removed. Rrethi i Shkëmbit (way 1357075064, version 14) had `motor_vehicle=yes`, so its five edges were kept and the verified override was added to the cached data. This interprets the mapped access tags. Current roadside signs determine actual access. [Vehap Shita history](https://www.openstreetmap.org/way/1293709015/history) · [Rrethi i Shkëmbit history](https://www.openstreetmap.org/way/1357075064/history)

All **16 tests passed** on Python 3.12 with OSMnx 2.2.0 and NetworkX 3.7. Five integration tests used the actual candidate cache and final GraphML files. They verified OSM provenance, edge attributes and numerical results, the teaching routes and boundary, preservation of direction and raw parallel keys, and the verified access decisions. The 11 unit tests cover speed estimates, simplification, teaching-subgraph selection, and GraphML serialization.

A representative one-way segment on Bulevardi Bill Klinton runs from node `13668486183` to `639142381` on OSM way `670754367`. A representative pair of parallel directed roads from `2254738576` to `2254738579` retains keys 0 and 1 and two different OSM ways (`407050535` and `50799775`). Both examples were checked against the original download.
