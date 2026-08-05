"""
build_graph.py -- Stage 1: load the curated city-hub graph and run Dijkstra
from Madrid.

Reads:  europe_madrid/data/nodes.csv, europe_madrid/data/edges.csv
Model:  travel_time_hours is given directly per edge (curated from public
        average timetable durations for real direct rail services -- see
        europe_madrid/README.md for the full disclaimer). This is a
        POTENTIAL-reachability model: no live timetables, frequencies or
        transfer waiting times are involved.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

import pandas as pd

from utils import get_logger, load_config, resolve_path

log = get_logger()


def load_nodes(cfg: dict) -> pd.DataFrame:
    path = resolve_path(cfg["paths"]["nodes_csv"])
    df = pd.read_csv(path)
    log.info("Loaded %d nodes from %s", len(df), path.name)
    return df.set_index("id", drop=False)


def load_edges(cfg: dict) -> pd.DataFrame:
    path = resolve_path(cfg["paths"]["edges_csv"])
    df = pd.read_csv(path)
    log.info("Loaded %d edges from %s", len(df), path.name)
    return df


def build_graph(nodes: pd.DataFrame, edges: pd.DataFrame):
    import networkx as nx

    G = nx.Graph()
    for node_id, row in nodes.iterrows():
        G.add_node(node_id, **row.to_dict())
    for _, row in edges.iterrows():
        if row["from"] not in G or row["to"] not in G:
            raise ValueError(f"Edge references unknown node: {row['from']} -> {row['to']}")
        G.add_edge(row["from"], row["to"], hours=float(row["hours"]), mode=row["mode"])
    return G


def compute_arrival_times(G, origin_id: str) -> Dict[str, float]:
    import networkx as nx

    if origin_id not in G:
        raise ValueError(f"Origin '{origin_id}' not found in the graph")
    arrival = nx.single_source_dijkstra_path_length(G, origin_id, weight="hours")
    unreachable = set(G.nodes) - set(arrival)
    if unreachable:
        log.warning("Unreachable nodes (check edges.csv connectivity): %s", sorted(unreachable))
    return arrival


def run(cfg: dict | None = None) -> Tuple["object", pd.DataFrame, pd.DataFrame, Dict[str, float]]:
    cfg = cfg or load_config()
    nodes = load_nodes(cfg)
    edges = load_edges(cfg)
    G = build_graph(nodes, edges)
    origin_id = cfg["origin"]["id"]
    arrival = compute_arrival_times(G, origin_id)
    farthest = max(arrival.items(), key=lambda kv: kv[1])
    log.info("Dijkstra from '%s' done | %d/%d nodes reached | farthest: %s (%.1fh)",
              origin_id, len(arrival), len(nodes), farthest[0], farthest[1])
    return G, nodes, edges, arrival


if __name__ == "__main__":
    run()
