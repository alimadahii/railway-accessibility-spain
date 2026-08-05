# Railway Time Accessibility from Barcelona

An interactive web dashboard that shows **how far you could travel across the
Spanish railway network from Barcelona** as time advances from `0:00` to
`12:00` in **15-minute steps**, separating **conventional (Iberian-gauge) rail**
from **high-speed rail (HSR)**.

The map is driven by a **simplified, speed-based travel-time model** — it is a
*potential reachability* visualization, **not** a timetable-based journey
planner.

![Dashboard preview](outputs/maps_optional/barcelona_accessibility_preview.png)

> _Screenshot placeholder — replace with a screenshot of the live dashboard
> (`docs/index.html`) for your portfolio._

> **Also in this repo:** [Madrid Sunrise Wave — European Rail Reach](europe_madrid/README.md),
> a sibling dashboard answering "how far by train, hour by hour, from Madrid
> across Iberia and Europe?" — served at [`docs/europe/`](docs/europe/index.html).

---

## What the dashboard does

- Full-screen dark map (CARTO Dark Matter) centred on the Iberian Peninsula.
- A **time-control widget** (bottom-left) with a slider, `−15 min` / `+15 min`
  buttons, and **Play / Pause / Reset** controls.
- As time increases, railway segments reachable from Barcelona **light up**;
  conventional and high-speed lines expand at different rates because they use
  different assumed speeds.
- A live **statistics panel**, **layer toggles**, a **legend**, and clickable
  **station popups**.

### High-speed rail vs conventional rail

The two networks are modelled **and** drawn differently:

| | Conventional rail | High-speed rail (HSR) |
|---|---|---|
| Assumed speed | **80 km/h** | **220 km/h** |
| Colour family | Cyan / blue / teal | Warm gold / orange / magenta |
| Active line width | ~2.5 px | ~4.5 px (plus a stronger glow) |
| Station marker | Small cyan circle | Larger gold **diamond** |
| Legend symbol | Separate | Separate |
| Layer toggle | Separate | Separate |
| Popup label | `Rail type: Conventional rail` | `Rail type: High-speed rail` |

Because HSR is ~2.75× faster, its reachable extent grows much faster than the
conventional network — at the same selected time HSR lines reach far deeper into
Spain. The warm, thick, glowing HSR styling makes this immediately obvious on
the map.

---

## Data inputs

Four shapefiles of the Spanish railway network (set the paths in
[`config.yaml`](config.yaml)):

| Layer | File |
|---|---|
| Conventional lines | `IberianGauge/IberianGauge_Lines/IberianGauge/IberianGauge_Lines.shp` |
| High-speed lines | `HSR/HighSpeed_lines/HSR/HighSpeed_lines.shp` |
| Conventional stations | `IberianGauge/IberianGauge_Stations/IberianGauge/IberianGauge_Stations.shp` |
| High-speed stations | `HSR/HighSpeed_Stations/HSR/HighSpeed_Stations.shp` |

The source data is in **EPSG:3034**; the pipeline reprojects to **EPSG:3035**
(metric, equal-area) for computation and exports web data in **EPSG:4326**.
The original shapefiles are **never modified**.

---

## The simplified travel-time model

For every railway segment:

```
travel_time_hours = segment_length_km / speed_kmh
```

- Conventional segments use `conventional_speed_kmh` (default **80**).
- High-speed segments use `hsr_speed_kmh` (default **220**).

A routable graph is built from the line vertices (consecutive vertices become
weighted edges). Coincident vertices are merged, and small gaps between line
endpoints are bridged with a configurable `snap_tolerance_m`. The Barcelona
origin (preferring the **Barcelona Sants** station, otherwise the configured
fallback coordinates) is snapped to the nearest graph node, and a **Dijkstra
shortest-path** search using `travel_time_h` as the edge weight assigns an
arrival time to every node, segment and station. Results are pre-binned into
15-minute bins for fast client-side filtering.

### Speed assumptions

| Parameter | Default | Meaning |
|---|---|---|
| `conventional_speed_kmh` | 80 | Average conventional-rail speed |
| `hsr_speed_kmh` | 220 | Average high-speed-rail speed |
| `max_time_hours` | 12 | Time horizon of the slider |
| `time_step_minutes` | 15 | Slider / animation step |
| `snap_tolerance_m` | 100 | Endpoint gap-bridging tolerance |
| `web_simplification_tolerance_m` | 50 | Geometry simplification for the web only |

### 15-minute time-control logic

The slider runs from `0` to `720` minutes with `step = 15`. The current value is
shown as **"Reachable within Xh YYm"**. A segment is *reachable* when its
arrival time `≤` the selected time. **Play** advances from the current time to
`12:00` in 15-minute steps; **Pause** stops it; **Reset** returns to `0:00`.
Arrow keys (`←` / `→`) also step time, and `Space` toggles play/pause.

---

## Folder structure

```
railway-accessibility-spain/
├── config.yaml            # all paths + model parameters
├── requirements.txt
├── README.md
├── .gitignore
├── src/
│   ├── utils.py               # shared helpers (paths, logging, IO, cleaning)
│   ├── preprocess.py          # Stage 1: read + clean + reproject the 4 shapefiles
│   ├── build_network.py       # Stage 2: graph + node/station snapping
│   ├── compute_accessibility.py # Stage 3: origin + Dijkstra + time bins
│   ├── export_web_data.py     # Stage 4: web GeoJSON + metadata.json
│   └── run_all.py             # run the whole pipeline (+ optional PNG)
├── docs/                  # the dashboard (also the GitHub Pages root)
│   ├── index.html
│   ├── style.css
│   ├── script.js
│   └── data/
│       ├── rail_edges.geojson
│       ├── stations.geojson
│       ├── origin.geojson
│       └── metadata.json
├── outputs/
│   ├── processed/         # full-resolution GeoPackage + CSV
│   └── maps_optional/     # optional static PNG preview
└── data/
    └── processed/         # intermediate graph + merged layers
```

---

## Installation (Windows)

```bat
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

> Already using **conda/miniforge**? Any environment with `geopandas`,
> `networkx`, `scipy`, `shapely`, `pyproj`, `pyogrio` and `pyyaml` works.

## Run the preprocessing pipeline

```bat
python src\run_all.py
```

This runs all four stages and regenerates everything in `docs/data/`. Use
`python src\run_all.py --no-png` to skip the optional static preview. Each stage
is also runnable on its own (e.g. `python src\compute_accessibility.py`).

## Run the local dashboard

```bat
cd docs
python -m http.server 8000
```

Then open **http://localhost:8000**.

The dashboard loads the GeoJSON **once** and only re-styles existing layers when
the slider moves, so stepping through time stays smooth.

---

## GitHub Pages deployment

The dashboard is fully static and served from the `docs/` folder:

1. Push the project to GitHub.
2. Go to **Settings → Pages**.
3. Under **Source**, choose **Deploy from a branch**.
4. Select branch **main**.
5. Select folder **/docs**.
6. Click **Save**.
7. Open the generated GitHub Pages URL.

`docs/data/*.geojson` and `docs/data/metadata.json` are committed so Pages can
serve the dashboard without running any Python.

---

## Methodology summary

1. Read and inspect the four shapefiles (CRS, geometry type, feature count,
   columns, station-name field).
2. Clean geometries (drop empty, fix invalid, explode multipart, keep
   lines/points), tag each feature with `rail_type`, reproject to EPSG:3035.
3. Build a NetworkX graph from line vertices; merge coincident vertices and
   bridge endpoint gaps with a cKDTree snap.
4. Snap stations to the nearest graph node (recording the snap distance).
5. Resolve the Barcelona origin and run Dijkstra on `travel_time_h`.
6. Assign arrival times + 15-minute bins to nodes, segments and stations.
7. Export full-resolution data (GeoPackage + CSV) and lightweight web GeoJSON
   plus `metadata.json`.

---

## Limitations & caveats

This is a **simplified potential-reachability model**. It is **not** a journey
planner. Specifically:

- **Not based on real timetables.**
- **Does not include waiting time** at stations.
- **Does not include service frequency** or whether a train actually runs.
- **Assumes constant average speeds** across the whole network of each type.
- **Transfers are simplified** — where conventional and high-speed lines fall
  within the snap tolerance they share a graph node, so changing between
  networks costs no extra modelled time.
- **Historical / closed lines** present in the source data may be included
  (set `model.exclude_closed_lines: true` in `config.yaml` to drop them).
- Outputs represent **potential railway reachability**, not real scheduled
  travel time.

---

## License

Suggested: **MIT License** for the code. The railway shapefiles are subject to
their original data provider's license — check and attribute the source dataset
before redistributing the data.
