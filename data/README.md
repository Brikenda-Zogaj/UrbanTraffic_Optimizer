# Prishtina data inventory

| File | Purpose |
| --- | --- |
| [prishtina.graphml](prishtina.graphml) | Verified Prishtina road graph used by Flask and the full-network experiments. It has 5,417 nodes and 11,532 directed edges. |
| [teaching_area.graphml](teaching_area.graphml) | Verified Dardania–Ulpiana subgraph with 16 nodes and 26 directed edges. |
| [prishtina_candidate.graphml](.osm-cache/prishtina_candidate.graphml) | Original unsimplified candidate graph used for offline rebuilding and integration tests that check source directions and parallel edges. The cached version preserves the verified motor-vehicle access tag used in the final Phase 1 rebuild. |
| [study_areas.geojson](study_areas.geojson) | Candidate, city and teaching study boundaries with OSM node IDs for the teaching endpoints. Coordinates are longitude, latitude in WGS84. |
| [phase_3_demands.json](phase_3_demands.json) | Simulated one-hour OD demand inputs and the saved scenario scales. |
| [map-context.geojson](../static/map-context.geojson) | OSM neighborhood and landmark labels for the offline map, with feature IDs and source metadata. |

The road snapshot was retrieved through OSMnx and Overpass on 26 November 2026 at 20:47:19 UTC. The label file records its own retrievals. These files preserve the data used for the documented experiments. The GraphML networks use OSM node IDs and exact directed edge keys. See [Phase 1](../docs/phase_1.md) for the clipping, access and simplification decisions.

The road and label data are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Road capacities and modeled travel times are derived estimates. The OD demands are simulated inputs.
