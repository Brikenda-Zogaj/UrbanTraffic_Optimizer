"use strict";

const byId = (id) => document.getElementById(id);
const scenarioSelect = byId("scenario-select");
const groupList = byId("vehicle-groups");
const optimizeButton = byId("optimize-button");
const selectionStatus = byId("selection-status");
const cancelSelection = byId("cancel-selection");
const groupFilter = byId("group-filter");
const routePanel = byId("od-route-panel");
const scenarioOptions = new Map();
const nodes = new Map();
const parallelEdges = new Map();

let groups = [];
let roadGroups = [];
let streetLabels = [];
let placeLabels = [];
let roadBounds;
let results = null;
let edgeResults = new Map();
let selectedGroup = null;
const selectedRoutes = {before: null, after: null};
let selection = null;
let busy = false;
let ready = false;
let mode = "compare";

const maps = {
    before: L.map("map-before", {preferCanvas: true, zoomSnap: 0.25, zoomDelta: 0.5}),
    after: L.map("map-after", {preferCanvas: true, zoomSnap: 0.25, zoomDelta: 0.5}),
};
const markerLayers = {
    before: L.layerGroup().addTo(maps.before),
    after: L.layerGroup().addTo(maps.after),
};
const contextLayers = {
    before: L.layerGroup().addTo(maps.before),
    after: L.layerGroup().addTo(maps.after),
};
const markerLabelBoxes = {before: [], after: []};
const activeRoads = {before: [], after: []};

const fieldIds = {
    "initial-total": ["initial_total_vehicle_hours", 3, ""],
    "optimized-total": ["optimized_total_vehicle_hours", 3, ""],
    "initial-average": ["initial_average_travel_time_s", 2, " s"],
    "optimized-average": ["optimized_average_travel_time_s", 2, " s"],
    "initial-over": ["initial_above_capacity_count", 0, ""],
    "optimized-over": ["optimized_above_capacity_count", 0, ""],
    reduction: ["improvement_percent", 2, "%"],
    iterations: ["iterations", 0, ""],
    "solver-time": ["execution_seconds", 3, " s"],
};
const statusLabels = {
    initial_optimal: "Initial assignment optimal",
    converged: "Converged",
    iteration_limit: "Iteration limit reached",
};

function numberLabel(value, places = null) {
    return new Intl.NumberFormat("en-US", {
        maximumFractionDigits: places ?? 3,
        minimumFractionDigits: places ?? 0,
    }).format(value);
}

function vehicleRateLabel(value, displayedValue = Math.round(value)) {
    const approximation = value === displayedValue ? "" : "≈ ";
    return `${approximation}${numberLabel(displayedValue, 0)} veh/h`;
}

function roundRouteAllocations(routes, demand) {
    const allocations = [];
    const remainders = [];
    let vehiclesRemaining = Math.round(demand);
    for (const [index, route] of routes.entries()) {
        const wholeVehicles = Math.floor(route.flow_veh_per_hour);
        allocations.push(wholeVehicles);
        vehiclesRemaining -= wholeVehicles;
        remainders.push({index, fraction: route.flow_veh_per_hour - wholeVehicles});
    }
    // Give the remaining vehicles to the largest fractions, breaking ties in route order.
    remainders.sort((first, second) => second.fraction - first.fraction || first.index - second.index);
    for (let index = 0; index < vehiclesRemaining; index += 1) {
        allocations[remainders[index].index] += 1;
    }
    return allocations;
}

function element(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = text;
    return item;
}

function feedback(message = "", kind = "") {
    const item = byId("feedback");
    item.textContent = message;
    item.dataset.kind = kind;
    item.hidden = message === "";
}

async function api(url, options) {
    const response = await fetch(url, options);
    const content = await response.json();
    if (!response.ok) throw new Error(content.error || "The server could not complete the request.");
    return content;
}

function trafficColor(ratio) {
    if (ratio <= 0) return "#b7c2cf";
    if (ratio <= 0.5) return "#23895c";
    if (ratio <= 0.8) return "#d5a81b";
    if (ratio <= 1) return "#da7629";
    return "#ca3e49";
}

// Both directions of exactly coincident geometry use one visible stroke.
// The popup retains every directed ID, including parallel alternatives.
function geometryKey(coordinates) {
    const forward = JSON.stringify(coordinates);
    const backward = JSON.stringify([...coordinates].reverse());
    return forward < backward ? forward : backward;
}

function endpointPairKey(edge) {
    return edge.u < edge.v ? `${edge.u}:${edge.v}` : `${edge.v}:${edge.u}`;
}

function addRoadNetwork(network) {
    const [west, south, east, north] = network.bbox;
    roadBounds = L.latLngBounds([south, west], [north, east]);
    roadBounds.extend(L.geoJSON(network.study_area).getBounds());
    // Set the view before Canvas paths are drawn, so Leaflet has pixel bounds.
    fitMaps();
    const grouped = new Map();
    const namedStreets = new Map();
    const roadLabelZoom = {motorway: 11.5, trunk: 11.5, primary: 12, secondary: 13, tertiary: 14};
    for (const feature of network.features) {
        const edge = feature.properties;
        const coordinates = feature.geometry.coordinates;
        const start = coordinates[0];
        const end = coordinates[coordinates.length - 1];
        const roadType = edge.highway.replace(/_link$/, "");

        for (const [nodeId, position] of [[edge.u, start], [edge.v, end]]) {
            if (!nodes.has(nodeId)) nodes.set(nodeId, {longitude: position[0], latitude: position[1], names: new Set()});
            if (edge.name) nodes.get(nodeId).names.add(edge.name);
        }
        const key = geometryKey(coordinates);
        if (!grouped.has(key)) grouped.set(key, {coordinates, edges: [], layers: {}, major: false});
        const road = grouped.get(key);
        road.edges.push(edge);
        if (["motorway", "trunk", "primary", "secondary"].includes(roadType)) road.major = true;
        const pair = endpointPairKey(edge);
        if (!parallelEdges.has(pair)) parallelEdges.set(pair, []);
        parallelEdges.get(pair).push(edge);

        if (edge.name) {
            const minZoom = roadLabelZoom[roadType] ?? 15;
            const chosen = namedStreets.get(edge.name);
            if (!chosen || minZoom < chosen.minZoom || (minZoom === chosen.minZoom && edge.length_m > chosen.length)) {
                // Put a street label near a named segment of the real road.
                const middle = Math.floor((coordinates.length - 1) / 2);
                const left = coordinates[middle];
                const right = coordinates[middle + 1];
                namedStreets.set(edge.name, {
                    name: edge.name,
                    kind: "street",
                    position: L.latLng((left[1] + right[1]) / 2, (left[0] + right[0]) / 2),
                    minZoom,
                    length: edge.length_m,
                });
            }
        }
    }
    roadGroups = [...grouped.values()];
    streetLabels = [...namedStreets.values()].sort((a, b) => a.minZoom - b.minZoom || b.length - a.length);

    for (const [side, map] of Object.entries(maps)) {
        map.attributionControl.setPrefix(false);
        map.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>');
        L.geoJSON(network.study_area, {
            interactive: false,
            style: {color: "#859bb4", opacity: 0.7, weight: 1, fill: false, dashArray: "5 5"},
        }).addTo(map);
        for (const road of roadGroups) {
            if (!road.latLngs) road.latLngs = L.GeoJSON.coordsToLatLngs(road.coordinates);
            road.layers[side] = L.polyline(road.latLngs, {
                color: "#b7c2cf", weight: 2, opacity: 0.78,
                bubblingMouseEvents: false,
            }).addTo(map);
            road.layers[side].on("click", (event) => {
                if (selection) placeEndpoint(event.latlng);
                else if (!busy) showRoad(map, event.latlng, road.edges, side);
            });
        }
        map.on("click", (event) => {
            if (selection) placeEndpoint(event.latlng);
        });
    }
    refreshRoads();
}

let synchronizing = false;
for (const [side, source] of Object.entries(maps)) {
    const target = maps[side === "before" ? "after" : "before"];
    source.on("moveend", () => {
        if (!roadBounds) return;
        if (!synchronizing && mode === "compare") {
            synchronizing = true;
            target.setView(source.getCenter(), source.getZoom(), {animate: false});
            synchronizing = false;
        }
        renderMapLabels(side);
    });
}

function fitMaps() {
    if (!roadBounds) return;
    synchronizing = true;
    const primary = mode === "after" ? maps.after : maps.before;
    primary.fitBounds(roadBounds, {padding: [18, 18], animate: false});
    for (const map of Object.values(maps)) {
        map.setView(primary.getCenter(), primary.getZoom(), {animate: false});
    }
    synchronizing = false;
    refreshMarkers();
}

function setMode(next) {
    const previous = mode === "after" ? maps.after : maps.before;
    const center = roadBounds ? previous.getCenter() : null;
    const zoom = roadBounds ? previous.getZoom() : null;
    mode = next;
    updateRoutePanelMode();
    byId("map-before-panel").hidden = mode === "after";
    byId("map-after-panel").hidden = mode === "before";
    byId("maps").dataset.mode = mode;
    for (const button of byId("map-tabs").querySelectorAll("button[data-mode]")) {
        button.setAttribute("aria-pressed", button.dataset.mode === mode);
    }
    requestAnimationFrame(() => {
        if (!center) return;
        synchronizing = true;
        for (const [side, map] of Object.entries(maps)) {
            if (mode !== "compare" && mode !== side) continue;
            map.invalidateSize({animate: false, pan: false});
            map.setView(center, zoom, {animate: false});
            renderMapLabels(side);
        }
        synchronizing = false;
    });
}

function ratioFor(edge, side) {
    const result = edgeResults.get(edge.edge_id);
    return result ? result[side === "before" ? "initial_flow_to_capacity_ratio" : "optimized_flow_to_capacity_ratio"] : 0;
}

function routesForSide(side) {
    return side === "before" ? selectedGroup.initial_routes : selectedGroup.optimized_routes;
}

function selectedEdgeIds(side) {
    if (!selectedGroup) return null;
    const routes = routesForSide(side);
    const focus = selectedRoutes[side];
    const visible = focus === null ? routes : [routes[focus]];
    return new Set(visible.flatMap((route) => route.edge_ids));
}

function refreshRoads() {
    for (const side of ["before", "after"]) {
        const selectedEdges = selectedEdgeIds(side);
        const active = [];
        for (const road of roadGroups) {
            let ratio = 0;
            let selectedRatio = 0;
            let containsSelectedEdge = false;
            for (const edge of road.edges) {
                const edgeRatio = ratioFor(edge, side);
                ratio = Math.max(ratio, edgeRatio);
                if (selectedEdges?.has(edge.edge_id)) {
                    containsSelectedEdge = true;
                    selectedRatio = Math.max(selectedRatio, edgeRatio);
                }
            }
            if (containsSelectedEdge) ratio = selectedRatio;
            const faded = selectedEdges !== null && !containsSelectedEdge;
            road.layers[side].setStyle({
                color: ratio > 0 ? trafficColor(ratio) : (road.major ? "#94a7bd" : trafficColor(0)),
                weight: !faded && ratio > 0 ? 4.7 : (road.major ? 2.3 : 1.25),
                opacity: faded ? 0.18 : (ratio > 0 ? 1 : (road.major ? 0.9 : 0.62)),
            });
            if (!faded && ratio > 0) active.push({road, ratio});
        }
        active.sort((left, right) => left.ratio - right.ratio);
        for (const {road} of active) road.layers[side].bringToFront();
        activeRoads[side] = active.map(({road}) => road);
        renderContextLabels(side);
    }
}

function directionLabel(edge) {
    const start = nodes.get(edge.u);
    const end = nodes.get(edge.v);
    const north = end.latitude - start.latitude;
    const east = (end.longitude - start.longitude) * Math.cos(start.latitude * Math.PI / 180);
    if (north === 0 && east === 0) return "Loop in stored road direction";
    const compass = ["North", "Northeast", "East", "Southeast", "South", "Southwest", "West", "Northwest"];
    const angle = Math.atan2(east, north) * 180 / Math.PI;
    return compass[(Math.round(angle / 45) + 8) % 8];
}

function showRoad(map, position, coincident, side) {
    const options = new Map();
    for (const edge of coincident) {
        options.set(edge.edge_id, edge);
        for (const parallel of parallelEdges.get(endpointPairKey(edge))) {
            options.set(parallel.edge_id, parallel);
        }
    }
    const selectedEdges = selectedEdgeIds(side);
    const edges = [...options.values()].sort((a, b) =>
        Number(selectedEdges?.has(b.edge_id) ?? false) - Number(selectedEdges?.has(a.edge_id) ?? false) ||
        ratioFor(b, side) - ratioFor(a, side));
    const popup = element("section", "traffic-popup");
    const title = element("h3");
    const details = element("div", "traffic-popup-details");
    popup.append(title);
    if (edges.length > 1) {
        const label = element("label", "popup-direction-select", "Direction");
        const select = element("select");
        for (const [index, edge] of edges.entries()) {
            const option = element("option", "", `${directionLabel(edge)} · ${edge.u} → ${edge.v} · key ${edge.key}`);
            option.value = index;
            select.append(option);
        }
        select.addEventListener("change", () => renderEdge(edges[Number(select.value)]));
        label.append(select);
        popup.append(label);
    }
    popup.append(details);

    function renderEdge(edge) {
        title.textContent = edge.name || "Unnamed road";
        details.replaceChildren();
        details.append(element("p", "popup-direction", `${directionLabel(edge)} · ${edge.u} → ${edge.v}`));
        details.append(element("p", "", `Estimated capacity: ${vehicleRateLabel(edge.capacity_veh_per_hour)}`));
        const data = edgeResults.get(edge.edge_id);
        if (!data) {
            details.append(element("p", "", `Free-flow time: ${numberLabel(edge.free_flow_time_s, 2)} s`));
            details.append(element("p", "", "Run optimization to see assigned traffic."));
            return;
        }
        const table = element("table");
        const values = [
            ["Measure", "Before", "After"],
            ["Flow", vehicleRateLabel(data.initial_flow_veh_per_hour), vehicleRateLabel(data.optimized_flow_veh_per_hour)],
            ["Utilization", `${numberLabel(data.initial_flow_to_capacity_ratio * 100, 1)}%`, `${numberLabel(data.optimized_flow_to_capacity_ratio * 100, 1)}%`],
            ["Travel time", `${numberLabel(data.initial_travel_time_s, 2)} s`, `${numberLabel(data.optimized_travel_time_s, 2)} s`],
        ];
        for (const [index, row] of values.entries()) {
            const tr = element("tr");
            for (const [column, value] of row.entries()) {
                const cell = element(index === 0 || column === 0 ? "th" : "td", "", value);
                if (index === 2 && column > 0) {
                    const ratio = column === 1 ? data.initial_flow_to_capacity_ratio : data.optimized_flow_to_capacity_ratio;
                    const marker = element("span", "popup-traffic-dot");
                    marker.style.backgroundColor = trafficColor(ratio);
                    cell.prepend(marker);
                }
                tr.append(cell);
            }
            table.append(tr);
        }
        details.append(table);
    }
    renderEdge(edges[0]);
    L.popup({maxWidth: 340, minWidth: 245}).setLatLng(position).setContent(popup).openOn(map);
}

function pointFor(group, kind) {
    const endpoint = group[kind];
    if (!endpoint) return null;
    if (group.resolved?.[kind]) return group.resolved[kind];
    return endpoint.node_id !== undefined ? nodes.get(endpoint.node_id) : endpoint;
}

function endpointName(group, kind) {
    const endpoint = group[kind];
    if (!endpoint) return `Select ${kind} on map`;
    const nodeId = group.resolved?.[kind]?.node_id ?? endpoint.node_id;
    if (nodeId !== undefined && nodes.has(nodeId)) {
        const names = [...nodes.get(nodeId).names].slice(0, 2);
        if (names.length) return names.join(" / ");
    }
    const point = pointFor(group, kind);
    return `${point.latitude.toFixed(5)}, ${point.longitude.toFixed(5)}`;
}

function labelBox(x, y, width, height) {
    return {left: x, top: y, right: x + width, bottom: y + height};
}

function hasOverlap(box, other) {
    return box.left < other.right && other.left < box.right &&
        box.top < other.bottom && other.top < box.bottom;
}

function fitsMap(box, size) {
    return box.left >= 5 && box.top >= 5 && box.right <= size.x - 5 && box.bottom <= size.y - 5;
}

function renderEndpointMarkers(side) {
    const map = maps[side];
    markerLayers[side].clearLayers();
    const points = new Map();
    for (const [index, group] of groups.entries()) {
        for (const [kind, letter] of [["origin", "O"], ["destination", "D"]]) {
            const point = pointFor(group, kind);
            if (!point) continue;
            const key = `${point.latitude}:${point.longitude}`;
            if (!points.has(key)) {
                points.set(key, {latLng: [point.latitude, point.longitude], origin: [], destination: []});
            }
            points.get(key)[kind].push({
                group: index + 1,
                text: letter + (index + 1),
                pending: group[kind].node_id === undefined && !group.resolved?.[kind],
            });
        }
    }

    // The anchor dot stays at the exact (possibly snapped) position. Shift
    // the numbered badge a few pixels only when adjacent badges would overlap.
    const occupied = [];
    const size = map.getSize();
    for (const point of points.values()) {
        const label = element("span", "traffic-marker-label");
        const anchor = element("span", "traffic-marker-anchor");
        const iconContent = element("span");
        let width = -4;
        for (const kind of ["origin", "destination"]) {
            const items = point[kind];
            if (!items.length) continue;
            if (results) {
                // At a shared coordinate give each group its own button.
                for (const item of items) {
                    const badge = element("button", `traffic-marker traffic-marker-${kind}`, item.text);
                    badge.type = "button";
                    badge.dataset.trafficGroup = item.group;
                    badge.title = `Show Group ${item.group} routes`;
                    badge.disabled = Boolean(selection);
                    const active = selectedGroup?.group === item.group;
                    badge.setAttribute("aria-pressed", String(active));
                    badge.classList.toggle("is-muted", Boolean(selectedGroup && !active));
                    L.DomEvent.disableClickPropagation(badge);
                    badge.addEventListener("click", () => selectTrafficGroup(item.group));
                    const badgeWidth = Math.max(26, Math.ceil(item.text.length * 6.4 + 12));
                    badge.style.width = `${badgeWidth}px`;
                    label.append(badge);
                    width += badgeWidth + 4;
                }
                continue;
            }
            const text = items.map((item) => item.text).join(" · ");
            const pending = items.some((item) => item.pending);
            const badge = element("span", `traffic-marker traffic-marker-${kind}${pending ? " is-pending" : ""}`, text);
            const badgeWidth = Math.max(26, Math.ceil(text.length * 6.4 + 12));
            badge.style.width = `${badgeWidth}px`;
            label.append(badge);
            width += badgeWidth + 4;
        }

        const position = map.latLngToContainerPoint(point.latLng);
        const offsets = [[-width / 2, -28], [-width / 2, 7], [9, -11], [-width - 9, -11],
            [9, -30], [-width - 9, -30], [9, 7], [-width - 9, 7]];
        let [dx, dy] = offsets[0];
        for (const [left, top] of offsets) {
            const candidate = labelBox(position.x + left, position.y + top, width, 22);
            if (fitsMap(candidate, size) && !occupied.some((box) => hasOverlap(box, candidate))) {
                [dx, dy] = [left, top];
                break;
            }
        }
        occupied.push(labelBox(position.x + dx, position.y + dy, width, 22));
        anchor.classList.toggle("destination", point.origin.length === 0);
        const groupNumbers = [...point.origin, ...point.destination].map((item) => item.group);
        anchor.dataset.groups = groupNumbers.join(",");
        anchor.classList.toggle("is-muted", Boolean(selectedGroup && !groupNumbers.includes(selectedGroup.group)));
        label.style.left = `${dx}px`;
        label.style.top = `${dy}px`;
        iconContent.append(anchor, label);
        const icon = L.divIcon({className: "traffic-marker-icon", html: iconContent, iconSize: [0, 0], iconAnchor: [0, 0]});
        L.marker(point.latLng, {icon, interactive: false, keyboard: false}).addTo(markerLayers[side]);
    }
    markerLabelBoxes[side] = occupied;
}

function renderContextLabels(side) {
    if (!roadBounds || (mode !== "compare" && mode !== side)) return;
    const map = maps[side];
    const zoom = map.getZoom();
    const size = map.getSize();
    contextLayers[side].clearLayers();
    const occupied = markerLabelBoxes[side].slice();

    // Leave room for active road strokes. Their screen-space segment bounds
    // are cheap to test and reserve space even when the route is curved.
    for (const road of activeRoads[side]) {
        let previous = map.latLngToContainerPoint(road.latLngs[0]);
        for (let index = 1; index < road.latLngs.length; index++) {
            const current = map.latLngToContainerPoint(road.latLngs[index]);
            occupied.push(labelBox(Math.min(previous.x, current.x) - 4, Math.min(previous.y, current.y) - 4,
                Math.abs(current.x - previous.x) + 8, Math.abs(current.y - previous.y) + 8));
            previous = current;
        }
    }

    const visible = map.getBounds();
    const maximumLabels = Math.max(8, Math.min(28, Math.floor(size.x * size.y / 8500)));
    let shown = 0;
    for (const label of [...placeLabels, ...streetLabels]) {
        if (shown >= maximumLabels) break;
        if (zoom < label.minZoom || !visible.contains(label.position)) continue;
        const point = map.latLngToContainerPoint(label.position);
        const width = Math.max(25, Math.ceil(label.name.length * 6.9 + 12));
        const height = 16;
        for (const offset of [0, -12, 12]) {
            const candidate = labelBox(point.x - width / 2, point.y + offset - height / 2, width, height);
            if (!fitsMap(candidate, size) || occupied.some((box) => hasOverlap(box, candidate))) continue;
            const text = element("span", `context-label context-label--${label.kind}`, label.name);
            const icon = L.divIcon({className: "context-label-icon", html: text, iconSize: [width, height],
                iconAnchor: [width / 2, height / 2]});
            const position = map.containerPointToLatLng([point.x, point.y + offset]);
            L.marker(position, {icon, interactive: false, keyboard: false, zIndexOffset: -1000}).addTo(contextLayers[side]);
            occupied.push(candidate);
            shown += 1;
            break;
        }
    }
}

function renderMapLabels(side) {
    if (!roadBounds || (mode !== "compare" && mode !== side)) return;
    renderEndpointMarkers(side);
    renderContextLabels(side);
}

function refreshMarkers() {
    for (const side of ["before", "after"]) renderMapLabels(side);
}

function setSelection(next) {
    selection = next;
    selectionStatus.hidden = !next;
    cancelSelection.hidden = !next;
    byId("maps").classList.toggle("selecting-location", Boolean(next));
    if (next) {
        selectionStatus.textContent = `Click a map to select the ${next.kind} for group ${next.index + 1}.`;
        if (matchMedia("(max-width: 850px)").matches) {
            byId("maps").scrollIntoView({block: "start"});
        }
    }
    for (const button of groupList.querySelectorAll(".endpoint-button")) {
        button.setAttribute("aria-pressed", String(Boolean(next && +button.dataset.group === next.index && button.dataset.endpoint === next.kind)));
    }
    updateGroupButtons();
}

function placeEndpoint(latlng) {
    if (!selection || busy) return;
    const {index, kind} = selection;
    const group = groups[index];
    group[kind] = {longitude: latlng.lng, latitude: latlng.lat};
    if (group.resolved) delete group.resolved[kind];
    scenarioSelect.value = "custom";
    setSelection(null);
    invalidateResults();
    renderGroups();
    feedback("Location selected. It will snap to the network when you optimize.");
}

function renderGroups() {
    const previousScroll = groupList.scrollTop;
    groupList.replaceChildren();
    for (const [index, group] of groups.entries()) {
        const card = element("div", "vehicle-group");
        const header = element("div", "group-head");
        const groupButton = element("button", "group-index group-view", `Group ${index + 1}`);
        groupButton.type = "button";
        groupButton.dataset.trafficGroup = index + 1;
        groupButton.disabled = !results || busy;
        groupButton.setAttribute("aria-pressed", String(selectedGroup?.group === index + 1));
        groupButton.addEventListener("click", () => selectTrafficGroup(index + 1));
        header.append(groupButton);
        const remove = element("button", "group-remove", "Remove");
        remove.type = "button";
        remove.disabled = busy;
        remove.setAttribute("aria-label", `Remove group ${index + 1}`);
        remove.addEventListener("click", () => {
            setSelection(null);
            groups.splice(index, 1);
            scenarioSelect.value = "custom";
            invalidateResults();
            renderGroups();
        });
        header.append(remove);
        card.append(header);

        const endpoints = element("div", "group-endpoints");
        for (const [kind, label] of [["origin", "Origin"], ["destination", "Destination"]]) {
            const button = element("button", "endpoint-button");
            button.type = "button";
            button.dataset.endpoint = kind;
            button.dataset.group = index;
            button.disabled = busy;
            button.setAttribute("aria-pressed", "false");
            button.append(element("span", "endpoint-label", label));
            const name = endpointName(group, kind);
            button.title = name;
            button.append(element("span", "endpoint-value", name));
            button.addEventListener("click", () => {
                const active = selection?.index === index && selection?.kind === kind;
                setSelection(active ? null : {index, kind});
            });
            endpoints.append(button);
        }
        card.append(endpoints);

        const field = element("label", "demand-field");
        field.append(element("span", "", "Demand"));
        const input = element("input");
        input.type = "number";
        input.min = "0";
        input.step = "any";
        input.required = true;
        input.value = group.demand_veh_per_hour;
        input.disabled = busy;
        input.setAttribute("aria-label", `Demand for group ${index + 1} in vehicles per hour`);
        input.addEventListener("input", () => {
            group.demand_veh_per_hour = input.value;
            scenarioSelect.value = "custom";
            invalidateResults();
            showTotal();
        });
        field.append(input, element("span", "demand-unit", "veh/h"));
        card.append(field);
        groupList.append(card);
    }
    if (groups.length === 0) groupList.append(element("p", "empty-groups", "Add a vehicle group to define traffic demand."));
    groupList.scrollTop = previousScroll;
    showTotal();
    refreshMarkers();
}

function showTotal() {
    let total = 0;
    for (const group of groups) {
        const demand = Number(group.demand_veh_per_hour);
        if (Number.isFinite(demand) && demand > 0) total += demand;
    }
    byId("total-demand").textContent = vehicleRateLabel(total);
}

function showMetrics() {
    for (const [id, [key, places, unit]] of Object.entries(fieldIds)) {
        byId(id).textContent = results ? numberLabel(results[key], places) + unit : "—";
    }
    byId("assigned").textContent = results ? vehicleRateLabel(results.assigned_demand_veh_per_hour) : "—";
    const status = byId("solver-status");
    status.textContent = results ? (statusLabels[results.status] || results.status) : "Awaiting optimization";
    status.dataset.status = results?.status || "";
}

function updateRoutePanelMode() {
    routePanel.dataset.mode = mode;
    byId("od-before-panel").hidden = mode === "after";
    byId("od-after-panel").hidden = mode === "before";
}

function renderRoutePanel() {
    routePanel.hidden = !selectedGroup;
    if (!selectedGroup) return;
    byId("od-route-title").textContent = `Group ${selectedGroup.group} routes`;
    updateRoutePanelMode();
    for (const side of ["before", "after"]) {
        const list = byId(`od-${side}-routes`);
        list.replaceChildren();
        const routes = routesForSide(side);
        const displayedAllocations = roundRouteAllocations(routes, selectedGroup.demand_veh_per_hour);
        for (const [index, route] of routes.entries()) {
            const row = element("button", "route-choice");
            row.type = "button";
            row.setAttribute("aria-pressed", "false");
            row.append(element("span", "", `Route ${index + 1}`));
            const numbers = element("span");
            numbers.append(
                element("strong", "route-flow", vehicleRateLabel(route.flow_veh_per_hour, displayedAllocations[index])),
                element("span", "route-share", `${numberLabel(route.demand_percentage, 1)}%`),
            );
            row.append(numbers);
            row.addEventListener("click", () => {
                selectedRoutes[side] = selectedRoutes[side] === index ? null : index;
                for (const [routeIndex, button] of Array.from(list.children).entries()) {
                    button.setAttribute("aria-pressed", String(selectedRoutes[side] === routeIndex));
                }
                maps[side].closePopup();
                refreshRoads();
            });
            list.append(row);
        }
    }
}

function updateGroupButtons() {
    for (const button of document.querySelectorAll("button[data-traffic-group]")) {
        const active = selectedGroup?.group === Number(button.dataset.trafficGroup);
        button.setAttribute("aria-pressed", String(active));
        if (button.classList.contains("traffic-marker")) {
            button.disabled = Boolean(selection);
            button.classList.toggle("is-muted", Boolean(selectedGroup && !active));
        } else {
            button.disabled = !results || busy;
        }
    }
    for (const anchor of document.querySelectorAll(".traffic-marker-anchor")) {
        const active = selectedGroup && anchor.dataset.groups.split(",").includes(String(selectedGroup.group));
        anchor.classList.toggle("is-muted", Boolean(selectedGroup && !active));
    }
}

function selectTrafficGroup(number) {
    if (!results || busy) return;
    if (selection) setSelection(null);
    selectedGroup = results.group_routes.find((group) => group.group === number) ?? null;
    selectedRoutes.before = null;
    selectedRoutes.after = null;
    groupFilter.value = selectedGroup ? String(selectedGroup.group) : "all";
    updateGroupButtons();
    renderRoutePanel();
    for (const map of Object.values(maps)) map.closePopup();
    refreshRoads();
}

function updateGroupFilter() {
    const all = element("option", "", "All Groups");
    all.value = "all";
    groupFilter.replaceChildren(all);
    groupFilter.hidden = !results;
    if (!results) return;
    for (const group of results.group_routes) {
        const option = element("option", "", `Group ${group.group}`);
        option.value = group.group;
        groupFilter.append(option);
    }
}

function invalidateResults() {
    feedback();
    if (!results) return;
    results = null;
    edgeResults = new Map();
    selectedGroup = null;
    selectedRoutes.before = null;
    selectedRoutes.after = null;
    updateGroupFilter();
    renderRoutePanel();
    updateGroupButtons();
    for (const map of Object.values(maps)) map.closePopup();
    refreshRoads();
    refreshMarkers();
    showMetrics();
}

function applyScenario(name) {
    setSelection(null);
    invalidateResults();
    if (scenarioOptions.has(name)) {
        groupList.scrollTop = 0;
        groups = scenarioOptions.get(name).od_pairs.map((pair) => ({
            origin: {...pair.origin},
            destination: {...pair.destination},
            demand_veh_per_hour: pair.demand_veh_per_hour,
        }));
    }
    renderGroups();
}

function updateControls() {
    for (const id of ["scenario-select", "add-group", "reset-button", "optimize-button"]) {
        byId(id).disabled = !ready || busy;
    }
    for (const control of groupList.querySelectorAll("button, input")) {
        control.disabled = busy || (control.classList.contains("group-view") && !results);
    }
    optimizeButton.setAttribute("aria-busy", String(busy));
    const label = byId("optimize-label") || optimizeButton;
    label.textContent = busy ? "Optimizing…" : "Optimize Traffic";
}

async function optimize() {
    if (!ready || busy) return;
    invalidateResults();
    if (!groups.length) {
        feedback("Add at least one vehicle group.", "error");
        return;
    }
    const pairs = [];
    for (const [index, group] of groups.entries()) {
        const demand = Number(group.demand_veh_per_hour);
        if (!group.origin || !group.destination) {
            feedback(`Select both endpoints for group ${index + 1}.`, "error");
            return;
        }
        if (!Number.isFinite(demand) || demand <= 0) {
            feedback(`Enter a positive demand for group ${index + 1}.`, "error");
            return;
        }
        pairs.push({origin: group.origin, destination: group.destination, demand_veh_per_hour: demand});
    }

    setSelection(null);
    busy = true;
    updateControls();
    feedback("Optimizing the selected traffic demand…", "loading");
    try {
        results = await api("/api/optimization", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({od_pairs: pairs}),
        });
        edgeResults = new Map(results.edges.map((edge) => [edge.edge_id, edge]));
        updateGroupFilter();
        for (const [index, pair] of results.od_pairs.entries()) {
            groups[index].resolved = {origin: pair.origin, destination: pair.destination};
        }
        for (const map of Object.values(maps)) map.closePopup();
        refreshRoads();
        showMetrics();
        renderGroups();
        feedback();
    } catch (error) {
        feedback(error.message, "error");
    } finally {
        busy = false;
        updateControls();
    }
}

scenarioSelect.addEventListener("change", () => applyScenario(scenarioSelect.value));
byId("add-group").addEventListener("click", () => {
    groups.push({origin: null, destination: null, demand_veh_per_hour: ""});
    scenarioSelect.value = "custom";
    invalidateResults();
    renderGroups();
    groupList.scrollTop = groupList.scrollHeight;
    setSelection({index: groups.length - 1, kind: "origin"});
});
cancelSelection.addEventListener("click", () => setSelection(null));
byId("reset-button").addEventListener("click", () => {
    scenarioSelect.value = "low";
    applyScenario("low");
    setMode("compare");
    requestAnimationFrame(fitMaps);
});
byId("fit-study-area").addEventListener("click", () => {
    for (const map of Object.values(maps)) map.closePopup();
    fitMaps();
});
optimizeButton.addEventListener("click", optimize);
groupFilter.addEventListener("change", () => selectTrafficGroup(Number(groupFilter.value)));
for (const button of byId("map-tabs").querySelectorAll("button[data-mode]")) {
    button.addEventListener("click", () => setMode(button.dataset.mode));
}

async function initialize() {
    feedback("Loading the Prishtina road network…", "loading");
    try {
        const [network, scenarioResponse, context] = await Promise.all([
            api("/api/network"),
            api("/api/scenarios"),
            api("/static/map-context.geojson").catch(() => ({features: []})),
        ]);
        placeLabels = context.features.map((feature) => {
            const [longitude, latitude] = feature.geometry.coordinates;
            const {name, kind} = feature.properties;
            return {name, kind, position: L.latLng(latitude, longitude), minZoom: kind === "neighborhood" ? 11 : 13.25};
        });
        addRoadNetwork(network);
        for (const scenario of scenarioResponse.scenarios) scenarioOptions.set(scenario.name, scenario);
        scenarioSelect.value = "low";
        applyScenario("low");
        ready = true;
    } catch (error) {
        feedback(`Could not load the application. ${error.message} Reload to retry.`, "error");
    } finally {
        updateControls();
    }
}

showMetrics();
initialize();
