"""Render the four thesis figures from the saved system-optimal results."""

import json
import math

from report_bpr_figures import flow_label, style_chart
from report_network import ATTRIBUTION, MAIN_ROAD_COLOR, PROJECT_DIR, TEXT_COLOR, draw_road_map

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.patches import FancyArrowPatch
from matplotlib.ticker import MaxNLocator, StrMethodFormatter
import osmnx as ox


SCENARIO_NAMES = ("low", "moderate", "high")
INITIAL_COLOR = "#99aeb9"
OPTIMIZED_COLOR = MAIN_ROAD_COLOR
BACKGROUND_ROAD_COLOR = "#c8d1d7"


def save_plot(figure, title, caption, output_file):
    figure.suptitle(title, x=0.06, y=0.96, ha="left", color=TEXT_COLOR, fontsize=15)
    figure.text(0.06, 0.045, caption, color=TEXT_COLOR, fontsize=8, linespacing=1.5)
    figure.savefig(output_file, dpi=300, facecolor="white")
    plt.close(figure)


def draw_parallel_example(scenario, output_file):
    """Place the initial and optimized flows on the two directed parallel edges."""
    edges = sorted(scenario["edges"], key=lambda record: record["edge"][2])
    figure, axes = plt.subplots(1, 2, figsize=(9.4, 3.8))
    origin, destination = edges[0]["edge"][:2]
    flow_scale = max(
        max(edge["initial_flow"], edge["optimized_flow"]) for edge in edges
    )
    for ax, name, flow_key, time_key in (
        (axes[0], "Initial assignment", "initial_flow", "initial_total_vehicle_hours"),
        (axes[1], "System-optimal assignment", "optimized_flow", "optimized_total_vehicle_hours"),
    ):
        ax.set_title(
            f"{name}\n{scenario[time_key]:.4f} vehicle-hours",
            fontsize=11, color=TEXT_COLOR, linespacing=1.6,
        )
        for index, edge in enumerate(edges):
            if index == 0:
                curvature = -0.34
                label_height = 0.76
            else:
                curvature = 0.34
                label_height = 0.24
            flow = edge[flow_key]
            color = OPTIMIZED_COLOR if flow > 0 else INITIAL_COLOR
            ax.add_patch(FancyArrowPatch(
                (0.16, 0.50), (0.84, 0.50), transform=ax.transAxes,
                connectionstyle=f"arc3,rad={curvature}", arrowstyle="-|>",
                shrinkA=15, shrinkB=15, mutation_scale=16,
                linewidth=1.2 + 3.1 * flow / flow_scale, linestyle="-" if flow > 0 else "--",
                color=color, zorder=2,
            ))
            ax.text(
                0.50, label_height, f"Edge {edge['edge'][2]}  ·  {flow_label(flow)} veh/h",
                transform=ax.transAxes, ha="center", va="center", color=TEXT_COLOR, fontsize=10,
            )

        ax.scatter(
            [0.16, 0.84], [0.50, 0.50], transform=ax.transAxes, s=530,
            facecolor="white", edgecolor=MAIN_ROAD_COLOR, linewidth=1.4, zorder=3,
        )
        for horizontal_position, label in ((0.16, origin), (0.84, destination)):
            ax.text(
                horizontal_position, 0.50, label, transform=ax.transAxes, ha="center", va="center",
                color=TEXT_COLOR, fontsize=11, fontweight="bold", zorder=4,
            )
        ax.set_axis_off()

    figure.subplots_adjust(left=0.06, right=0.94, top=0.73, bottom=0.12, wspace=0.18)
    save_plot(
        figure, "Frank–Wolfe on two identical parallel roads",
        f"Both directed edges have a free-flow time of {edges[0]['free_flow_time_s']:g} s "
        f"and an estimated capacity of {flow_label(edges[0]['capacity'])} vehicles/h.",
        output_file,
    )


def draw_convergence(scenarios, output_file):
    """Show the objective at iteration zero and after each accepted update."""
    figure, axes = plt.subplots(1, 3, figsize=(12.4, 4.8))
    for ax, name in zip(axes, SCENARIO_NAMES):
        scenario = scenarios[name]
        iterations = [row["iteration"] for row in scenario["history"]]
        vehicle_hours = [row["total_vehicle_hours"] for row in scenario["history"]]
        objective_range = max(vehicle_hours) - min(vehicle_hours)
        if objective_range == 0:
            padding = max(0.001, max(vehicle_hours) * 0.0001)
            ax.set_ylim(vehicle_hours[0] - padding, vehicle_hours[0] + padding)
            objective_range = 2 * padding
        decimals = max(2, min(8, math.ceil(-math.log10(objective_range)) + 1))

        style_chart(ax, "y")
        ax.plot(
            iterations, vehicle_hours, color=OPTIMIZED_COLOR, linewidth=1.8,
            marker="o", markersize=3.8, markevery=max(1, len(iterations) // 12),
        )
        if len(iterations) > 1:
            ax.scatter(iterations[-1], vehicle_hours[-1], s=14, color=OPTIMIZED_COLOR, zorder=4)
        ax.set_title(
            f"{name.capitalize()}  ·  {flow_label(scenario['assigned_demand'])} veh/h",
            loc="left", color=TEXT_COLOR, fontsize=11, pad=9,
        )
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        if len(iterations) == 1:
            ax.set_xticks(iterations)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
        ax.yaxis.set_major_formatter(StrMethodFormatter(f"{{x:,.{decimals}f}}"))
        ax.set_xlabel("Iteration", color=TEXT_COLOR)
    figure.supylabel("Total system travel time (vehicle-hours)", x=0.027, color=TEXT_COLOR, fontsize=11)
    figure.subplots_adjust(left=0.11, right=0.97, top=0.78, bottom=0.22, wspace=0.42)
    save_plot(
        figure, "Total system travel time across Frank–Wolfe iterations",
        "Iteration 0 shows the initial free-flow assignment. Each panel uses its own axis ranges.",
        output_file,
    )


def map_edge_flows(graph, edge_records, flow_key):
    """Sum flows on exactly coincident map strokes, including reverse geometries."""
    flow_by_geometry = {}
    for record in edge_records:
        flow = record[flow_key]
        if flow > 0:
            geometry = graph.edges[tuple(record["edge"])]["geometry"]
            coordinates = tuple(geometry.coords)
            map_key = min(coordinates, coordinates[::-1])
            flow_by_geometry[map_key] = flow_by_geometry.get(map_key, 0) + flow
    return flow_by_geometry


def draw_prishtina_maps(graph, boundary, scenario_name, scenario, output_file):
    """Compare the same Prishtina extent using a common flow scale."""
    initial_flows = map_edge_flows(graph, scenario["edges"], "initial_flow")
    optimized_flows = map_edge_flows(graph, scenario["edges"], "optimized_flow")
    maximum_flow = max(max(initial_flows.values()), max(optimized_flows.values()))
    normalization = Normalize(vmin=0, vmax=maximum_flow)
    colors = LinearSegmentedColormap.from_list("comparison_flow", ("#d69b72", "#a13a28", "#5a2119"))
    figure, axes = plt.subplots(1, 2, figsize=(13.0, 7.5))
    extent = None
    for ax, name, flows in (
        (axes[0], "Initial traffic flows", initial_flows),
        (axes[1], "Optimized traffic flows", optimized_flows),
    ):
        draw_road_map(ax, graph, boundary)
        for layer in ax.collections:
            layer.set_color(BACKGROUND_ROAD_COLOR)
            layer.set_linewidth(0.42)
        ax.get_legend().remove()

        if extent is None:
            extent = (ax.get_xlim(), ax.get_ylim())
        ax.set_xlim(extent[0])
        ax.set_ylim(extent[1])
        sorted_geometries = sorted(flows, key=flows.get)
        line_flows = [flows[geometry] for geometry in sorted_geometries]
        traffic = LineCollection(
            sorted_geometries, cmap=colors, norm=normalization,
            linewidths=[0.7 + 2.0 * flow / maximum_flow for flow in line_flows],
            capstyle="round", zorder=3,
        )
        traffic.set_array(line_flows)
        ax.add_collection(traffic)
        ax.set_title(name, color=TEXT_COLOR, fontsize=11, pad=9)

    colorbar_axes = figure.add_axes([0.32, 0.15, 0.36, 0.022])
    colorbar = figure.colorbar(traffic, cax=colorbar_axes, orientation="horizontal")
    colorbar.set_label("Assigned flow (vehicles per hour)", color=TEXT_COLOR)
    colorbar.ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    figure.subplots_adjust(left=0.055, right=0.945, top=0.87, bottom=0.22, wspace=0.04)
    save_plot(
        figure, "Initial and optimized traffic flows in Prishtina",
        f"{scenario_name.capitalize()} scenario  ·  {flow_label(scenario['assigned_demand'])} simulated vehicles/h\n"
        "Gray roads carry zero flow. Exactly coincident map strokes sum their directed flows for display.\n"
        + ATTRIBUTION,
        output_file,
    )


def draw_scenario_comparison(scenarios, output_file):
    """Compare system travel time and the number of edges above capacity."""
    figure, axes = plt.subplots(1, 2, figsize=(11.4, 5.1), gridspec_kw={"width_ratios": [1.22, 1]})
    scenario_positions = range(len(SCENARIO_NAMES))
    bar_width = 0.35
    for ax, initial_key, optimized_key, ylabel, number_format in (
        (
            axes[0], "initial_total_vehicle_hours", "optimized_total_vehicle_hours",
            "Total system travel time (vehicle-hours)", "{:,.3f}",
        ),
        (
            axes[1], "initial_above_capacity_count", "optimized_above_capacity_count",
            "Directed edges above capacity", "{:,d}",
        ),
    ):
        style_chart(ax, "y")
        initial_values = [scenarios[name][initial_key] for name in SCENARIO_NAMES]
        optimized_values = [scenarios[name][optimized_key] for name in SCENARIO_NAMES]
        initial_bars = ax.bar(
            [index - bar_width / 2 for index in scenario_positions], initial_values, bar_width,
            color=INITIAL_COLOR, label="Initial",
        )
        optimized_bars = ax.bar(
            [index + bar_width / 2 for index in scenario_positions], optimized_values, bar_width,
            color=OPTIMIZED_COLOR, label="Optimized",
        )
        ax.bar_label(initial_bars, labels=[number_format.format(value) for value in initial_values],
                     padding=4, fontsize=8, color=TEXT_COLOR)
        ax.bar_label(optimized_bars, labels=[number_format.format(value) for value in optimized_values],
                     padding=4, fontsize=8, color=TEXT_COLOR)
        ax.set_ylim(0, 1.17 * max([1, *initial_values, *optimized_values]))
        ax.set_xticks(list(scenario_positions), labels=[name.capitalize() for name in SCENARIO_NAMES])
        ax.set_ylabel(ylabel, color=TEXT_COLOR)
    axes[1].yaxis.set_major_locator(MaxNLocator(integer=True))
    axes[0].legend(loc="upper left", ncol=2, frameon=False, fontsize=9)
    figure.subplots_adjust(left=0.11, right=0.97, top=0.84, bottom=0.18, wspace=0.29)
    save_plot(
        figure, "Initial and optimized results by Prishtina demand scenario",
        "Traffic demand is simulated. Optimized values use the final feasible assignment of each run.",
        output_file,
    )


def generate_figures(results, project_dir=PROJECT_DIR):
    """Create the required 300 dpi figures from the Phase 4 experiment results."""
    figures_dir = project_dir / "docs" / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    graph = ox.load_graphml(project_dir / "data" / "prishtina.graphml")
    areas_path = project_dir / "data" / "study_areas.geojson"
    areas = json.loads(areas_path.read_text(encoding="utf-8"))["features"]
    area = next(feature for feature in areas if feature["properties"]["name"] == "prishtina")
    scenarios = results["prishtina"]["scenarios"]
    map_scenario = "high"

    draw_parallel_example(results["manual"], figures_dir / "frank_wolfe_parallel_example.png")
    draw_convergence(scenarios, figures_dir / "frank_wolfe_convergence.png")
    draw_prishtina_maps(
        graph, area["geometry"], map_scenario, scenarios[map_scenario],
        figures_dir / "frank_wolfe_prishtina_maps.png",
    )
    draw_scenario_comparison(scenarios, figures_dir / "frank_wolfe_comparison.png")
