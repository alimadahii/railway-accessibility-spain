"""
run_all.py -- run the full railway-accessibility pipeline end to end.

Stages:
  1. preprocess          (read + clean + reproject the four shapefiles)
  2. build_network       (graph + node snapping + station snapping)
  3. compute_accessibility (origin + Dijkstra + time bins -> processed gpkg/csv)
  4. export_web_data     (web GeoJSON + metadata.json for docs/)
  5. optional PNG preview (only if matplotlib is installed; --no-png to skip)

Usage:
    python src/run_all.py            # full pipeline + preview PNG
    python src/run_all.py --no-png   # skip the static preview
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils import load_config, get_logger, resolve_path, ensure_dir  # noqa: E402
from preprocess import preprocess  # noqa: E402
from build_network import build_network  # noqa: E402
from compute_accessibility import compute_accessibility  # noqa: E402
from export_web_data import export_web_data  # noqa: E402


def make_preview_png(cfg, log, result):
    """Optional dark static preview of the reachable network (best-effort)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:
        log.warning("Skipping PNG preview (matplotlib not available: %s)", e)
        return

    lines = result["lines"]
    origin = result["origin"]
    max_h = float(cfg["model"]["max_time_hours"])
    reach = lines[lines["reachable_12h"] == True]  # noqa: E712

    fig, ax = plt.subplots(figsize=(11, 12))
    fig.patch.set_facecolor("#070a0f")
    ax.set_facecolor("#070a0f")
    # context (all lines, faint)
    lines.plot(ax=ax, color="#1b2230", linewidth=0.4, zorder=1)
    # reachable conventional
    rc = reach[reach["rail_type"] == "conventional"]
    if len(rc):
        rc.plot(ax=ax, column="arrival_time_h", cmap="cool", linewidth=1.0, zorder=2)
    # reachable HSR (warmer + thicker)
    rh = reach[reach["rail_type"] == "hsr"]
    if len(rh):
        rh.plot(ax=ax, column="arrival_time_h", cmap="autumn", linewidth=2.4, zorder=3)

    import geopandas as gpd
    o = gpd.GeoSeries.from_xy([origin["longitude"]], [origin["latitude"]],
                              crs=4326).to_crs(lines.crs).iloc[0]
    ax.scatter([o.x], [o.y], s=70, color="#ffffff", zorder=5, edgecolors="#101418")
    ax.annotate("Barcelona", (o.x, o.y), xytext=(10, 8),
                textcoords="offset points", color="#ffffff", fontweight="bold")
    ax.set_title("Railway Time Accessibility from Barcelona  (within %dh)" % int(max_h),
                 color="#d7dde8", fontsize=14)
    ax.set_axis_off()
    out = resolve_path(cfg["outputs"]["preview_png"])
    ensure_dir(out.parent)
    fig.savefig(out, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    log.info("Wrote preview PNG -> %s", out.name)


def main(make_png=True):
    cfg = load_config()
    log = get_logger()
    t0 = time.time()
    log.info("########## RAILWAY ACCESSIBILITY PIPELINE ##########")

    preprocess(cfg, log)
    build_network(cfg, log)
    result = compute_accessibility(cfg, log)
    export_web_data(cfg, log, result=result)
    if make_png:
        make_preview_png(cfg, log, result)

    log.info("=" * 70)
    log.info("DONE in %.1f s. Web data is in docs/data/.", time.time() - t0)
    log.info("Run the dashboard:  cd docs  &&  python -m http.server 8000")
    log.info("=" * 70)


if __name__ == "__main__":
    main(make_png="--no-png" not in sys.argv)
