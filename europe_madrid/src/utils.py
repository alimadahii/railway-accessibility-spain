"""
utils.py -- shared helpers for the Madrid "Sunrise Wave" European rail-reach
pipeline. Trimmed sibling of the top-level src/utils.py, rooted one level up
(europe_madrid/config.yaml instead of the repo's top-level config.yaml).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Dict, Optional


def project_root() -> Path:
    """Repo root (the folder that contains europe_madrid/ and docs/)."""
    return Path(__file__).resolve().parents[2]


def resolve_path(path_like: str | Path) -> Path:
    """Relative config paths are resolved against the repo root."""
    p = Path(path_like)
    return p if p.is_absolute() else (project_root() / p).resolve()


def load_config(config_path: Optional[str | Path] = None) -> Dict[str, Any]:
    import yaml

    cfg_path = Path(config_path) if config_path else (
        Path(__file__).resolve().parents[1] / "config.yaml"
    )
    if not cfg_path.exists():
        raise FileNotFoundError(f"config.yaml not found at: {cfg_path}")
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    return cfg


def ensure_dir(path_like: str | Path) -> Path:
    p = resolve_path(path_like)
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_logger(name: str = "europe_madrid") -> logging.Logger:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(stream=sys.stdout)
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s",
                              datefmt="%H:%M:%S")
        )
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def hours_to_label(hours: float) -> str:
    """Format hours as 'Xh YYm' (e.g. 2.5 -> '2h 30m'). None -> 'n/a'."""
    if hours is None:
        return "n/a"
    total_min = int(round(hours * 60))
    return f"{total_min // 60}h {total_min % 60:02d}m"


def bezier_arc_points(lon1: float, lat1: float, lon2: float, lat2: float,
                       bulge_fraction: float, n: int = 30):
    """Sample a quadratic-bezier curve between two lon/lat points.

    The control point is offset perpendicular to the straight chord by
    ``bulge_fraction`` of the chord length -- a stylised "great-circle-ish"
    arc, not a geodesically-precise one. Used only by the static PNG preview;
    the live dashboard computes the same curve client-side in script.js.
    """
    dx, dy = (lon2 - lon1), (lat2 - lat1)
    mx, my = (lon1 + lon2) / 2.0, (lat1 + lat2) / 2.0
    # perpendicular unit vector
    length = (dx ** 2 + dy ** 2) ** 0.5 or 1e-9
    px, py = -dy / length, dx / length
    bulge = bulge_fraction * length
    cx, cy = mx + px * bulge, my + py * bulge

    pts = []
    for i in range(n + 1):
        t = i / n
        x = (1 - t) ** 2 * lon1 + 2 * (1 - t) * t * cx + t ** 2 * lon2
        y = (1 - t) ** 2 * lat1 + 2 * (1 - t) * t * cy + t ** 2 * lat2
        pts.append((x, y))
    return pts
