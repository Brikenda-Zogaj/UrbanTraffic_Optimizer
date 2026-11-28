"""Generate the worked example and the Dardania–Ulpiana Dijkstra figures."""

import json
import sys

from dijkstra import dijkstra
from report_network import (
    ENDPOINT_COLOR,
    PROJECT_DIR,
    TEXT_COLOR,
    draw_road_map,
    save_figure,
    teaching_node_labels,
)

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import FancyArrowPatch
import networkx as nx
import osmnx as ox
from shapely.geometry import shape


OTHER_EDGE_COLOR = "#647784"


def build_worked_example():
    """Construct a small graph with travel times that can be checked by hand."""
    graph = nx.MultiDiGraph()
    example_edges = (
        ("O", "A", 4),
        ("O", "B", 2),
        ("B", "A", 1),
        ("A", "C", 3),
        ("B", "C", 6),
        ("A", "D", 7),
        ("C", "D", 2),
        ("B", "D", 10),
    )
    for start, end, travel_time in example_edges:
        # At 10 m/s these illustrative distances give the stated travel times.
        graph.add_edge(start, end, travel_time=travel_time, length=10 * travel_time)
    return graph


def draw_weighted_graph(ax, graph, positions, labels, result, decimal_places):
    """Label each directed edge weight and highlight only the selected edge keys."""
    selected_edges = set(result["edges"])
    selected_nodes = set(result["nodes"])
    node_size = 590
    edges_by_direction = {}
    for start, end, key in sorted(graph.edges(keys=True)):
        edges_by_direction.setdefault((start, end), []).append((start, end, key))

    for (start, end), edges in edges_by_direction.items():
        arc_styles = []
        edge_colors = []
        edge_widths = []
        edge_labels = {}
        for index, edge in enumerate(edges):
            if (end, start) in edges_by_direction:
                curvature = 0.23 + 0.15 * index
            else:
                curvature = 0.22 * (index - (len(edges) - 1) / 2)
            arc_styles.append(f"arc3,rad={curvature}")
            edge_colors.append(ENDPOINT_COLOR if edge in selected_edges else OTHER_EDGE_COLOR)
            edge_widths.append(2.3 if edge in selected_edges else 1.1)
            cost = graph.edges[edge]["travel_time"]
            edge_labels[edge] = f"{cost:.{decimal_places}f}"

        arrows = nx.draw_networkx_edges(
            graph, positions, ax=ax, edgelist=edges, connectionstyle=arc_styles,
            node_size=node_size, arrows=True, arrowsize=14, width=edge_widths,
            edge_color=edge_colors,
        )
        for edge, arrow in zip(edges, arrows, strict=True):
            if edge in selected_edges:
                arrow.set_zorder(2)

        weight_labels = nx.draw_networkx_edge_labels(
            graph, positions, ax=ax, edge_labels=edge_labels, connectionstyle=arc_styles,
            node_size=node_size, font_size=8, rotate=False,
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.75, "alpha": 0.96},
        )
        for edge, label in weight_labels.items():
            label.set_color(ENDPOINT_COLOR if edge in selected_edges else TEXT_COLOR)
            label.set_zorder(3)

    node_borders = []
    fills = []
    for node in graph:
        if node in selected_nodes:
            node_borders.append(ENDPOINT_COLOR)
            fills.append("#faeee7")
        else:
            node_borders.append(OTHER_EDGE_COLOR)
            fills.append("white")
    nodes = nx.draw_networkx_nodes(
        graph, positions, ax=ax, node_size=node_size,
        node_color=fills, edgecolors=node_borders, linewidths=1.2,
    )
    nodes.set_zorder(4)
    node_labels = nx.draw_networkx_labels(
        graph, positions, labels=labels, ax=ax, font_color=TEXT_COLOR,
        font_size=9, font_weight="bold",
    )
    for label in node_labels.values():
        label.set_zorder(5)
    ax.set_aspect("equal")
    ax.margins(0.13)
    ax.set_axis_off()


def draw_worked_example(result, graph, destination_file):
    positions = {
        "O": (-2.35, 0),
        "A": (-0.75, 1.2),
        "B": (-0.75, -1.2),
        "C": (0.25, 0.05),
        "D": (1.8, 0),
    }
    labels = {node: node for node in graph}
    figure, ax = plt.subplots(figsize=(8.8, 5.6))
    draw_weighted_graph(ax, graph, positions, labels, result, decimal_places=0)
    ax.set_title("Worked example of Dijkstra’s algorithm", loc="left", color=TEXT_COLOR, fontsize=14)
    route = " → ".join(result["nodes"])
    figure.text(
        0.04, 0.07, f"{route}  |  {result['total_cost']:g} s total\nEdge labels show travel time in seconds.",
        color=TEXT_COLOR, fontsize=9, linespacing=1.6,
    )
    figure.subplots_adjust(left=0.04, right=0.96, top=0.90, bottom=0.16)
    figure.savefig(destination_file, dpi=300, facecolor="white")
    plt.close(figure)


def draw_teaching_route_map(graph, area, labels, result, destination_file):
    figure, ax = plt.subplots(figsize=(8, 6.8))
    label_offsets = dict(area["properties"].get("label_offsets_points", {}))
    label_offsets[str(result["nodes"][0])] = (14, 0)
    draw_road_map(
        ax, graph, area["geometry"], labels=labels,
        label_offsets=label_offsets,
    )
    route_geometries = []
    for edge in result["edges"]:
        route_geometries.append(graph.edges[edge]["geometry"])
    route_segments = [list(geometry.coords) for geometry in route_geometries]
    ax.add_collection(LineCollection(route_segments, colors="white", linewidths=5, zorder=2))
    ax.add_collection(LineCollection(
        route_segments, colors=ENDPOINT_COLOR, linewidths=3.2, zorder=3,
        label="Selected free-flow route",
    ))
    # Put direction markers on the two longest selected edges, away from node labels.
    longest_edges = sorted(result["edges"], key=lambda edge: graph.edges[edge]["length"], reverse=True)
    for edge in longest_edges[:2]:
        geometry = graph.edges[edge]["geometry"]
        if geometry.length == 0:
            continue
        tail = geometry.interpolate(0.54, normalized=True)
        tip = geometry.interpolate(0.68, normalized=True)
        ax.add_patch(FancyArrowPatch(
            tail.coords[0], tip.coords[0], arrowstyle="-|>,head_length=0.6,head_width=0.42",
            color=ENDPOINT_COLOR, mutation_scale=11, linewidth=0.8,
            shrinkA=0, shrinkB=0, zorder=3.5,
        ))
    ax.margins(x=0.08)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.02), fontsize=8, frameon=False)
    save_figure(
        figure, ax, "Dijkstra route in Dardania–Ulpiana", destination_file,
        subtitle=f"O = origin  |  D = destination  |  {result['distance_m']:.2f} m  |  {result['free_flow_time_s']:.2f} s",
        bottom=0.24,
    )


def generate_dijkstra_report(project_dir=PROJECT_DIR):
    graph_file = project_dir / "data" / "teaching_area.graphml"
    if not graph_file.is_file():
        raise FileNotFoundError("Missing data/teaching_area.graphml. Build the Phase 1 graphs first.")
    graph = ox.load_graphml(graph_file)
    areas_file = project_dir / "data" / "study_areas.geojson"
    features = json.loads(areas_file.read_text(encoding="utf-8"))["features"]
    area = next(feature for feature in features if feature["properties"]["name"] == "teaching_area")
    stored_boundary = graph.graph.get("study_polygon_wkt")
    if stored_boundary is not None and stored_boundary != shape(area["geometry"]).wkt:
        raise ValueError("The teaching boundary changed. Rebuild the Phase 1 graphs first.")
    origin = area["properties"]["origin"]
    destination = area["properties"]["destination"]
    labels = teaching_node_labels(graph, origin, destination)
    result = dijkstra(graph, origin, destination)
    if result is None:
        raise ValueError("No directed route exists between the teaching origin and destination.")

    example = build_worked_example()
    example_result = dijkstra(example, "O", "D")
    docs_dir = project_dir / "docs"
    figures_dir = docs_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    draw_worked_example(example_result, example, figures_dir / "dijkstra_example.png")

    figure, ax = plt.subplots(figsize=(9.6, 8.8))
    positions = nx.spring_layout(nx.Graph(graph), seed=25)
    draw_weighted_graph(ax, graph, positions, labels, result, decimal_places=2)
    route_text = " → ".join(labels[node] for node in result["nodes"])
    save_figure(
        figure, ax, "Dijkstra route in the teaching graph", figures_dir / "dijkstra_teaching_graph.png",
        subtitle=f"{route_text}  |  {result['total_cost']:.2f} s total\nEdge labels show estimated free-flow time in seconds.",
    )
    draw_teaching_route_map(graph, area, labels, result, figures_dir / "dijkstra_teaching_map.png")

    details = []
    for start, end, key in result["edges"]:
        edge = graph.edges[start, end, key]
        details.append({
            "start_osm_node": start,
            "end_osm_node": end,
            "key": key,
            "name": edge.get("name"),
            "length_m": edge["length"],
            "speed_kph": edge["speed_kph"],
            "free_flow_time_s": edge["travel_time"],
        })
    report = {
        "source_graph": "data/teaching_area.graphml",
        "osm_retrieved_at_utc": graph.graph.get("osm_retrieved_at_utc"),
        "weight": "travel_time",
        "cost_unit": "seconds",
        "origin_osm_node": origin,
        "destination_osm_node": destination,
        "nodes": result["nodes"],
        "node_labels": [labels[node] for node in result["nodes"]],
        "edges": result["edges"],
        "edge_details": details,
        "total_cost": result["total_cost"],
        "distance_m": result["distance_m"],
        "free_flow_time_s": result["free_flow_time_s"],
    }
    report_file = docs_dir / "dijkstra_result.json"
    report_file.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{route_text} | {result['distance_m']:.2f} m | {result['free_flow_time_s']:.2f} s")
    print(f"Saved {report_file.relative_to(project_dir)} and three figures in docs/figures.")


if __name__ == "__main__":
    try:
        generate_dijkstra_report()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
