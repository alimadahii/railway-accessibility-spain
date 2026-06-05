"""
compute_accessibility.py -- Stage 3 of the pipeline.

Resolves the Barcelona origin (preferring a 'Barcelona Sants' station, else the
configured fallback coordinates), runs a Dijkstra shortest-path over the railway
graph using travel_time_h as the edge weight, and assigns arrival times + 15-min
time bins to every line segment and station.

Writes the complete processed dataset (GeoPackage + CSV) to outputs/processed/.

Run independently (requires Stage 2 output):
    python src/compute_accessibility.py
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils import (  # noqa: E402
    load_config, get_logger, resolve_path, ensure_dir, hours_to_label,
)


def _resolve_origin(cfg, log, stations, node_xy):
    """Return dict with origin node id, name, method, lon, lat, snap_distance_m."""
    import geopandas as gpd
    from scipy.spatial import cKDTree

    keywords = cfg["origin"]["preferred_station_keywords"]
    names = stations["station_name"].astype(str)
    for kw in keywords:
        mask = names.str.contains(kw, case=False, na=False, regex=False)
        if mask.any():
            row = stations[mask].iloc[0]
            pt_wgs = gpd.GeoSeries([row.geometry], crs=stations.crs).to_crs(4326).iloc[0]
            log.info("Origin matched station '%s' (keyword '%s')",
                     row["station_name"], kw)
            return {
                "origin_node": int(row["nearest_node"]),
                "origin_name": str(row["station_name"]),
                "origin_method": f"station_name_match:'{kw}'",
                "longitude": round(float(pt_wgs.x), 6),
                "latitude": round(float(pt_wgs.y), 6),
                "snap_distance_m": round(float(row["snap_distance_m"]), 2),
            }

    # ---- fallback: configured coordinates -> nearest graph node ----------- #
    lon = float(cfg["origin"]["fallback_lon"])
    lat = float(cfg["origin"]["fallback_lat"])
    pt = gpd.GeoSeries.from_xy([lon], [lat], crs=4326).to_crs(stations.crs).iloc[0]
    dist, idx = cKDTree(node_xy).query([pt.x, pt.y], k=1)
    log.info("Origin from fallback coordinates (%.4f, %.4f); snapped %.1f m",
             lon, lat, float(dist))
    return {
        "origin_node": int(idx),
        "origin_name": cfg["origin"]["name"],
        "origin_method": "fallback_coordinates",
        "longitude": round(lon, 6),
        "latitude": round(lat, 6),
        "snap_distance_m": round(float(dist), 2),
    }


def _add_time_bins(df, hours_col, step_min):
    """Add time_bin_min / time_bin_index / time_bin_label from an hours column."""
    h = df[hours_col].to_numpy(dtype=float)
    with np.errstate(invalid="ignore"):
        bin_min = np.floor((h * 60.0) / step_min) * step_min
    df["time_bin_min"] = np.where(np.isfinite(bin_min), bin_min, np.nan)
    idx = df["time_bin_min"] / step_min
    df["time_bin_index"] = np.where(np.isfinite(idx), idx, np.nan)
    df["time_bin_label"] = [hours_to_label(v) if np.isfinite(v) else "unreachable"
                            for v in df[hours_col].to_numpy(dtype=float)]
    return df


def compute_accessibility(cfg=None, log=None):
    import geopandas as gpd
    import networkx as nx
    import pandas as pd

    cfg = cfg or load_config()
    log = log or get_logger()
    max_h = float(cfg["model"]["max_time_hours"])
    step = int(cfg["model"]["time_step_minutes"])

    log.info("=" * 70)
    log.info("STAGE 3 | COMPUTE ACCESSIBILITY (Dijkstra, weight=travel_time_h)")
    log.info("=" * 70)

    with open(resolve_path(cfg["outputs"]["graph_pickle"]), "rb") as fh:
        blob = pickle.load(fh)
    G, node_xy = blob["graph"], blob["node_xy"]
    lines = gpd.read_file(resolve_path(cfg["outputs"]["merged_lines_gpkg"]))
    stations = gpd.read_file(resolve_path(cfg["outputs"]["merged_stations_gpkg"]))

    origin = _resolve_origin(cfg, log, stations, node_xy)
    onode = origin["origin_node"]

    # ---- Dijkstra ---------------------------------------------------------- #
    lengths = nx.single_source_dijkstra_path_length(G, onode, weight="travel_time_h")
    arrival = np.full(node_xy.shape[0], np.inf)
    for nid, t in lengths.items():
        arrival[nid] = t
    n_reach_nodes = int(np.isfinite(arrival).sum())
    log.info("Reachable nodes: %d / %d", n_reach_nodes, len(arrival))

    # ---- per-segment (line) accessibility ---------------------------------- #
    s = arrival[lines["start_node"].to_numpy()]
    e = arrival[lines["end_node"].to_numpy()]
    arr_min = np.minimum(s, e)
    both = np.isfinite(s) & np.isfinite(e)
    arr_avg = np.where(both, (s + e) / 2.0, np.nan)

    speeds = {"conventional": float(cfg["model"]["conventional_speed_kmh"]),
              "hsr": float(cfg["model"]["hsr_speed_kmh"])}
    lines["length_km"] = (lines.geometry.length / 1000.0).round(4)
    lines["speed_kmh"] = lines["rail_type"].map(speeds)
    lines["travel_time_h"] = (lines["length_km"] / lines["speed_kmh"]).round(5)
    lines["arrival_time_start_h"] = np.where(np.isfinite(s), s.round(5), np.nan)
    lines["arrival_time_end_h"] = np.where(np.isfinite(e), e.round(5), np.nan)
    lines["arrival_time_h"] = np.where(np.isfinite(arr_min), arr_min.round(5), np.nan)
    lines["arrival_time_avg_h"] = np.where(np.isfinite(arr_avg), arr_avg.round(5), np.nan)
    lines["reachable_12h"] = np.isfinite(arr_min) & (arr_min <= max_h)
    _add_time_bins(lines, "arrival_time_h", step)

    log.info("Reachable segments within %dh: %d / %d",
             int(max_h), int(lines["reachable_12h"].sum()), len(lines))

    # ---- per-station accessibility ----------------------------------------- #
    st_arr = arrival[stations["nearest_node"].to_numpy()]
    stations["arrival_time_h"] = np.where(np.isfinite(st_arr), st_arr.round(5), np.nan)
    stations["reachable_12h"] = np.isfinite(st_arr) & (st_arr <= max_h)
    _add_time_bins(stations, "arrival_time_h", step)
    log.info("Reachable stations within %dh: %d / %d",
             int(max_h), int(stations["reachable_12h"].sum()), len(stations))

    # ---- write processed outputs ------------------------------------------- #
    gpkg = resolve_path(cfg["outputs"]["accessibility_gpkg"])
    csv = resolve_path(cfg["outputs"]["accessibility_csv"])
    ensure_dir(gpkg.parent)
    lines.to_file(gpkg, layer="rail_edges", driver="GPKG")
    stations.to_file(gpkg, layer="stations", driver="GPKG")
    lines.drop(columns=lines.geometry.name).to_csv(csv, index=False, encoding="utf-8")
    log.info("Wrote %s (layers: rail_edges, stations)", gpkg.name)
    log.info("Wrote %s", csv.name)

    return {"lines": lines, "stations": stations, "origin": origin,
            "arrival_nodes": arrival, "node_xy": node_xy}


if __name__ == "__main__":
    compute_accessibility()
