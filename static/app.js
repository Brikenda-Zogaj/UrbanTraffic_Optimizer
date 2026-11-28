"use strict";

const byId = (id) => document.getElementById(id);
const scenarioSelect = byId("scenario-select");
const groupList = byId("vehicle-groups");
const optimizeButton = byId("optimize-button");
const selectionStatus = byId("selection-status");
const cancelSelection = byId("cancel-selection");
const scenarioOptions = new Map();
const nodes = new Map();
const parallelEdges = new Map();

let groups = [];
let roadGroups = [];
let roadBounds;
let results = null;
let edgeResults = new Map();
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

const fieldIds = {
    "initial-total": ["initial_total_vehicle_hours", 3, ""],
    "optimized-total": ["optimized_total_vehicle_hours", 3, ""],
    "initial-average": ["initial_average_travel_time_s", 2, " s"],
    "optimized-average": ["optimized_average_travel_time_s", 2, " s"],
    "initial-over": ["initial_above_capacity_count", 0, ""],
    "optimized-over": ["optimized_above_capacity_count", 0, ""],
    reduction: ["improvement_percent", 2, "%"],
    assigned: ["assigned_demand_veh_per_hour", null, " veh/h"],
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
    // Set the view before Canvas paths are drawn, so Leaflet has pixel bounds.
    fitMaps();
    const grouped = new Map();
    for (const feature of network.features) {
        const edge = feature.properties;
        const coordinates = feature.geometry.coordinates;
        const start = coordinates[0];
        const end = coordinates[coordinates.length - 1];

        for (const [nodeId, position] of [[edge.u, start], [edge.v, end]]) {
            if (!nodes.has(nodeId)) nodes.set(nodeId, {longitude: position[0], latitude: position[1], names: new Set()});
            if (edge.name) nodes.get(nodeId).names.add(edge.name);
        }
        const key = geometryKey(coordinates);
        if (!grouped.has(key)) grouped.set(key, {coordinates, edges: [], layers: {}});
        grouped.get(key).edges.push(edge);
        const pair = endpointPairKey(edge);
        if (!parallelEdges.has(pair)) parallelEdges.set(pair, []);
        parallelEdges.get(pair).push(edge);
    }
    roadGroups = [...grouped.values()];

    for (const [side, map] of Object.entries(maps)) {
        map.attributionControl.setPrefix(false);
        map.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>');
        L.geoJSON(network.study_area, {
            interactive: false,
            style: {color: "#859bb4", opacity: 0.7, weight: 1, fill: false, dashArray: "5 5"},
        }).addTo(map);
        for (const road of roadGroups) {
            const coordinates = L.GeoJSON.coordsToLatLngs(road.coordinates);
            road.layers[side] = L.polyline(coordinates, {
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
        if (synchronizing || mode !== "compare" || !roadBounds) return;
        synchronizing = true;
        target.setView(source.getCenter(), source.getZoom(), {animate: false});
        synchronizing = false;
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
}

function setMode(next) {
    const previous = mode === "after" ? maps.after : maps.before;
    const center = roadBounds ? previous.getCenter() : null;
    const zoom = roadBounds ? previous.getZoom() : null;
    mode = next;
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
        }
        synchronizing = false;
    });
}

function ratioFor(edge, side) {
    const result = edgeResults.get(edge.edge_id);
    return result ? result[side === "before" ? "initial_flow_to_capacity_ratio" : "optimized_flow_to_capacity_ratio"] : 0;
}

function refreshRoads() {
    for (const side of ["before", "after"]) {
        const active = [];
        for (const road of roadGroups) {
            let ratio = 0;
            let mainRoad = false;
            for (const edge of road.edges) {
                ratio = Math.max(ratio, ratioFor(edge, side));
                if (/^(motorway|trunk|primary|secondary)/.test(edge.highway)) mainRoad = true;
            }
            road.layers[side].setStyle({
                color: trafficColor(ratio),
                weight: ratio > 0 ? 4 : (mainRoad ? 2.2 : 1.4),
                opacity: ratio > 0 ? 1 : (mainRoad ? 0.93 : 0.77),
            });
            if (ratio > 0) active.push({layer: road.layers[side], ratio});
        }
        active.sort((left, right) => left.ratio - right.ratio);
        for (const {layer} of active) layer.bringToFront();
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
    const edges = [...options.values()].sort((a, b) => ratioFor(b, side) - ratioFor(a, side));
    const popup = element("section", "traffic-popup");
    const title = element("h3");
    const details = element("div", "traffic-popup-details");
    popup.append(title);
    if (edges.length > 1) {
        const label = element("label", "popup-direction-select", "Directed edge");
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
        details.append(element("p", "", `Estimated capacity: ${numberLabel(edge.capacity_veh_per_hour)} veh/h`));
        const data = edgeResults.get(edge.edge_id);
        if (!data) {
            details.append(element("p", "", `Free-flow time: ${numberLabel(edge.free_flow_time_s, 2)} s`));
            details.append(element("p", "", "Run optimization to see assigned traffic."));
            return;
        }
        const table = element("table");
        const values = [
            ["", "Before", "After"],
            ["Flow", `${numberLabel(data.initial_flow_veh_per_hour)} veh/h`, `${numberLabel(data.optimized_flow_veh_per_hour)} veh/h`],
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

function refreshMarkers() {
    for (const side of ["before", "after"]) {
        markerLayers[side].clearLayers();
        const seen = new Set();
        for (const group of groups) {
            for (const [kind, letter] of [["origin", "O"], ["destination", "D"]]) {
                const point = pointFor(group, kind);
                if (!point) continue;
                const key = `${kind}:${point.latitude}:${point.longitude}`;
                if (seen.has(key)) continue;
                seen.add(key);
                const pending = group[kind].node_id === undefined && !group.resolved?.[kind];
                const icon = L.divIcon({
                    className: "traffic-marker-icon",
                    html: `<span class="traffic-marker traffic-marker-${kind}${pending ? " is-pending" : ""}">${letter}</span>`,
                    iconSize: [22, 22],
                    iconAnchor: [11, 11],
                });
                L.marker([point.latitude, point.longitude], {
                    icon, interactive: false, keyboard: false, title: kind,
                }).addTo(markerLayers[side]);
            }
        }
    }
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
        header.append(element("span", "group-index", `Group ${index + 1}`));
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
    byId("total-demand").textContent = `${numberLabel(total)} veh/h`;
}

function showMetrics() {
    for (const [id, [key, places, unit]] of Object.entries(fieldIds)) {
        byId(id).textContent = results ? numberLabel(results[key], places) + unit : "—";
    }
    const status = byId("solver-status");
    status.textContent = results ? (statusLabels[results.status] || results.status) : "Awaiting optimization";
    status.dataset.status = results?.status || "";
}

function invalidateResults() {
    feedback();
    if (!results) return;
    results = null;
    edgeResults = new Map();
    for (const map of Object.values(maps)) map.closePopup();
    refreshRoads();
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
    for (const control of groupList.querySelectorAll("button, input")) control.disabled = busy;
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
optimizeButton.addEventListener("click", optimize);
for (const button of byId("map-tabs").querySelectorAll("button[data-mode]")) {
    button.addEventListener("click", () => setMode(button.dataset.mode));
}

async function initialize() {
    feedback("Loading the Prishtina road network…", "loading");
    try {
        const [network, scenarioResponse] = await Promise.all([api("/api/network"), api("/api/scenarios")]);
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
