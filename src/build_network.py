"""
build_network.py -- Stage 2 of the pipeline.

Builds a routable NetworkX graph from the merged railway line geometries:

  * every line vertex becomes a graph node (vertices rounded to `node_round_m`
    so coincident vertices shared between segments / lines merge automatically);
  * consecutive vertices become weighted edges carrying length_km, speed_kmh
    and travel_time_h (= length_km / speed_kmh);
  * small gaps between *line endpoints* are bridged with a cKDTree snap within
    `snap_tolerance_m` (without collapsing a line onto itself);
  * railway stations are snapped to the nearest graph node.

Outputs a pickle (graph + node coordinates) plus the line/station GeoPackages
augmented with their graph-node references.

Run independently (requires Stage 1 output):
    python src/build_network.py
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils import load_config, get_logger, resolve_path, ensure_dir  # noqa: E402


class _UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        p = self.p
        root = a
        while p[root] != root:
            root = p[root]
        while p[a] != root:        # path compression
            p[a], a = root, p[a]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def build_network(cfg=None, log=None):
    import geopandas as gpd
    import networkx as nx
    from scipy.spatial import cKDTree

    cfg = cfg or load_config()
    log = log or get_logger()
    m = cfg["model"]
    speeds = {"conventional": float(m["conventional_speed_kmh"]),
              "hsr": float(m["hsr_speed_kmh"])}
    round_m = float(m["node_round_m"])
    snap_tol = float(m["snap_tolerance_m"])

    log.info("=" * 70)
    log.info("STAGE 2 | BUILD NETWORK")
    log.info("=" * 70)

    lines = gpd.read_file(resolve_path(cfg["outputs"]["merged_lines_gpkg"]))
    log.info("Loaded %d line features", len(lines))

    # ---- 1. assign node ids by rounded coordinate --------------------------- #
    coord_to_id: dict[tuple[int, int], int] = {}
    node_coord: list[tuple[float, float]] = []

    def node_id(x: float, y: float) -> int:
        key = (round(x / round_m), round(y / round_m))
        nid = coord_to_id.get(key)
        if nid is None:
            nid = len(node_coord)
            coord_to_id[key] = nid
            node_coord.append((x, y))
        return nid

    raw_edges = []          # (a, b, length_km, rail_type, speed, edge_uid)
    line_nodes_list = []    # per line: list of node ids
    start_nodes = np.empty(len(lines), dtype=np.int64)
    end_nodes = np.empty(len(lines), dtype=np.int64)

    for i, (geom, rtype, uid) in enumerate(
            zip(lines.geometry, lines["rail_type"], lines["edge_uid"])):
        coords = list(geom.coords)
        ids = [node_id(x, y) for x, y, *_ in coords]
        line_nodes_list.append(set(ids))
        start_nodes[i] = ids[0]
        end_nodes[i] = ids[-1]
        speed = speeds[rtype]
        for (x0, y0, *_), (x1, y1, *_), a, b in zip(coords[:-1], coords[1:], ids[:-1], ids[1:]):
            if a == b:
                continue
            length_km = float(np.hypot(x1 - x0, y1 - y0)) / 1000.0
            raw_edges.append((a, b, length_km, rtype, speed, int(uid)))

    n_nodes = len(node_coord)
    log.info("Initial nodes: %d | raw edges: %d", n_nodes, len(raw_edges))

    # ---- 2. snap nearby ENDPOINTS to bridge small gaps ---------------------- #
    uf = _UnionFind(n_nodes)
    if snap_tol > 0:
        coords_arr = np.asarray(node_coord)
        tree = cKDTree(coords_arr)
        # endpoint node ids and which line they belong to
        endpoint_ids = np.concatenate([start_nodes, end_nodes])
        endpoint_line = np.concatenate([np.arange(len(lines)), np.arange(len(lines))])
        bridged = 0
        for nid, li in zip(endpoint_ids, endpoint_line):
            x, y = coords_arr[nid]
            idxs = tree.query_ball_point((x, y), snap_tol)
            same_line = line_nodes_list[li]
            best, best_d = None, snap_tol + 1
            for j in idxs:
                if j == nid or j in same_line:
                    continue
                d = float(np.hypot(coords_arr[j, 0] - x, coords_arr[j, 1] - y))
                if d < best_d:
                    best, best_d = j, d
            if best is not None:
                uf.union(nid, best)
                bridged += 1
        log.info("Endpoint snaps within %.0f m: %d", snap_tol, bridged)

    # ---- 3. remap to compact node ids -------------------------------------- #
    root_to_new: dict[int, int] = {}
    final_coord: list[tuple[float, float]] = []

    def remap(old: int) -> int:
        r = uf.find(old)
        nn = root_to_new.get(r)
        if nn is None:
            nn = len(final_coord)
            root_to_new[r] = nn
            final_coord.append(node_coord[r])
        return nn

    G = nx.Graph()
    for a, b, length_km, rtype, speed, uid in raw_edges:
        na, nb = remap(a), remap(b)
        if na == nb:
            continue
        tt = length_km / speed
        if G.has_edge(na, nb):
            if tt < G[na][nb]["travel_time_h"]:
                G[na][nb].update(travel_time_h=tt, length_km=length_km,
                                 rail_type=rtype)
        else:
            G.add_edge(na, nb, travel_time_h=tt, length_km=length_km,
                       rail_type=rtype)

    # node coordinates for the final compact graph
    node_xy = np.asarray(final_coord)
    for i in range(len(final_coord)):
        if i not in G:
            G.add_node(i)
    log.info("Final graph: %d nodes | %d edges", G.number_of_nodes(),
             G.number_of_edges())

    # store remapped line endpoints
    lines["start_node"] = [remap(int(s)) for s in start_nodes]
    lines["end_node"] = [remap(int(e)) for e in end_nodes]

    # ---- 4. snap stations to nearest graph node ---------------------------- #
    stations = gpd.read_file(resolve_path(cfg["outputs"]["merged_stations_gpkg"]))
    tree = cKDTree(node_xy)
    sx = stations.geometry.x.to_numpy()
    sy = stations.geometry.y.to_numpy()
    dist, idx = tree.query(np.column_stack([sx, sy]), k=1)
    stations["nearest_node"] = idx.astype(int)
    stations["snap_distance_m"] = np.round(dist, 2)
    log.info("Snapped %d stations | median snap=%.1f m | max=%.1f m",
             len(stations), float(np.median(dist)), float(np.max(dist)))

    # ---- 5. persist -------------------------------------------------------- #
    ensure_dir(resolve_path(cfg["outputs"]["graph_pickle"]).parent)
    pickle_path = resolve_path(cfg["outputs"]["graph_pickle"])
    with open(pickle_path, "wb") as fh:
        pickle.dump({"graph": G, "node_xy": node_xy}, fh,
                    protocol=pickle.HIGHEST_PROTOCOL)
    lines.to_file(resolve_path(cfg["outputs"]["merged_lines_gpkg"]), driver="GPKG")
    stations.to_file(resolve_path(cfg["outputs"]["merged_stations_gpkg"]), driver="GPKG")
    log.info("Wrote graph -> %s", pickle_path.name)

    return G, node_xy, lines, stations


if __name__ == "__main__":
    build_network()
