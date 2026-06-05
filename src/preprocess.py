"""
preprocess.py -- Stage 1 of the pipeline.

Reads the four source shapefiles (conventional + HSR lines and stations),
inspects them, cleans the geometries, reprojects everything to the metric
computation CRS, tags each feature with `rail_type`, and writes two merged
GeoPackages into data/processed/.

Run independently:
    python src/preprocess.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils import (  # noqa: E402
    load_config, get_logger, read_vector, clean_lines, clean_points,
    ensure_dir, resolve_path,
)

LINE_NAME_FIELDS = ["LINE", "SECTION", "LINE_CODE"]   # used to label line segments
STATION_NAME_FIELDS = ["NAME", "NOMBRE", "ESTACION", "STATION", "NOM"]


def _pick_name_field(gdf, candidates):
    for c in candidates:
        if c in gdf.columns:
            return c
    return None


def _length_field(gdf):
    for c in ["LENGTH_KM", "LENGTH", "LONGITUD", "KM"]:
        if c in gdf.columns:
            return c
    return None


def preprocess(cfg=None, log=None):
    cfg = cfg or load_config()
    log = log or get_logger()
    comp_crs = cfg["crs"]["computation"]
    enc = cfg["io"]["shapefile_encoding"]
    exclude_closed = bool(cfg["model"].get("exclude_closed_lines", False))

    log.info("=" * 70)
    log.info("STAGE 1 | PREPROCESS  (reproject to %s)", comp_crs)
    log.info("=" * 70)

    # ----- LINES ------------------------------------------------------------ #
    lines_parts = []
    for rail_type, key in [("conventional", "conventional_lines"), ("hsr", "hsr_lines")]:
        gdf = read_vector(cfg["paths"][key], encoding=enc, log=log)
        if gdf.crs is None:
            log.warning("  %s has NO CRS -- assuming source EPSG:3034", key)
            gdf = gdf.set_crs("EPSG:3034")
        gdf = clean_lines(gdf, log=log)

        if exclude_closed and "CLOSURE" in gdf.columns:
            before = len(gdf)
            gdf = gdf[(gdf["CLOSURE"].fillna(0) == 0)].reset_index(drop=True)
            log.info("  excluded closed lines: %d -> %d", before, len(gdf))

        gdf = gdf.to_crs(comp_crs)
        name_f = _pick_name_field(gdf, LINE_NAME_FIELDS)
        gdf["rail_type"] = rail_type
        gdf["source_layer"] = key
        gdf["original_id"] = (
            gdf["F_ID"].astype(str) if "F_ID" in gdf.columns
            else gdf.index.astype(str)
        )
        gdf["line_name"] = gdf[name_f].astype(str) if name_f else ""
        keep = ["rail_type", "source_layer", "original_id", "line_name", "geometry"]
        lines_parts.append(gdf[keep])
        log.info("  -> %s lines ready: %d", rail_type, len(gdf))

    import pandas as pd
    import geopandas as gpd
    lines = gpd.GeoDataFrame(pd.concat(lines_parts, ignore_index=True),
                             crs=comp_crs)
    lines["edge_uid"] = lines.index.astype(int)

    # ----- STATIONS --------------------------------------------------------- #
    st_parts = []
    for rail_type, key in [("conventional", "conventional_stations"),
                           ("hsr", "hsr_stations")]:
        gdf = read_vector(cfg["paths"][key], encoding=enc, log=log)
        if gdf.crs is None:
            log.warning("  %s has NO CRS -- assuming source EPSG:3034", key)
            gdf = gdf.set_crs("EPSG:3034")
        gdf = clean_points(gdf, log=log)
        gdf = gdf.to_crs(comp_crs)
        name_f = _pick_name_field(gdf, STATION_NAME_FIELDS)
        if name_f is None:
            log.warning("  %s has no name field -- generating generic IDs", key)
            gdf["station_name"] = [f"{rail_type}_station_{i}" for i in range(len(gdf))]
        else:
            gdf["station_name"] = (
                gdf[name_f].astype(str).str.strip().replace("", "Unknown station")
            )
        gdf["rail_type"] = rail_type
        gdf["source_layer"] = key
        keep = ["station_name", "rail_type", "source_layer", "geometry"]
        st_parts.append(gdf[keep])
        log.info("  -> %s stations ready: %d", rail_type, len(gdf))

    stations = gpd.GeoDataFrame(pd.concat(st_parts, ignore_index=True), crs=comp_crs)
    stations["station_id"] = stations.index.astype(int)

    # ----- WRITE ------------------------------------------------------------ #
    ensure_dir(resolve_path(cfg["outputs"]["merged_lines_gpkg"]).parent)
    lines_path = resolve_path(cfg["outputs"]["merged_lines_gpkg"])
    stations_path = resolve_path(cfg["outputs"]["merged_stations_gpkg"])
    lines.to_file(lines_path, driver="GPKG")
    stations.to_file(stations_path, driver="GPKG")
    log.info("Wrote %s (%d lines)", lines_path.name, len(lines))
    log.info("Wrote %s (%d stations)", stations_path.name, len(stations))

    return lines, stations


if __name__ == "__main__":
    preprocess()
