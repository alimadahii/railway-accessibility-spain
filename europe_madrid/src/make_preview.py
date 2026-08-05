"""
make_preview.py -- optional static PNG preview ("hero image") for the
LinkedIn post, in the same dawn/sunrise palette as the live dashboard.

No basemap/coastlines are drawn (kept deliberately abstract, like a route
map) -- lon/lat is plotted directly as x/y, which is a fine approximation at
the zoom level of a single continent for an illustrative graphic.
"""
from __future__ import annotations

from utils import bezier_arc_points, ensure_dir, get_logger, load_config, resolve_path

log = get_logger()

SUNRISE_COLORS = ["#231651", "#4b2e83", "#9b3fae", "#e0527a", "#ff8a3d", "#ffd166"]


def make_preview(nodes, edges, arrival, cfg):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.collections import LineCollection

    max_h = cfg["model"]["max_time_hours"]
    bulge = cfg["model"]["arc_bulge_fraction"]
    cmap = LinearSegmentedColormap.from_list("sunrise", SUNRISE_COLORS)

    fig, ax = plt.subplots(figsize=(14, 11), dpi=150)
    fig.patch.set_facecolor("#070a12")
    ax.set_facecolor("#070a12")

    segments, colors = [], []
    for _, row in edges.iterrows():
        a_from, a_to = arrival.get(row["from"]), arrival.get(row["to"])
        if a_from is None or a_to is None:
            continue
        n1, n2 = nodes.loc[row["from"]], nodes.loc[row["to"]]
        pts = bezier_arc_points(n1["lon"], n1["lat"], n2["lon"], n2["lat"], bulge, n=24)
        segments.append(pts)
        colors.append(min(max(a_from, a_to), max_h) / max_h)

    lc = LineCollection(segments, colors=[cmap(c) for c in colors], linewidths=1.3, alpha=0.85, zorder=2)
    ax.add_collection(lc)
    # soft glow pass: wider, more transparent duplicate underneath
    lc_glow = LineCollection(segments, colors=[cmap(c) for c in colors], linewidths=4.5, alpha=0.18, zorder=1)
    ax.add_collection(lc_glow)

    reached = {k: v for k, v in arrival.items() if v is not None}
    lons = [nodes.loc[i, "lon"] for i in reached]
    lats = [nodes.loc[i, "lat"] for i in reached]
    vals = [min(v, max_h) / max_h for v in reached.values()]
    sizes = [46 if nodes.loc[i, "tier"] == "hub" else 22 for i in reached]
    ax.scatter(lons, lats, c=[cmap(v) for v in vals], s=sizes,
               edgecolors="#0b0e16", linewidths=0.6, zorder=3)

    origin_id = cfg["origin"]["id"]
    o = nodes.loc[origin_id]
    ax.scatter([o["lon"]], [o["lat"]], marker="*", s=650, c="#fffdf5",
               edgecolors="#ffd166", linewidths=1.4, zorder=4)
    ax.annotate(cfg["origin"]["name"], (o["lon"], o["lat"]), xytext=(10, 10),
                textcoords="offset points", color="#fffdf5", fontsize=13,
                fontweight="bold")

    ax.set_xlim(-11, 24)
    ax.set_ylim(35, 58)
    ax.set_aspect(1.35)
    ax.axis("off")

    fig.subplots_adjust(top=0.86, bottom=0.08)
    fig.suptitle(cfg["project"]["title"], color="#fffdf5", fontsize=20,
                 fontweight="bold", y=0.965)
    fig.text(0.5, 0.905, "How far can you get by train, hour by hour?",
             ha="center", color="#c9b8e8", fontsize=12.5)

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(0, max_h))
    cbar = fig.colorbar(sm, ax=ax, orientation="horizontal", fraction=0.035, pad=0.04, shrink=0.5)
    cbar.set_label("Hours of train travel from Madrid", color="#c9b8e8", fontsize=10.5)
    cbar.ax.xaxis.set_tick_params(color="#c9b8e8", labelcolor="#c9b8e8")
    cbar.outline.set_edgecolor("#33264f")

    out = resolve_path(cfg["outputs"]["preview_png"])
    ensure_dir(cfg["outputs"]["maps_dir"])
    fig.savefig(out, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    log.info("Wrote static preview: %s", out)
    return out


if __name__ == "__main__":
    from build_graph import run as run_graph
    cfg = load_config()
    G, nodes, edges, arrival = run_graph(cfg)
    make_preview(nodes, edges, arrival, cfg)
