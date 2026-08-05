"""
export_web_data.py -- Stage 2: turn the Dijkstra results into the lightweight
GeoJSON/JSON the dashboard fetches. Mirrors the shape of the top-level
project's docs/data/*.geojson so the same "load once, restyle on slider move"
front-end pattern can be reused.

Outputs (paths from config.yaml -> web:):
  cities.geojson  -- one Point per city, with arrival_time_h + aura_radius_m
  edges.geojson   -- one straight LineString per rail link (the dashboard
                     draws it as a bulging curve client-side); arrival_time_h
                     is the time of the *later* endpoint, used for progressive
                     "lighting up" as the slider advances
  origin.geojson  -- the Madrid origin point
  metadata.json   -- title, model params, summary stats
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from build_graph import run as run_graph
from utils import ensure_dir, get_logger, hours_to_label, load_config, resolve_path

log = get_logger()


def build_cities_fc(nodes, arrival, cfg):
    model = cfg["model"]
    features = []
    for node_id, row in nodes.iterrows():
        a = arrival.get(node_id)
        radius = model["aura_radius_iberia_m"] if row["tier"] == "iberia" else model["aura_radius_hub_m"]
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(row["lon"]), float(row["lat"])]},
            "properties": {
                "id": node_id,
                "name": row["name"],
                "country": row["country"],
                "tier": row["tier"],
                "arrival_time_h": a,
                "arrival_label": hours_to_label(a) if a is not None else "unreachable",
                "aura_radius_m": radius,
                "is_origin": node_id == cfg["origin"]["id"],
            },
        })
    return {"type": "FeatureCollection", "features": features}


def build_edges_fc(nodes, edges, arrival):
    features = []
    for _, row in edges.iterrows():
        a_from, a_to = arrival.get(row["from"]), arrival.get(row["to"])
        if a_from is None or a_to is None:
            continue
        arrival_h = max(a_from, a_to)
        n1, n2 = nodes.loc[row["from"]], nodes.loc[row["to"]]
        cross_border = n1["country"] != n2["country"]
        speed_tier = "conventional" if row["mode"] == "conventional" else "hsr"
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [float(n1["lon"]), float(n1["lat"])],
                    [float(n2["lon"]), float(n2["lat"])],
                ],
            },
            "properties": {
                "from": row["from"], "to": row["to"],
                "from_name": n1["name"], "to_name": n2["name"],
                "hours": float(row["hours"]), "mode": row["mode"],
                "speed_tier": speed_tier,
                "cross_border": bool(cross_border),
                "arrival_time_h": arrival_h,
            },
        })
    return {"type": "FeatureCollection", "features": features}


def build_origin_fc(nodes, cfg):
    origin_id = cfg["origin"]["id"]
    row = nodes.loc[origin_id]
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(row["lon"]), float(row["lat"])]},
            "properties": {"id": origin_id, "name": row["name"]},
        }],
    }


def build_metadata(nodes, edges, arrival, cfg):
    reached = {k: v for k, v in arrival.items() if v is not None}
    farthest_id = max(reached, key=reached.get)
    countries = sorted(set(nodes.loc[list(reached.keys()), "country"]))
    return {
        "title": cfg["project"]["title"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "origin": cfg["origin"]["name"],
        "max_time_hours": cfg["model"]["max_time_hours"],
        "time_step_hours": cfg["model"]["time_step_hours"],
        "node_count": len(nodes),
        "edge_count": len(edges),
        "reachable_node_count": len(reached),
        "countries_reached": countries,
        "farthest_city": nodes.loc[farthest_id, "name"],
        "farthest_hours": reached[farthest_id],
        "model_disclaimer": (
            "Curated city-hub graph with approximate real-world average "
            "travel times per direct rail service. Not a live timetable "
            "journey planner -- no frequencies, waiting or transfer times "
            "are modelled."
        ),
    }


def run():
    cfg = load_config()
    G, nodes, edges, arrival = run_graph(cfg)

    web = cfg["web"]
    ensure_dir(web["data_dir"])

    outputs = {
        web["cities"]: build_cities_fc(nodes, arrival, cfg),
        web["edges"]: build_edges_fc(nodes, edges, arrival),
        web["origin"]: build_origin_fc(nodes, cfg),
    }
    for path, payload in outputs.items():
        out = resolve_path(path)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        log.info("Wrote %s (%d features)", out, len(payload.get("features", [])))

    meta = build_metadata(nodes, edges, arrival, cfg)
    meta_path = resolve_path(web["metadata"])
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    log.info("Wrote %s", meta_path)
    log.info("Farthest reachable city: %s (%.1fh)", meta["farthest_city"], meta["farthest_hours"])

    return nodes, edges, arrival, meta


if __name__ == "__main__":
    run()
