# Chapter 4.6 · Interactive traffic optimization application

## Purpose and structure

The frontend lets users select simulated demand, run the existing optimizer, and compare traffic on the same Prishtina road geometry before and after optimization. Flask renders the HTML at the root URL. The stylesheet defines the responsive sidebar, traffic maps, results and road popups. Vanilla JavaScript handles application state, requests and map interactions. Leaflet 1.9.4 is served from a local copy with its license. The maps use the saved OpenStreetMap road and boundary geometry and work without basemap tiles or a CDN.

| File | Responsibility |
| --- | --- |
| [app.py](../app.py) | Serves the HTML at the root URL and retains the verified Phase 5 API. |
| [templates/index.html](../templates/index.html) | Provides the scenario sidebar, map panes, legend and results table. |
| [static/style.css](../static/style.css) | Defines the layout, controls, marker appearance and responsive map sizes. |
| [static/app.js](../static/app.js) | Loads the APIs, manages groups, renders Leaflet layers, and updates maps and results. |
| [static/map-context.geojson](../static/map-context.geojson) | Provides 11 verified OSM neighborhood labels and five landmarks with source identifiers. |
| [Local Leaflet license](../static/vendor/leaflet/LICENSE) | License for the locally served Leaflet files. |

## Flask requests and result state

On startup, the browser loads `GET /api/network` and `GET /api/scenarios`. It draws the saved geometry and initializes the low-demand scenario. The network response is loaded once per page. Optimization begins when the user submits the selected groups to `POST /api/optimization`. The form disables editing and duplicate submissions while the request runs. The response supplies resolved endpoints, initial and optimized edge values, objective metrics and convergence status. The frontend joins each result to its geometry using the same `u:v:key` identifier as the network response.

```javascript
        results = await api("/api/optimization", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({od_pairs: pairs}),
        });
        edgeResults = new Map(results.edges.map((edge) => [edge.edge_id, edge]));
```

The results describe the current group inputs. Changing scenarios, demand values or endpoints clears the previous map colors and metrics. Zero improvement displays as 0.00%, and an iteration-limit response retains the available output with its actual status. Errors display in the demand panel so the user can correct the inputs and try again.

## Rendering directed traffic

Leaflet converts the API’s longitude-latitude GeoJSON positions for map display. The boundary and road geometries come from the same saved study area. Compare displays both states side by side on wider screens and stacks them on narrow screens. Panning or zooming a Compare map updates the other map’s position and zoom. The other two viewing modes display one state at a time.

Traffic utilization is the assigned flow divided by estimated capacity. Both maps use exactly the same thresholds.

```javascript
function trafficColor(ratio) {
    if (ratio <= 0) return "#b7c2cf";
    if (ratio <= 0.5) return "#23895c";
    if (ratio <= 0.8) return "#d5a81b";
    if (ratio <= 1) return "#da7629";
    return "#ca3e49";
}
```

Coincident strokes use the highest directed utilization in the displayed state. Each directed identifier remains available in the road popup, including opposite directions and parallel edges. The popup shows capacity, initial and optimized flow, utilization, and estimated travel time. A road name comes from OpenStreetMap when present. For locations without a mapped name, the input panel displays coordinates. The results describe aggregate edge flows under a static assignment model with simulated demand and estimated capacities and times.

At the study-area view, neighborhood labels and major-road strokes provide context. Zooming in adds street names from the saved network and selected landmarks from the local OSM context file. Labels reserve space around numbered markers and active traffic strokes. If a label would cover traffic, the map tries placing it nearby or omits it at that view. The context file records the Overpass retrieval timestamps for 28 November 2026 and the original OSM feature IDs. Mapped areas use their Overpass bounding-box centers as label positions.

Markers use the group number, such as `O1` and `D1`. Endpoints at the same coordinate share one marker that lists every matching group. The marker dot is anchored at the actual location, while the label can shift a few pixels to avoid neighboring badges. After optimization the dot uses the coordinates returned by the snapping API.

## Individual OD groups

After optimization, select a group in the map toolbar, click **Group 1** in the sidebar, or click one of its **O1/D1** badges. At a shared endpoint, each badge is selectable on its own. Both maps highlight the selected group's recorded paths and fade the other roads and endpoint badges. **All Groups** restores the full view. Changing inputs, changing scenarios, or resetting clears the result and group selection.

The Before and After route lists show the assigned vehicles per hour and the percentage of the selected group's demand for each route. Select a route row to highlight that exact path on its map, and select it again to show all of the group's paths. Route numbers are local to each list. The routes come from the paths and accepted step sizes recorded during Frank–Wolfe, including any split across parallel edges.

Filtering uses the existing optimization response in the browser. Colors and the main results table still use total network traffic. If several directed edges share a visible stroke, the highlighted stroke shows the highest total utilization among the selected directed edges represented there. The popup still offers the individual keyed edges. [Solver path tracking](phase_4.md#algorithm-and-implementation) · [API route fields](phase_5.md#optimization-request-and-response)

Vehicle rates are displayed as whole numbers, with `≈` marking approximate values. Within each route list, the remaining whole vehicles after rounding down go to the routes with the largest fractional remainders, so the displayed allocations add up to the rounded group demand. Route shares and utilization are calculated from full-precision values.

## Using the application

1. Launch Flask using the [Linux or Windows instructions](../README.md) and open the local root page in a browser.
2. Select a predefined scenario, edit one of its groups, or add a new group to create custom demand. Enter a positive value in vehicles per hour.
3. For a custom endpoint, click **Origin** or **Destination**, then pick a point on either visible map. The two endpoint types have distinct markers. Pending coordinates snap on optimization using the backend’s study boundary and 250 m distance rule. The returned snapped node and position then determine the displayed point.
4. Click **Optimize Traffic** and review the results in **Before**, **After**, or **Compare**. Select a road for the directed-edge breakdown. **Fit study area** restores the full extent in the current map mode.
5. Click **Reset** to restore the low-demand inputs, initial map extent, and empty result state.

## Browser and regression verification

The application was tested in Chromium 156.0.8078.79 against the running Flask server. The browser checks covered initial loading and map rendering, scenario selection, adding and removing groups, editing demand, picking and snapping endpoints, loading and error messages, duplicate-request prevention, all three map modes, synchronized pan and zoom, road details, color thresholds, reset, results invalidation, and the responsive layout. The tests exercised zero-improvement output, intentionally rejected input and a real iteration-limited response. No unexpected console errors or failed network requests occurred. All 68 existing Python tests passed with zero skipped.

| Scenario | Demand (veh/h) | Before → after (vehicle-hours) | Mean time before → after (s) | Over capacity before → after | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| Low | 700 | 59.138 → 59.138 | 304.14 → 304.14 | 0 → 0 | 0.00% |
| Moderate | 1,400 | 118.789 → 118.768 | 305.46 → 305.40 | 0 → 0 | 0.02% |
| High | 2,800 | 254.019 → 245.540 | 326.60 → 315.69 | 11 → 8 | 3.34% |

Each displayed result matched the saved Phase 4 values at the interface's display precision. [Phase 4 results](frank_wolfe_results.json)

The results table displays system travel time to three decimal places in vehicle-hours, mean time to two decimals in seconds, and percentage reduction to two decimals.

The final layout was checked at 1366 × 768, 1440 × 900 and 1920 × 1080. At these sizes the group list scrolls independently, with total demand, Optimize Traffic and Reset visible. The results fit below the maps in the tested views. A narrow-screen check confirmed the stacked Compare layout.

The group-view regression suite passed **72 Python tests**. The solver checks compared tracking on and off across the saved scenarios and verified per-group demand, exact path keys, and reconstructed aggregate flows. The Chromium checks exercised badges on both panes, individual selection at shared endpoints, route shares, All Groups restoration, total-utilization colors, and custom and mobile views. Filtering and route inspection sent no additional optimization requests.

### Actual browser screenshots

- [Initial laptop view with low demand](figures/phase_6_initial.png)
- [High-demand before-and-after comparison](figures/phase_6_high_compare.png)
- [Selected directed road and its traffic details](figures/phase_6_road_popup.png)
- [Custom traffic demand and numbered endpoints](figures/phase_6_custom.png)
- [Responsive mobile view](figures/phase_6_mobile.png)
- [Individual group comparison](figures/od_group_compare.png)
- [Shared endpoint and split optimized routes](figures/od_group_shared_endpoint.png)
