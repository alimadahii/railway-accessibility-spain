"""
utils.py -- shared helpers for the Railway Time-Accessibility dashboard.

Contains robust, dependency-light helpers used by every pipeline stage:
  * project_root() / resolve_path()  -- pathlib-based path handling
  * load_config()                    -- read config.yaml once
  * get_logger()                     -- consistent, UTF-8-safe console logging
  * require_file()                   -- friendly error if an input is missing
  * read_vector()                    -- read a shapefile (encoding-robust) + report
  * clean_lines() / clean_points()   -- fix / clean / explode geometries
  * time formatting helpers          -- "1h 15m" style labels

Heavy GIS libraries are imported inside the functions that need them so that
trivial helpers (paths, config, logging) work even in a minimal environment.
"""
from __future__ import annotations

import logging
import math
import sys
from pathlib import Path
from typing import Any, Dict, Optional


# --------------------------------------------------------------------------- #
# Paths & configuration
# --------------------------------------------------------------------------- #
def project_root() -> Path:
    """Return the project root = the folder that contains config.yaml.

    utils.py lives in <root>/src/, so the root is one level up.
    """
    return Path(__file__).resolve().parents[1]


def resolve_path(path_like: str | Path) -> Path:
    """Resolve a config path.

    Absolute paths (e.g. an external 'E:/...' drive) are returned untouched.
    Relative paths are resolved against the project root, so the project works
    regardless of the current working directory.
    """
    p = Path(path_like)
    return p if p.is_absolute() else (project_root() / p).resolve()


def load_config(config_path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Load config.yaml into a plain dict (and stash the resolved root)."""
    import yaml

    cfg_path = Path(config_path) if config_path else (project_root() / "config.yaml")
    if not cfg_path.exists():
        raise FileNotFoundError(f"config.yaml not found at: {cfg_path}")
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    cfg["_root"] = str(project_root())
    return cfg


def ensure_dir(path_like: str | Path) -> Path:
    """Create a directory (and parents) if needed; return it as a Path."""
    p = resolve_path(path_like)
    p.mkdir(parents=True, exist_ok=True)
    return p


def require_file(path_like: str | Path, what: str = "input file") -> Path:
    """Return the path if it exists, else raise a clear, actionable error."""
    p = resolve_path(path_like)
    if not p.exists():
        raise FileNotFoundError(
            f"Missing {what}: {p}\n"
            f"  -> Check the path in config.yaml (paths: section)."
        )
    return p


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
def get_logger(name: str = "railway") -> logging.Logger:
    """Return a console logger with a consistent format (idempotent).

    On Windows the default console codepage (cp1252) cannot encode some
    characters; we switch stdout to UTF-8 with 'replace' so log lines never
    raise UnicodeEncodeError.
    """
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


# --------------------------------------------------------------------------- #
# Vector IO & geometry cleaning
# --------------------------------------------------------------------------- #
def read_vector(path_like: str | Path, encoding: str = "utf-8",
                log: Optional[logging.Logger] = None):
    """Read a vector file with GeoPandas, robust to encoding problems.

    Tries the requested encoding first, then falls back to latin-1 so a bad
    .dbf encoding never crashes the pipeline. Also prints a short report
    (feature count, geometry types, CRS) so the data can be inspected.
    """
    import geopandas as gpd

    path = require_file(path_like, "shapefile")
    last_err: Optional[Exception] = None
    for enc in [encoding, "latin-1", None]:
        try:
            gdf = gpd.read_file(path, encoding=enc) if enc else gpd.read_file(path)
            break
        except Exception as e:  # pragma: no cover - defensive
            last_err = e
    else:  # no break
        raise RuntimeError(f"Could not read {path}: {last_err}")

    if log:
        log.info(
            "Read %-28s | %5d features | geom=%-22s | CRS=%s | cols=%s",
            path.name, len(gdf),
            ",".join(sorted(gdf.geom_type.dropna().unique().tolist())),
            gdf.crs.to_string() if gdf.crs else "UNKNOWN",
            list(gdf.columns),
        )
    return gdf


def _make_valid(geom):
    from shapely import make_valid
    try:
        return make_valid(geom)
    except Exception:
        try:
            return geom.buffer(0)
        except Exception:
            return geom


def clean_lines(gdf, log: Optional[logging.Logger] = None):
    """Clean line geometries: drop empty, fix invalid, explode to LineStrings."""
    n0 = len(gdf)
    g = gdf.copy()
    g = g[~g.geometry.isna() & ~g.geometry.is_empty]

    invalid = ~g.geometry.is_valid
    if invalid.any():
        if log:
            log.info("  fixing %d invalid line geometries", int(invalid.sum()))
        g.loc[invalid, g.geometry.name] = g.loc[invalid, g.geometry.name].apply(_make_valid)

    g = g.explode(index_parts=False, ignore_index=True)
    g = g[g.geom_type.isin(["LineString", "MultiLineString"])]
    g = g.explode(index_parts=False, ignore_index=True)
    g = g[g.geom_type == "LineString"].reset_index(drop=True)
    if log:
        log.info("  cleaned lines: %d -> %d single LineStrings", n0, len(g))
    return g


def clean_points(gdf, log: Optional[logging.Logger] = None):
    """Clean point geometries: drop empty, fix invalid, explode to Points."""
    n0 = len(gdf)
    g = gdf.copy()
    g = g[~g.geometry.isna() & ~g.geometry.is_empty]
    g = g.explode(index_parts=False, ignore_index=True)
    g = g[g.geom_type.isin(["Point", "MultiPoint"])]
    g = g.explode(index_parts=False, ignore_index=True)
    g = g[g.geom_type == "Point"].reset_index(drop=True)
    if log:
        log.info("  cleaned points: %d -> %d single Points", n0, len(g))
    return g


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #
def hours_to_label(hours: float) -> str:
    """Format hours as 'Xh YYm' (e.g. 1.25 -> '1h 15m'). NaN -> 'n/a'."""
    if hours is None or (isinstance(hours, float) and math.isnan(hours)):
        return "n/a"
    total_min = int(round(hours * 60))
    return f"{total_min // 60}h {total_min % 60:02d}m"


def time_bin_minutes(hours: float, step_min: int) -> Optional[int]:
    """floor(hours*60 / step) * step  -> the lower edge of the time bin."""
    if hours is None or (isinstance(hours, float) and math.isnan(hours)):
        return None
    return int(math.floor((hours * 60.0) / step_min) * step_min)
