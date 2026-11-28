"""Render the four Phase 3 figures from the calculated baseline assignments."""

import json

from bpr import bpr_travel_time
from report_network import (
    ATTRIBUTION,
    ENDPOINT_COLOR,
    MAIN_ROAD_COLOR,
    PROJECT_DIR,
    TEXT_COLOR,
    draw_road_map,
    save_figure,
    teaching_node_labels,
)

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.ticker import StrMethodFormatter
import networkx as nx
import osmnx as ox


MUTED_EDGE_COLOR = "#9aacb5"
OD_COLORS = (MAIN_ROAD_COLOR, "#c56f30", "#398b77", "#8b5f93")


def flow_label(flow):
    """Format a simulated hourly flow without unnecessary decimal places."""
    return f"{flow:,.1f}".removesuffix(".0")


def style_chart(ax, grid_axis):
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["bottom", "left"]].set_color("#91a0aa")
    ax.tick_params(colors=TEXT_COLOR)
    ax.grid(axis=grid_axis, color="#e1e7ea", linewidth=0.7)
    ax.set_axisbelow(True)


def draw_bpr_curve(sweep, labels, alpha, beta, output_file):
    """Show the travel time response for one actual edge of the teaching route."""
    highest_demand = max(sweep, key=lambda scenario: scenario["demand"])
    edge = max(highest_demand["edges"], key=lambda record: (record["ratio"], record["free_flow_time_s"]))
    edge_id = tuple(edge["edge"])
    start, end, _ = edge_id
    free_flow_time = edge["free_flow_time_s"]
    capacity = edge["capacity"]
    evaluated = []
    for scenario in sweep:
        result = next(record for record in scenario["edges"] if tuple(record["edge"]) == edge_id)
        evaluated.append(result)

    max_flow = max(1.35 * capacity, 1.08 * max(record["flow"] for record in evaluated))
    flow_values = [index * max_flow / 200 for index in range(201)]
    travel_times = []
    for flow in flow_values:
        travel_times.append(bpr_travel_time(free_flow_time, flow, capacity, alpha, beta))

    figure, ax = plt.subplots(figsize=(8.4, 5.7))
    style_chart(ax, "y")
    ax.axhline(free_flow_time, color="#647784", linestyle=":", label="Free-flow time")
    ax.axvline(capacity, color="#647784", linestyle="--", label="Estimated capacity")
    ax.plot(flow_values, travel_times, color=MAIN_ROAD_COLOR, linewidth=2.1, label="BPR function")
    ax.scatter(
        [record["flow"] for record in evaluated],
        [record["travel_time_s"] for record in evaluated],
        s=32, facecolor=ENDPOINT_COLOR, edgecolor="white", linewidth=0.55, zorder=4,
        label="Simulated demand levels",
    )
    ax.set_xlim(left=-0.015 * max_flow)
    ax.set_xlabel("Assigned flow (vehicles per hour)", color=TEXT_COLOR)
    ax.set_ylabel("Estimated travel time (seconds)", color=TEXT_COLOR)
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.legend(loc="upper left", fontsize=8, frameon=False)
    ax.set_title(
        "BPR travel time on a Dardania–Ulpiana road segment",
        loc="left", color=TEXT_COLOR, fontsize=14, pad=10,
    )
    figure.text(
        0.055, 0.042,
        f"{labels[start]} → {labels[end]}  |  Free-flow time {free_flow_time:.2f} s  |  "
        f"Estimated capacity {flow_label(capacity)} vehicles/h  |  α = {alpha:g}, β = {beta:g}\n"
        + ATTRIBUTION,
        color=TEXT_COLOR, fontsize=8, linespacing=1.5,
    )
    figure.subplots_adjust(left=0.14, right=0.96, top=0.90, bottom=0.22)
    figure.savefig(output_file, dpi=300, facecolor="white")
    plt.close(figure)


def draw_teaching_flows(graph, labels, scenario, output_file):
    """Annotate the teaching graph with the simulated flow and estimated capacity."""
    records = {tuple(record["edge"]): record for record in scenario["edges"]}
    positions = nx.spring_layout(nx.Graph(graph), seed=25)
    edges_by_direction = {}
    for start, end, key in sorted(graph.edges(keys=True)):
        edges_by_direction.setdefault((start, end), []).append((start, end, key))

    figure, ax = plt.subplots(figsize=(9.6, 8.8))
    node_size = 590
    for (start, end), edges in edges_by_direction.items():
        styles = []
        colors = []
        widths = []
        annotations = {}
        for index, edge in enumerate(edges):
            if (end, start) in edges_by_direction:
                curvature = 0.23 + 0.15 * index
            else:
                curvature = 0.22 * (index - (len(edges) - 1) / 2)
            styles.append(f"arc3,rad={curvature}")
            record = records.get(edge)
            active = record is not None and record["flow"] > 0
            colors.append(ENDPOINT_COLOR if active else MUTED_EDGE_COLOR)
            widths.append(2.4 if active else 1.1)
            if active:
                annotations[edge] = (
                    f"{flow_label(record['flow'])} / {flow_label(record['capacity'])}"
                )
            else:
                annotations[edge] = ""
        nx.draw_networkx_edges(
            graph, positions, edgelist=edges, connectionstyle=styles, ax=ax,
            node_size=node_size, arrows=True, arrowsize=14, width=widths, edge_color=colors,
        )
        edge_labels = nx.draw_networkx_edge_labels(
            graph, positions, edge_labels=annotations, connectionstyle=styles, ax=ax,
            node_size=node_size, font_size=8, rotate=False, font_color=ENDPOINT_COLOR,
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.75, "alpha": 0.96},
        )
        for edge, label in edge_labels.items():
            if not annotations[edge]:
                label.set_visible(False)

    nx.draw_networkx_nodes(
        graph, positions, ax=ax, node_size=node_size, node_color="white",
        edgecolors=MAIN_ROAD_COLOR, linewidths=1.15,
    )
    nx.draw_networkx_labels(
        graph, positions, labels=labels, ax=ax, font_color=TEXT_COLOR, font_size=9, font_weight="bold",
    )
    ax.set_aspect("equal")
    ax.margins(0.13)
    ax.set_axis_off()
    save_figure(
        figure, ax, "Initial assignment in the Dardania–Ulpiana teaching graph", output_file,
        subtitle=(
            f"O → D  |  Simulated demand {flow_label(scenario['demand'])} vehicles/h\n"
            "Labels show assigned flow / estimated capacity in vehicles/h. Gray edges carry zero flow."
        ),
    )


def draw_city_distribution(graph, boundary, scenario, output_file):
    """Plot assigned traffic on the actual Prishtina road geometries."""
    flow_by_geometry = {}
    for record in scenario["edges"]:
        if record["flow"] > 0:
            geometry = graph.edges[tuple(record["edge"])]["geometry"]
            coordinates = tuple(geometry.coords)
            geometry_key = min(coordinates, coordinates[::-1])
            flow_by_geometry[geometry_key] = flow_by_geometry.get(geometry_key, 0) + record["flow"]

    sorted_geometries = sorted(flow_by_geometry, key=flow_by_geometry.get)
    flows = [flow_by_geometry[geometry] for geometry in sorted_geometries]
    if not flows:
        raise ValueError("The moderate scenario has no assigned traffic to map.")
    max_flow = max(flows)
    figure, ax = plt.subplots(figsize=(9.5, 8.4))
    draw_road_map(ax, graph, boundary)
    for layer in ax.collections:
        layer.set_color("#c8d1d7")
        layer.set_linewidth(0.45)
    ax.get_legend().remove()

    traffic = LineCollection(
        sorted_geometries,
        cmap=LinearSegmentedColormap.from_list("assigned_flow", ("#d69b72", "#a13a28", "#5a2119")),
        norm=Normalize(vmin=0, vmax=max_flow),
        linewidths=[0.75 + 2.4 * flow / max_flow for flow in flows],
        capstyle="round",
        zorder=3,
    )
    traffic.set_array(flows)
    ax.add_collection(traffic)
    colorbar_axes = figure.add_axes([0.80, 0.26, 0.022, 0.48])
    colorbar = figure.colorbar(traffic, cax=colorbar_axes)
    colorbar.set_label("Assigned flow (vehicles per hour)", color=TEXT_COLOR)
    colorbar.ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    save_figure(
        figure, ax, "Initial traffic distribution in Prishtina", output_file,
        subtitle=(
            f"Simulated moderate demand  |  {flow_label(scenario['assigned_demand'])} assigned vehicles/h\n"
            "Gray roads carry zero flow. Flows sharing exactly the same map geometry are summed for display."
        ),
    )


def draw_shared_flows(labels, scenario, output_file):
    """Show the contribution of each origin–destination pair to shared edges."""
    assigned_ods = [od for od in scenario["ods"] if od["status"] == "assigned" and od["edges"]]
    assigned_routes = [{tuple(edge) for edge in od["edges"]} for od in assigned_ods]
    directed_edges = {}
    for od in assigned_ods:
        for edge in od["edges"]:
            directed_edges[tuple(edge)] = None
    shared_edges = []
    for edge in directed_edges:
        contributions = []
        for od, od_route in zip(assigned_ods, assigned_routes):
            contributions.append(od["demand"] if edge in od_route else 0)
        if sum(flow > 0 for flow in contributions) > 1:
            shared_edges.append((edge, contributions))
    if not shared_edges:
        raise ValueError("The teaching assignment has no shared directed edges.")

    figure, ax = plt.subplots(figsize=(8.5, max(4.3, 3.2 + 0.45 * len(shared_edges))))
    style_chart(ax, "x")
    row_positions = range(len(shared_edges))
    cumulative_flows = [0] * len(shared_edges)
    for index, od in enumerate(assigned_ods):
        flows = [contributions[index] for _, contributions in shared_edges]
        ax.barh(
            row_positions, flows, left=cumulative_flows, height=0.5,
            color=OD_COLORS[index % len(OD_COLORS)], label=f"{labels[od['origin']]} → {labels[od['destination']]}",
        )
        cumulative_flows = [previous + flow for previous, flow in zip(cumulative_flows, flows)]

    edge_labels = []
    for start, end, key in (edge for edge, _ in shared_edges):
        edge_labels.append(f"{labels[start]} → {labels[end]}  (key {key})")
    ax.set_yticks(list(row_positions), labels=edge_labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.15 * max(cumulative_flows))
    ax.set_xlabel("Assigned flow (vehicles per hour)", color=TEXT_COLOR)
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    for row, total in enumerate(cumulative_flows):
        ax.annotate(
            flow_label(total), (total, row), xytext=(6, 0), textcoords="offset points",
            va="center", color=TEXT_COLOR, fontsize=9,
        )
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncols=3, frameon=False, fontsize=8)
    ax.set_title("Accumulated traffic flow on shared directed segments", loc="left", color=TEXT_COLOR, pad=27)
    figure.text(
        0.055, 0.042,
        "Each bar adds the simulated demands of the OD pairs using the same directed edge.\n"
        + ATTRIBUTION,
        color=TEXT_COLOR, fontsize=8, linespacing=1.5,
    )
    figure.subplots_adjust(left=0.24, right=0.95, top=0.77, bottom=0.23)
    figure.savefig(output_file, dpi=300, facecolor="white")
    plt.close(figure)


def generate_figures(results, project_dir=PROJECT_DIR):
    """Write the four figures from the baseline results and saved Phase 1 graphs."""
    data_dir = project_dir / "data"
    figures_dir = project_dir / "docs" / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    teaching_graph = ox.load_graphml(data_dir / "teaching_area.graphml")
    city_graph = ox.load_graphml(data_dir / "prishtina.graphml")
    areas = json.loads((data_dir / "study_areas.geojson").read_text(encoding="utf-8"))
    boundaries = {
        feature["properties"]["name"]: feature["geometry"] for feature in areas["features"]
    }
    teaching = results["teaching"]
    labels = teaching_node_labels(teaching_graph, teaching["origin"], teaching["destination"])
    sweep = teaching["demand_sweep"]
    middle = sorted(sweep, key=lambda scenario: scenario["demand"])[len(sweep) // 2]

    draw_bpr_curve(sweep, labels, results["alpha"], results["beta"], figures_dir / "bpr_curve.png")
    draw_teaching_flows(teaching_graph, labels, middle, figures_dir / "bpr_teaching_flows.png")
    draw_city_distribution(
        city_graph, boundaries["prishtina"], results["prishtina"]["scenarios"]["moderate"],
        figures_dir / "bpr_prishtina_distribution.png",
    )
    draw_shared_flows(labels, teaching["multiple_od"], figures_dir / "bpr_shared_flows.png")
