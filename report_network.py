"""Verify the saved Phase 1 graphs and produce thesis statistics and figures."""

import json
import math
from collections import Counter
from itertools import islice
from pathlib import Path
import sys

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import networkx as nx
import osmnx as ox
from shapely.geometry import shape
from shapely.geometry import LineString


PROJECT_DIR = Path(__file__).resolve().parent
SPEED_SOURCES = ("posted", "class_median", "fallback")
MAIN_ROAD_CLASSES = {
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link",
}
MAIN_ROAD_COLOR = "#1b5972"
LOCAL_ROAD_COLOR = "#83929d"
TEXT_COLOR = "#172830"
ENDPOINT_COLOR = "#a13a28"
ATTRIBUTION = "© OpenStreetMap contributors  |  openstreetmap.org/copyright"


def verify_network(graph):
    """Check the directed graph's required attributes and count its features."""
    if not isinstance(graph, nx.MultiDiGraph):
        raise ValueError("Expected a directed NetworkX multigraph.")
    if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
        raise ValueError("The graph has no road network.")

    for node, attributes in graph.nodes(data=True):
        longitude = attributes["x"]
        latitude = attributes["y"]
        if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
            raise ValueError(f"Node {node} has invalid WGS84 coordinates.")

    directed_length_m = 0
    zero_length_edges = 0
    one_way_edges = 0
    edges_with_maxspeed = 0
    edges_with_directional_maxspeed = 0
    edges_with_lanes = 0
    edges_with_directional_lanes = 0
    speeds = []
    travel_times = []
    road_classes = Counter()
    speed_sources = dict.fromkeys(SPEED_SOURCES, 0)
    directed_pairs = Counter()

    for start, end, key, attributes in graph.edges(keys=True, data=True):
        edge = (start, end, key)
        length = attributes["length"]
        speed = attributes["speed_kph"]
        travel_time = attributes["travel_time"]
        if not math.isfinite(length) or length < 0:
            raise ValueError(f"Edge {edge} has invalid length: {length}.")
        if not math.isfinite(speed) or speed <= 0:
            raise ValueError(f"Edge {edge} has invalid speed: {speed}.")
        if not math.isfinite(travel_time) or travel_time < 0:
            raise ValueError(f"Edge {edge} has invalid free-flow time: {travel_time}.")
        if not math.isclose(travel_time, 3.6 * length / speed, rel_tol=1e-6):
            raise ValueError(f"Edge {edge} has inconsistent free-flow travel time.")

        source = attributes["speed_source"]
        if source not in SPEED_SOURCES:
            raise ValueError(f"Edge {edge} has unknown speed source: {source}.")
        highway = attributes["highway"]
        if not highway:
            raise ValueError(f"Edge {edge} is missing its OSM highway classification.")
        if not isinstance(attributes["oneway"], bool):
            raise ValueError(f"Edge {edge} has an invalid OSMnx one-way flag.")
        geometry = attributes.get("geometry")
        if not isinstance(geometry, LineString) or geometry.is_empty:
            raise ValueError(f"Edge {edge} needs a nonempty LineString.")
        for point, node in ((geometry.coords[0], start), (geometry.coords[-1], end)):
            node_coordinates = graph.nodes[node]
            if (
                len(point) != 2
                or not math.isclose(point[0], node_coordinates["x"], rel_tol=0, abs_tol=1e-9)
                or not math.isclose(point[1], node_coordinates["y"], rel_tol=0, abs_tol=1e-9)
            ):
                raise ValueError(f"Edge {edge} geometry does not match node {node}.")

        if isinstance(highway, list):
            highway = " + ".join(sorted(highway))
        road_classes[highway] += 1
        speed_sources[source] += 1
        directed_pairs[start, end] += 1
        directed_length_m += length
        speeds.append(speed)
        travel_times.append(travel_time)
        if length == 0:
            zero_length_edges += 1
        if attributes["oneway"]:
            one_way_edges += 1
        if attributes.get("maxspeed"):
            edges_with_maxspeed += 1
        if attributes.get("maxspeed:forward") or attributes.get("maxspeed:backward"):
            edges_with_directional_maxspeed += 1
        if attributes.get("lanes"):
            edges_with_lanes += 1
        if attributes.get("lanes:forward") or attributes.get("lanes:backward"):
            edges_with_directional_lanes += 1

    weak_components = list(nx.weakly_connected_components(graph))
    strong_components = list(nx.strongly_connected_components(graph))
    parallel_pair_counts = [count for count in directed_pairs.values() if count > 1]
    return {
        "nodes": graph.number_of_nodes(),
        "directed_edges": graph.number_of_edges(),
        "directed_edge_length_km": round(directed_length_m / 1000, 3),
        "zero_length_edges": zero_length_edges,
        "one_way_edges": one_way_edges,
        "self_loop_edges": nx.number_of_selfloops(graph),
        "ordered_node_pairs_with_parallel_edges": len(parallel_pair_counts),
        "directed_edges_in_parallel_groups": sum(parallel_pair_counts),
        "weakly_connected_components": len(weak_components),
        "largest_weak_component_nodes": max(map(len, weak_components)),
        "strongly_connected_components": len(strong_components),
        "largest_strong_component_nodes": max(map(len, strong_components)),
        "edges_by_highway_class": dict(sorted(road_classes.items())),
        "edges_with_maxspeed_tag": edges_with_maxspeed,
        "edges_with_directional_maxspeed_tag": edges_with_directional_maxspeed,
        "edges_with_lanes_tag": edges_with_lanes,
        "edges_with_directional_lanes_tag": edges_with_directional_lanes,
        "edges_by_speed_source": speed_sources,
        "speed_range_kph": [min(speeds), max(speeds)],
        "free_flow_travel_time_range_seconds": [min(travel_times), max(travel_times)],
    }


def verify_teaching_area(full_graph, teaching_graph, origin, destination):
    """Confirm that the teaching graph preserves the original road segments."""
    for node, attributes in teaching_graph.nodes(data=True):
        if node not in full_graph or full_graph.nodes[node] != attributes:
            raise ValueError(f"Teaching node {node} differs from the city graph.")

    for start, end, key, attributes in teaching_graph.edges(keys=True, data=True):
        original = full_graph.get_edge_data(start, end, key)
        if original != attributes:
            raise ValueError(f"Teaching edge {(start, end, key)} differs from the city graph.")

    if origin not in teaching_graph or destination not in teaching_graph or origin == destination:
        raise ValueError("The teaching origin and destination must be distinct graph nodes.")
    directed_graph = nx.DiGraph(teaching_graph)
    try:
        route_choices = nx.shortest_simple_paths(directed_graph, origin, destination)
        routes = list(islice(route_choices, 2))
    except nx.NetworkXNoPath:
        routes = []
    if len(routes) < 2:
        raise ValueError("The teaching area needs two distinct directed node paths.")
    return routes


def teaching_node_labels(graph, origin, destination):
    """Use the same short, deterministic labels in both teaching figures."""
    labels = {origin: "O", destination: "D"}
    next_number = 1
    for node in sorted(graph.nodes):
        if node != origin and node != destination:
            labels[node] = f"N{next_number}"
            next_number += 1
    return labels


def draw_road_map(ax, graph, boundary, labels=None, label_offsets=None):
    """Draw original road geometry in longitude and latitude."""
    main_roads = []
    local_roads = []
    for _, _, attributes in graph.edges(data=True):
        coordinates = list(attributes["geometry"].coords)
        highway = attributes["highway"]
        if isinstance(highway, str):
            highway = [highway]
        if MAIN_ROAD_CLASSES.intersection(highway):
            main_roads.append(coordinates)
        else:
            local_roads.append(coordinates)

    local_lines = LineCollection(
        local_roads, colors=LOCAL_ROAD_COLOR, linewidths=0.5, label="Other drivable streets"
    )
    main_lines = LineCollection(
        main_roads, colors=MAIN_ROAD_COLOR, linewidths=1.1,
        label="Motorway, trunk, primary and secondary roads",
    )
    if local_roads:
        ax.add_collection(local_lines)
    if main_roads:
        ax.add_collection(main_lines)

    for index, ring in enumerate(boundary["coordinates"]):
        longitude, latitude = zip(*ring)
        ax.plot(
            longitude, latitude, linestyle=(0, (5, 4)), color="#6d6062",
            linewidth=0.9, label="Study boundary" if index == 0 else None,
        )
    ax.autoscale_view()
    ax.margins(0.04)
    bottom, top = ax.get_ylim()
    center_latitude = (bottom + top) / 2
    ax.set_aspect(1 / math.cos(math.radians(center_latitude)))

    if labels is not None:
        if label_offsets is None:
            label_offsets = {}
        for node, label in labels.items():
            longitude = graph.nodes[node]["x"]
            latitude = graph.nodes[node]["y"]
            color = ENDPOINT_COLOR if label in ("O", "D") else TEXT_COLOR
            ax.scatter(longitude, latitude, s=17, color=color, zorder=4)
            offset = label_offsets.get(str(node))
            leader = None
            if offset is None:
                offset = (4, 4)
            else:
                leader = {"arrowstyle": "-", "color": "#6d6062", "linewidth": 0.55}
            ax.annotate(
                label, (longitude, latitude), xytext=offset, textcoords="offset points",
                ha="center" if leader else "left", va="center" if leader else "baseline",
                arrowprops=leader, color=color, fontsize=8, zorder=5,
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.35, "alpha": 0.9},
            )

    ax.set_axis_off()
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.02), fontsize=8, frameon=False)
    ax.annotate(
        "N", xy=(0.95, 0.93), xytext=(0.95, 0.85), xycoords="axes fraction",
        ha="center", color=TEXT_COLOR, arrowprops={"arrowstyle": "-|>", "color": TEXT_COLOR},
    )
    draw_scale(ax)


def draw_scale(ax):
    """Add a horizontal scale bar at its displayed latitude."""
    left, right = ax.get_xlim()
    bottom, top = ax.get_ylim()
    longitude = left + 0.04 * (right - left)
    latitude = bottom + 0.05 * (top - bottom)
    meters_per_degree = ox.distance.great_circle(latitude, longitude, latitude, longitude + 1)
    desired_length_m = 0.22 * (right - left) * meters_per_degree
    for length_m in (5000, 2000, 1000, 500, 200, 100, 50, 20, 10):
        if length_m <= desired_length_m:
            break
    end = longitude + length_m / meters_per_degree
    ax.plot([longitude, end], [latitude, latitude], linewidth=1.8, color=TEXT_COLOR)
    if length_m >= 1000:
        label = f"{length_m / 1000:g} km"
    else:
        label = f"{length_m} m"
    ax.annotate(
        label, ((longitude + end) / 2, latitude), xytext=(0, 4),
        textcoords="offset points", ha="center", color=TEXT_COLOR, fontsize=8,
        bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.4, "alpha": 0.9},
    )


def draw_teaching_graph(ax, graph, labels):
    """Draw every directed edge with space between parallel and reciprocal arcs."""
    positions = nx.spring_layout(nx.Graph(graph), seed=25)
    node_size = 470
    edges_by_direction = {}
    for start, end, key in sorted(graph.edges(keys=True)):
        edges_by_direction.setdefault((start, end), []).append((start, end, key))

    for (start, end), edges in edges_by_direction.items():
        styles = []
        for index in range(len(edges)):
            if (end, start) in edges_by_direction:
                curvature = 0.13 + 0.14 * index
            else:
                curvature = 0.18 * (index - (len(edges) - 1) / 2)
            styles.append(f"arc3,rad={curvature}")
        nx.draw_networkx_edges(
            graph, positions, ax=ax, edgelist=edges, connectionstyle=styles,
            node_size=node_size, arrows=True, arrowsize=14, width=1.1,
            edge_color=MAIN_ROAD_COLOR,
        )

    colors = []
    for node in graph:
        color = ENDPOINT_COLOR if labels[node] in ("O", "D") else TEXT_COLOR
        colors.append(color)
    nx.draw_networkx_nodes(graph, positions, ax=ax, node_size=node_size, node_color=colors)
    nx.draw_networkx_labels(graph, positions, labels=labels, ax=ax, font_color="white", font_size=8)
    ax.set_aspect("equal")
    ax.margins(0.14)
    ax.set_axis_off()


def save_figure(figure, ax, title, path, subtitle=None, bottom=0.12):
    ax.set_title(title, color=TEXT_COLOR, loc="left", fontsize=14, pad=10)
    footer = ATTRIBUTION
    if subtitle is not None:
        footer = subtitle + "\n" + footer
    figure.text(0.04, 0.04, footer, color=TEXT_COLOR, fontsize=8, linespacing=1.5)
    figure.subplots_adjust(left=0.04, right=0.96, top=0.90, bottom=bottom)
    figure.savefig(path, dpi=300, facecolor="white")
    plt.close(figure)


def generate_report(project_dir=PROJECT_DIR):
    data_dir = project_dir / "data"
    docs_dir = project_dir / "docs"
    figures_dir = docs_dir / "figures"
    full_graph_file = data_dir / "prishtina.graphml"
    teaching_graph_file = data_dir / "teaching_area.graphml"
    missing_graphs = [
        path.name for path in (full_graph_file, teaching_graph_file) if not path.is_file()
    ]
    if missing_graphs:
        missing_names = ", ".join(missing_graphs)
        raise FileNotFoundError(
            f"Missing GraphML in data/: {missing_names}. Run road_network.py to build the graphs first."
        )
    full_graph = ox.load_graphml(full_graph_file)
    teaching_graph = ox.load_graphml(teaching_graph_file)
    areas = json.loads((data_dir / "study_areas.geojson").read_text(encoding="utf-8"))
    features = {feature["properties"]["name"]: feature for feature in areas["features"]}
    full_area = features["prishtina"]
    teaching_area = features["teaching_area"]
    origin = teaching_area["properties"]["origin"]
    destination = teaching_area["properties"]["destination"]

    for graph, area in ((full_graph, full_area), (teaching_graph, teaching_area)):
        stored_boundary = graph.graph.get("study_polygon_wkt")
        if stored_boundary is not None and stored_boundary != shape(area["geometry"]).wkt:
            raise ValueError("A study polygon changed. Rebuild the GraphML files before reporting.")
    if full_graph.graph.get("osm_retrieved_at_utc") != teaching_graph.graph.get("osm_retrieved_at_utc"):
        raise ValueError("The two GraphML files were built from different OSM downloads.")

    statistics = {
        "prishtina": verify_network(full_graph),
        "teaching_area": verify_network(teaching_graph),
    }
    for name in ("osm_retrieved_at_utc", "osm_endpoint", "network_type"):
        if name in full_graph.graph:
            statistics["prishtina"][name] = full_graph.graph[name]
    routes = verify_teaching_area(full_graph, teaching_graph, origin, destination)
    labels = teaching_node_labels(teaching_graph, origin, destination)
    statistics["teaching_area"]["origin_osm_node"] = origin
    statistics["teaching_area"]["destination_osm_node"] = destination
    statistics["teaching_area"]["example_directed_routes_by_figure_label"] = [
        [labels[node] for node in route] for route in routes
    ]
    statistics["teaching_area"]["osm_node_ids_by_figure_label"] = {
        label: node for node, label in labels.items()
    }

    figures_dir.mkdir(parents=True, exist_ok=True)
    figure, ax = plt.subplots(figsize=(8.8, 8))
    draw_road_map(ax, full_graph, full_area["geometry"])
    save_figure(figure, ax, "Prishtina study road network", figures_dir / "prishtina_network.png", bottom=0.17)

    figure, ax = plt.subplots(figsize=(8, 6.5))
    draw_road_map(
        ax, teaching_graph, teaching_area["geometry"], labels=labels,
        label_offsets=teaching_area["properties"].get("label_offsets_points"),
    )
    save_figure(
        figure, ax, "Dardania–Ulpiana teaching area", figures_dir / "teaching_area_map.png",
        subtitle="O = origin  |  D = destination", bottom=0.22,
    )

    figure, ax = plt.subplots(figsize=(8, 6.5))
    draw_teaching_graph(ax, teaching_graph, labels)
    save_figure(
        figure, ax, "Directed road graph of the teaching area",
        figures_dir / "teaching_area_graph.png",
        subtitle="O = origin  |  D = destination  |  Arrows show permitted travel directions",
    )

    statistics_file = docs_dir / "network_statistics.json"
    statistics_file.write_text(json.dumps(statistics, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(statistics, indent=2))


if __name__ == "__main__":
    try:
        generate_report()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
