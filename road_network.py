"""Prepare a directed road network from a local cache of OpenStreetMap data."""

import argparse
from datetime import datetime, timezone
from itertools import islice
import json
import math
from pathlib import Path
import re
from statistics import median
from tempfile import NamedTemporaryFile

import networkx as nx
import osmnx as ox
from shapely.geometry import LineString, Polygon, shape


DATA_DIR = Path(__file__).resolve().parent / "data"
STUDY_AREAS = DATA_DIR / "study_areas.geojson"
CANDIDATE_FILE = DATA_DIR / ".osm-cache" / "prishtina_candidate.graphml"
NETWORK_FILE = DATA_DIR / "prishtina.graphml"
TEACHING_FILE = DATA_DIR / "teaching_area.graphml"
OVERPASS_URL = "https://overpass-api.de/api"

# Modeling assumptions in km/h for classes with no usable local speed samples.
FALLBACK_SPEEDS = {
    "motorway": 100,
    "motorway_link": 50,
    "trunk": 70,
    "trunk_link": 40,
    "primary": 50,
    "primary_link": 40,
    "secondary": 50,
    "secondary_link": 40,
    "tertiary": 40,
    "tertiary_link": 30,
    "unclassified": 30,
    "residential": 30,
    "living_street": 10,
    "service": 20,
}
DEFAULT_SPEED = 30

ADDITIONAL_WAY_TAGS = (
    "maxspeed:forward",
    "maxspeed:backward",
    "maxspeed:conditional",
    "lanes:forward",
    "lanes:backward",
    "vehicle",
    "motor_vehicle",
    "motorcar",
)
SPLIT_ATTRIBUTES = (
    "osmid",
    "highway",
    "name",
    "maxspeed",
    "lanes",
    "oneway",
    "access",
    "speed_kph",
    "speed_source",
    *ADDITIONAL_WAY_TAGS,
)


def read_study_areas():
    """Read the reviewed polygons and their metadata from the GeoJSON file."""
    with STUDY_AREAS.open(encoding="utf-8") as file:
        feature_collection = json.load(file)

    areas = {}
    for feature in feature_collection["features"]:
        properties = feature["properties"]
        name = properties["name"]
        polygon = shape(feature["geometry"])
        if not isinstance(polygon, Polygon) or not polygon.is_valid or polygon.is_empty:
            raise ValueError(f"Study area {name} must be a valid WGS84 polygon.")
        west, south, east, north = polygon.bounds
        if west < -180 or east > 180 or south < -90 or north > 90:
            raise ValueError(f"Study area {name} has coordinates outside WGS84 bounds.")
        if name in areas:
            raise ValueError(f"Study area {name} appears more than once.")
        areas[name] = (polygon, properties)
    return areas


def download_candidate(polygon):
    """Download original OSMnx drive edges and record the retrieval date."""
    ox.settings.overpass_url = OVERPASS_URL
    # Cache the resulting unsimplified graph, with its original retrieval date.
    ox.settings.use_cache = False
    ox.settings.requests_timeout = 90
    # In a managed network the HTTPS proxy resolves the Overpass hostname.
    ox.settings.doh_url_template = None
    for tag in ADDITIONAL_WAY_TAGS:
        if tag not in ox.settings.useful_tags_way:
            ox.settings.useful_tags_way.append(tag)

    graph = ox.graph_from_polygon(
        polygon, network_type="drive", simplify=False, retain_all=True
    )
    graph.graph["osm_retrieved_at_utc"] = datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )
    graph.graph["osm_endpoint"] = OVERPASS_URL
    graph.graph["network_type"] = "drive"
    graph.graph["candidate_polygon_wkt"] = polygon.wkt
    return graph


def parse_posted_speed(raw_value):
    """Convert a single positive posted speed to km/h, if interpretable."""
    if raw_value is None:
        return None
    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*(km/h|kmh|kph|mph)?\s*",
        str(raw_value),
        flags=re.IGNORECASE,
    )
    if match is None:
        return None

    speed = float(match.group(1))
    if match.group(2) and match.group(2).lower() == "mph":
        speed *= 1.609344
    if not math.isfinite(speed) or speed <= 0:
        return None
    return speed


def estimate_travel_times(graph):
    """Attach numeric speed, provenance and free-flow seconds to raw edges."""
    observed_by_class = {}
    for _, _, edge in graph.edges(data=True):
        speed = parse_posted_speed(edge.get("maxspeed"))
        if speed is not None:
            road_class = edge["highway"]
            if road_class not in observed_by_class:
                observed_by_class[road_class] = {}
            # Count each mapped way once, independent of its length and directions.
            observed_by_class[road_class][edge["osmid"]] = speed

    class_medians = {}
    for road_class, speeds_by_way in observed_by_class.items():
        class_medians[road_class] = median(speeds_by_way.values())

    for _, _, edge in graph.edges(data=True):
        road_class = edge["highway"]
        speed = parse_posted_speed(edge.get("maxspeed"))
        if speed is not None:
            source = "posted"
        elif road_class in class_medians:
            speed = class_medians[road_class]
            source = "class_median"
        else:
            speed = FALLBACK_SPEEDS.get(road_class, DEFAULT_SPEED)
            source = "fallback"

        length = float(edge["length"])
        if not math.isfinite(length) or length < 0:
            raise ValueError("Road segment length must be finite and nonnegative.")
        edge["speed_kph"] = float(speed)
        edge["speed_source"] = source
        edge["travel_time"] = 3.6 * length / speed


def simplify_network(graph):
    """Remove shape-only nodes while retaining directions, tags and geometry."""
    graph = graph.copy()
    for start, end in graph.edges():
        if graph.number_of_edges(start, end) > 1:
            # Keep both ends so OSMnx never chooses between parallel raw edges
            # inside a chain of shape points.
            graph.nodes[start]["parallel_endpoint"] = True
            graph.nodes[end]["parallel_endpoint"] = True

    simplified = ox.simplification.simplify_graph(
        graph,
        node_attrs_include=["parallel_endpoint"],
        edge_attrs_differ=SPLIT_ATTRIBUTES,
        edge_attr_aggs={"length": sum, "travel_time": sum},
        remove_rings=False,
        track_merged=True,
    )
    for _, node in simplified.nodes(data=True):
        node.pop("parallel_endpoint", None)

    unaccounted_segments = set(graph.edges(keys=True))
    for start, end, key, edge in simplified.edges(keys=True, data=True):
        merged_segments = edge.pop("merged_edges", None)
        if merged_segments is None:
            original_edges = [(start, end, key)]
        else:
            original_edges = []
            for segment_start, segment_end in merged_segments:
                # Parallel endpoints are retained, so merged segments have one key.
                (segment_key,) = graph[segment_start][segment_end]
                original_edges.append((segment_start, segment_end, segment_key))
        for original_edge in original_edges:
            if original_edge not in unaccounted_segments:
                raise ValueError(f"Simplification produced an unexpected segment {original_edge}.")
            unaccounted_segments.remove(original_edge)

        if "geometry" not in edge:
            start_node = simplified.nodes[start]
            end_node = simplified.nodes[end]
            edge["geometry"] = LineString(
                [(start_node["x"], start_node["y"]), (end_node["x"], end_node["y"])]
            )

    if unaccounted_segments:
        raise ValueError("Simplification dropped original directed segments.")

    # Verify the additive weights survived contraction.
    for attribute in ("length", "travel_time"):
        before = math.fsum(edge[attribute] for _, _, edge in graph.edges(data=True))
        after = math.fsum(edge[attribute] for _, _, edge in simplified.edges(data=True))
        if not math.isclose(before, after, rel_tol=1e-10):
            raise ValueError(f"Simplification changed the total directed {attribute}.")
    return simplified


def build_teaching_graph(full_graph, polygon, origin, destination):
    """Keep complete directed edges inside the teaching polygon and check routes."""
    selected_edges = []
    for start, end, key, edge in full_graph.edges(keys=True, data=True):
        if polygon.covers(edge["geometry"]):
            selected_edges.append((start, end, key))
    teaching_graph = full_graph.edge_subgraph(selected_edges).copy()
    if origin == destination or origin not in teaching_graph or destination not in teaching_graph:
        raise ValueError("Teaching area must contain distinct origin and destination nodes.")

    # A parallel edge between the same nodes does not create a new route here.
    # This unweighted check only establishes that two node sequences exist.
    simple_graph = nx.DiGraph(teaching_graph)
    try:
        routes = list(islice(nx.shortest_simple_paths(simple_graph, origin, destination), 2))
    except nx.NetworkXNoPath:
        routes = []
    if len(routes) != 2:
        raise ValueError("Teaching area must contain two distinct directed routes.")
    teaching_graph.graph["study_area"] = "teaching_area"
    teaching_graph.graph["study_polygon_wkt"] = polygon.wkt
    return teaching_graph


def save_network(graph, path):
    """Verify the GraphML round trip before replacing the local file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".graphml", delete=False) as file:
        temporary_path = Path(file.name)
    try:
        ox.save_graphml(graph, temporary_path)
        restored = ox.load_graphml(temporary_path)
        if set(graph.nodes) != set(restored.nodes) or set(graph.edges) != set(restored.edges):
            raise ValueError("GraphML round trip changed node IDs or directed edge keys.")
        for node_id, node in graph.nodes(data=True):
            if node["x"] != restored.nodes[node_id]["x"] or node["y"] != restored.nodes[node_id]["y"]:
                raise ValueError(f"GraphML round trip changed coordinates of node {node_id}.")
        for start, end, key, edge in graph.edges(keys=True, data=True):
            if edge != restored.edges[start, end, key]:
                raise ValueError(f"GraphML round trip changed attributes of edge {(start, end, key)}.")
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true", help="Only cache the provisional OSM graph.")
    source_options = parser.add_mutually_exclusive_group()
    source_options.add_argument("--refresh", action="store_true", help="Download the provisional graph again.")
    source_options.add_argument("--rebuild", action="store_true", help="Rebuild from the local candidate cache.")
    args = parser.parse_args()

    try:
        use_saved_graphs = not (args.inspect or args.refresh or args.rebuild)
        if use_saved_graphs and NETWORK_FILE.is_file() and TEACHING_FILE.is_file():
            print("Using local GraphML files. Run report_network.py to verify and report them.")
            return

        areas = read_study_areas()
        candidate_polygon, _ = areas["prishtina_candidate"]
        if CANDIDATE_FILE.is_file() and not args.refresh:
            candidate = ox.load_graphml(CANDIDATE_FILE)
            if candidate.graph.get("candidate_polygon_wkt") != candidate_polygon.wkt:
                raise ValueError("The candidate polygon changed. Re-run with --refresh.")
        elif args.rebuild:
            raise ValueError("No local candidate graph. Run with --inspect to download it.")
        else:
            candidate = download_candidate(candidate_polygon)
            save_network(candidate, CANDIDATE_FILE)

        if args.inspect:
            print(f"Provisional OSM graph available at {CANDIDATE_FILE}")
            print(f"{len(candidate):,} raw nodes and {candidate.number_of_edges():,} directed edges.")
            return

        if "prishtina" not in areas or "teaching_area" not in areas:
            raise ValueError("Inspect the provisional graph and record both final polygons first.")

        city_polygon, _ = areas["prishtina"]
        teaching_polygon, teaching_properties = areas["teaching_area"]
        if not candidate_polygon.covers(city_polygon) or not city_polygon.covers(teaching_polygon):
            raise ValueError("The final city polygon must fit the candidate and contain the teaching area.")

        full_graph = ox.truncate.truncate_graph_polygon(candidate, city_polygon)
        # For ordinary cars, use the most specific mapped access restriction.
        excluded_edges = []
        for start, end, key, edge in full_graph.edges(keys=True, data=True):
            car_access = edge.get("access")
            for tag in ("vehicle", "motor_vehicle", "motorcar"):
                if tag in edge:
                    car_access = edge[tag]
            if edge["highway"] == "busway" or car_access in {"no", "private"}:
                excluded_edges.append((start, end, key))
        full_graph.remove_edges_from(excluded_edges)
        full_graph.remove_nodes_from(list(nx.isolates(full_graph)))
        if not full_graph.number_of_edges():
            raise ValueError("The selected Prishtina polygon contains no drivable edges.")
        estimate_travel_times(full_graph)
        full_graph = simplify_network(full_graph)
        full_graph.graph["study_area"] = "prishtina"
        full_graph.graph["study_polygon_wkt"] = city_polygon.wkt
        teaching_graph = build_teaching_graph(
            full_graph, teaching_polygon,
            teaching_properties["origin"], teaching_properties["destination"],
        )
        save_network(full_graph, NETWORK_FILE)
        save_network(teaching_graph, TEACHING_FILE)
        print(f"Saved {NETWORK_FILE} and {TEACHING_FILE}")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Road network preparation failed: {error}\n")


if __name__ == "__main__":
    main()
