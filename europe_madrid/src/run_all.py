"""
run_all.py -- run the full Madrid European rail-reach pipeline:
  1) build_graph   (Dijkstra from Madrid over the curated city-hub graph)
  2) export_web_data (writes docs/europe/data/*.geojson + metadata.json)
  3) make_preview  (optional static PNG for the LinkedIn post)

Usage:
    python run_all.py            # full run incl. PNG preview
    python run_all.py --no-png   # skip the static preview
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils import get_logger, load_config

log = get_logger()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-png", action="store_true", help="skip the static PNG preview")
    args = parser.parse_args()

    cfg = load_config()

    import export_web_data
    nodes, edges, arrival, meta = export_web_data.run()

    if not args.no_png:
        import make_preview
        make_preview.make_preview(nodes, edges, arrival, cfg)
    else:
        log.info("Skipping static PNG preview (--no-png)")

    log.info("Done. Dashboard data in docs/europe/data/, serve docs/ and open /europe/.")


if __name__ == "__main__":
    main()
