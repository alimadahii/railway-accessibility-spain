"""
export_web_data.py -- Stage 4 of the pipeline.

Turns the processed accessibility dataset into lightweight, web-ready files for
the Leaflet dashboard in docs/:

  * docs/data/rail_edges.geojson   (geometry simplified for the web only)
  * docs/data/stations.geojson
  * docs/data/origin.geojson
  * docs/data/metadata.json

Geometry is simplified in the metric CRS, reprojected to EPSG:4326 and rounded
to 5 decimals to keep the payload small. The full-resolution data remains in
outputs/processed/. GeoJSON is written by hand so that NaN -> null, numbers are
rounded, and everything is valid UTF-8.

Run independently (requires Stage 3 output):
    python src/export_web_data.py
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils import load_config, get_logger, resolve_path, ensure_dir  # noqa: E402


def _clean(v):
    """JSON-safe scalar: NaN/inf -> None, numpy types -> python types."""
    if isinstance(v, (np.floating, float)):
        v = float(v)
        return None if (math.isnan(v) or math.isinf(v)) else round(v, 6)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v


def _round_coords(obj, ndigits=5):
    """Recursively round coordinate numbers in a GeoJSON geometry mapping."""
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(c), ndigits) for c in obj]
        return [_round_coords(o, ndigits) for o in obj]
    return obj


def _features(gdf, fields):
    from shapely.geometry import mapping
    feats = []
    geom_name = gdf.geometry.name
    for _, row in gdf.iterrows():
        geom = mapping(row[geom_name])
        geom["coordinates"] = _round_coords(geom["coordinates"])
        props = {k: _clean(row[k]) for k in fields}
        feats.append({"type": "Feature", "properties": props, "geometry": geom})
    return feats


def _write_geojson(path, gdf, fields, log):
    fc = {"type": "FeatureCollection", "features": _features(gdf, fields)}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(fc, fh, ensure_ascii=False, separators=(",", ":"))
    log.info("Wrote %s (%d features, %.2f MB)", Path(path).name, len(gdf),
             Path(path).stat().st_size / 1e6)


def export_web_data(cfg=None, log=None, result=None):
    import geopandas as gpd

    cfg = cfg or load_config()
    log = log or get_logger()
    web_crs = cfg["crs"]["web"]
    simp = float(cfg["model"]["web_simplification_tolerance_m"])
    max_h = float(cfg["model"]["max_time_hours"])

    log.info("=" * 70)
    log.info("STAGE 4 | EXPORT WEB DATA  (-> %s, simplify %.0f m)", web_crs, simp)
    log.info("=" * 70)

    if result is None:
        gpkg = resolve_path(cfg["outputs"]["accessibility_gpkg"])
        lines = gpd.read_file(gpkg, layer="rail_edges")
        stations = gpd.read_file(gpkg, layer="stations")
        # origin must be recomputed when running standalone
        from compute_accessibility import _resolve_origin
        import pickle
        with open(resolve_path(cfg["outputs"]["graph_pickle"]), "rb") as fh:
            node_xy = pickle.load(fh)["node_xy"]
        origin = _resolve_origin(cfg, log, stations, node_xy)
    else:
        lines, stations, origin = result["lines"], result["stations"], result["origin"]

    comp_crs = lines.crs

    # ---- simplify (metric) then reproject to web CRS ----------------------- #
    web_lines = lines.copy()
    if simp > 0:
        web_lines["geometry"] = web_lines.geometry.simplify(simp, preserve_topology=False)
        web_lines = web_lines[~web_lines.geometry.is_empty & web_lines.geometry.notna()]
    web_lines = web_lines.to_crs(web_crs)
    web_stations = stations.to_crs(web_crs)

    # stable web ids
    web_lines = web_lines.reset_index(drop=True)
    web_lines["id"] = web_lines.index.astype(int)
    web_stations = web_stations.reset_index(drop=True)
    web_stations["id"] = web_stations.index.astype(int)

    ensure_dir(resolve_path(cfg["web"]["data_dir"]))

    edge_fields = ["id", "rail_type", "source_layer", "length_km", "speed_kmh",
                   "travel_time_h", "arrival_time_h", "arrival_time_avg_h",
                   "time_bin_min", "time_bin_index", "reachable_12h"]
    _write_geojson(resolve_path(cfg["web"]["rail_edges"]), web_lines, edge_fields, log)

    station_fields = ["id", "station_name", "rail_type", "arrival_time_h",
                      "time_bin_min", "time_bin_index", "reachable_12h",
                      "snap_distance_m"]
    _write_geojson(resolve_path(cfg["web"]["stations"]), web_stations, station_fields, log)

    # ---- origin.geojson ---------------------------------------------------- #
    origin_fc = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "origin_name": origin["origin_name"],
                "origin_method": origin["origin_method"],
                "longitude": origin["longitude"],
                "latitude": origin["latitude"],
                "snap_distance_m": origin["snap_distance_m"],
            },
            "geometry": {"type": "Point",
                         "coordinates": [origin["longitude"], origin["latitude"]]},
        }],
    }
    with open(resolve_path(cfg["web"]["origin"]), "w", encoding="utf-8") as fh:
        json.dump(origin_fc, fh, ensure_ascii=False, indent=2)
    log.info("Wrote origin.geojson (%s)", origin["origin_name"])

    # ---- metadata.json ----------------------------------------------------- #
    def km(mask=None):
        d = lines if mask is None else lines[mask]
        return round(float(d["length_km"].sum()), 1)

    conv = lines["rail_type"] == "conventional"
    hsr = lines["rail_type"] == "hsr"
    reach = lines["reachable_12h"] == True  # noqa: E712
    st_reach = stations["reachable_12h"] == True  # noqa: E712

    meta = {
        "project_title": cfg["project"]["title"],
        "origin_name": origin["origin_name"],
        "origin_method": origin["origin_method"],
        "origin_coordinates": {"longitude": origin["longitude"],
                               "latitude": origin["latitude"]},
        "origin_snap_distance_m": origin["snap_distance_m"],
        "conventional_speed_kmh": cfg["model"]["conventional_speed_kmh"],
        "hsr_speed_kmh": cfg["model"]["hsr_speed_kmh"],
        "max_time_hours": cfg["model"]["max_time_hours"],
        "time_step_minutes": cfg["model"]["time_step_minutes"],
        "number_of_edges": int(len(lines)),
        "number_of_stations": int(len(stations)),
        "reachable_edges_12h": int(reach.sum()),
        "reachable_stations_12h": int(st_reach.sum()),
        "total_network_length_km": km(),
        "reachable_network_length_12h_km": km(reach),
        "total_conventional_length_km": km(conv),
        "total_hsr_length_km": km(hsr),
        "reachable_conventional_length_12h_km": km(conv & reach),
        "reachable_hsr_length_12h_km": km(hsr & reach),
        "conventional_stations_total": int(conv.sum()) if False else int((stations["rail_type"] == "conventional").sum()),
        "hsr_stations_total": int((stations["rail_type"] == "hsr").sum()),
        "crs_computation": str(comp_crs),
        "crs_web": web_crs,
        "preprocessing_date": _dt.date.today().isoformat(),
        "model_note": ("Simplified speed-based potential-accessibility model. "
                       "travel_time = segment_length_km / assumed_average_speed. "
                       "Conventional rail: {c} km/h; high-speed rail: {h} km/h.").format(
                           c=cfg["model"]["conventional_speed_kmh"],
                           h=cfg["model"]["hsr_speed_kmh"]),
        "caveats": [
            "Not based on real timetables, frequencies or service availability.",
            "No waiting time, dwell time or transfer scheduling is modelled.",
            "Transfers between conventional and high-speed networks are simplified "
            "(stations that fall within the snap tolerance share a graph node).",
            "Average speeds are assumed constant across the whole network.",
            "Historical / closed lines present in the source data may be included.",
            "Results represent POTENTIAL railway reachability, not scheduled travel time.",
        ],
    }
    with open(resolve_path(cfg["web"]["metadata"]), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    log.info("Wrote metadata.json")
    log.info("Reachable network within %dh: %.0f / %.0f km",
             int(max_h), meta["reachable_network_length_12h_km"],
             meta["total_network_length_km"])
    return meta


if __name__ == "__main__":
    export_web_data()
