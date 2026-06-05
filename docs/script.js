/* =========================================================================
   Railway Time Accessibility from Barcelona -- dashboard logic
   Vanilla JS + Leaflet (+ chroma.js). All UI text is English.

   Data is loaded ONCE; the slider only re-styles existing layers, so moving
   through time stays smooth even with thousands of segments.
   ========================================================================= */

(function () {
  "use strict";

  const MAX_MIN = 720;          // 12h * 60
  const STEP_MIN = 15;
  const HIDDEN = { opacity: 0, weight: 0, fillOpacity: 0 };

  const state = {
    tMin: 0,
    get tHours() { return this.tMin / 60; },
    showConv: true, showHsr: true,
    showConvCtx: true, showHsrCtx: true,
    showConvSt: true, showHsrSt: true,
    playing: false, timer: null,
  };

  let convScale, hsrScale, maxArrival = 8;
  let edgeStats = [];           // {a, len, type} fast arrays for stats
  let stationStats = [];        // {a, type, name, lat, lon}
  let origin = { lat: 41.38, lon: 2.14, name: "Barcelona" };

  // ---- helpers ----------------------------------------------------------- //
  function fmt(min) {
    const m = Math.round(min);
    return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
  }
  function hoursLabel(h) {
    if (h == null || isNaN(h)) return "n/a";
    return fmt(h * 60);
  }
  function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371, toRad = Math.PI / 180;
    const dLat = (lat2 - lat1) * toRad, dLon = (lon2 - lon1) * toRad;
    const a = Math.sin(dLat / 2) ** 2 +
      Math.cos(lat1 * toRad) * Math.cos(lat2 * toRad) * Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }
  const $ = (id) => document.getElementById(id);

  // ---- map + layers (assigned in init) ----------------------------------- //
  let map, baseLayer;
  let convGlow, convMain, hsrGlow, hsrMain;
  let convStLayer, hsrStLayer;
  const hsrStMarkers = [];      // {marker, props}

  // ---- per-edge styling -------------------------------------------------- //
  function styleEdge(feature, role) {
    const p = feature.properties;
    const isHsr = role.charAt(0) === "h";
    const glow = role.indexOf("Glow") !== -1;
    const a = p.arrival_time_h;
    const reachable = a != null && a <= state.tHours;
    const activeOn = isHsr ? state.showHsr : state.showConv;
    const ctxOn = isHsr ? state.showHsrCtx : state.showConvCtx;

    if (reachable) {
      if (!activeOn) return HIDDEN;
      if (glow) {
        return { color: isHsr ? "#ff2d95" : "#2bc4e0",
                 weight: isHsr ? 11 : 6,
                 opacity: isHsr ? 0.16 : 0.09, lineCap: "round" };
      }
      const col = (isHsr ? hsrScale : convScale)(a).hex();
      return { color: col, weight: isHsr ? 4.5 : 2.5, opacity: 0.96, lineCap: "round" };
    }
    // unreachable / context
    if (glow) return HIDDEN;
    if (!ctxOn) return HIDDEN;
    return isHsr
      ? { color: "#6b561f", weight: 2, opacity: 0.55, lineCap: "round" }
      : { color: "#27384d", weight: 1, opacity: 0.5, dashArray: "1,3" };
  }

  // ---- stations ---------------------------------------------------------- //
  function styleConvStation(feature) {
    const a = feature.properties.arrival_time_h;
    const reached = a != null && a <= state.tHours;
    return {
      radius: reached ? 3.4 : 2.2,
      color: reached ? "#aef6ff" : "#2bc4e0",
      weight: reached ? 1 : 0.6,
      fillColor: reached ? "#2bc4e0" : "#143843",
      fillOpacity: state.showConvSt ? (reached ? 0.95 : 0.30) : 0,
      opacity: state.showConvSt ? (reached ? 1 : 0.35) : 0,
    };
  }

  function restyleHsrStations() {
    hsrStMarkers.forEach(({ marker, props }) => {
      const el = marker.getElement();
      if (!el) return;
      const a = props.arrival_time_h;
      const reached = a != null && a <= state.tHours;
      el.style.display = state.showHsrSt ? "block" : "none";
      const inner = el.querySelector(".hsr-marker");
      if (inner) inner.classList.toggle("dim", !reached);
    });
  }

  // ---- popups / tooltips ------------------------------------------------- //
  function stationPopup(p) {
    const a = p.arrival_time_h;
    const reached = a != null && a <= state.tHours;
    const type = p.rail_type === "hsr" ? "High-speed rail" : "Conventional rail";
    const badge = p.rail_type === "hsr" ? "hsr" : "conv";
    return `<div class="popup">
      <h3>${p.station_name || "Station"}</h3>
      <div class="row"><span class="k">Station</span><span>${p.station_name || "&mdash;"}</span></div>
      <div class="row"><span class="k">Rail type</span><span class="badge ${badge}">${type}</span></div>
      <div class="row"><span class="k">Arrival time from Barcelona</span><span>${a == null ? "Not reachable" : hoursLabel(a)}</span></div>
      <div class="row"><span class="k">Reachable at selected time</span><span class="${reached ? "yes" : "no"}">${reached ? "Yes" : "No"}</span></div>
      <div class="row"><span class="k">Snap distance</span><span>${p.snap_distance_m == null ? "&mdash;" : p.snap_distance_m + " m"}</span></div>
    </div>`;
  }
  function edgeTooltip(p) {
    const type = p.rail_type === "hsr" ? "High-speed rail" : "Conventional rail";
    return `<div class="popup"><div class="row"><span class="k">Rail type</span>
      <span class="badge ${p.rail_type === "hsr" ? "hsr" : "conv"}">${type}</span></div>
      <div class="row"><span class="k">Arrival time</span><span>${hoursLabel(p.arrival_time_h)}</span></div>
      <div class="row"><span class="k">Length</span><span>${(p.length_km || 0).toFixed(1)} km</span></div>
      <div class="row"><span class="k">Assumed speed</span><span>${p.speed_kmh} km/h</span></div></div>`;
  }

  // ---- main restyle + stats ---------------------------------------------- //
  function restyle() {
    convGlow.setStyle((f) => styleEdge(f, "convGlow"));
    convMain.setStyle((f) => styleEdge(f, "convMain"));
    hsrGlow.setStyle((f) => styleEdge(f, "hsrGlow"));
    hsrMain.setStyle((f) => styleEdge(f, "hsrMain"));
    convStLayer.setStyle(styleConvStation);
    restyleHsrStations();
    updateStats();
  }

  function updateStats() {
    const t = state.tHours;
    let convLen = 0, hsrLen = 0, convSt = 0, hsrSt = 0;
    let farName = "—", farTime = -1, maxDist = 0;

    for (const e of edgeStats) {
      if (e.a != null && e.a <= t) {
        if (e.type === "hsr") hsrLen += e.len; else convLen += e.len;
      }
    }
    for (const s of stationStats) {
      if (s.a != null && s.a <= t) {
        if (s.type === "hsr") hsrSt++; else convSt++;
        if (s.a > farTime) { farTime = s.a; farName = s.name; }
        const d = haversineKm(origin.lat, origin.lon, s.lat, s.lon);
        if (d > maxDist) maxDist = d;
      }
    }
    const totLen = convLen + hsrLen;
    $("stat-time").textContent = fmt(state.tMin);
    $("stat-length").textContent = Math.round(totLen).toLocaleString() + " km";
    $("stat-conv-len").textContent = Math.round(convLen).toLocaleString() + " km";
    $("stat-hsr-len").textContent = Math.round(hsrLen).toLocaleString() + " km";
    $("stat-stations").textContent = (convSt + hsrSt).toLocaleString();
    $("stat-conv-st").textContent = convSt.toLocaleString();
    $("stat-hsr-st").textContent = hsrSt.toLocaleString();
    $("stat-farthest").textContent = farTime < 0 ? "—" : `${farName} (${hoursLabel(farTime)})`;
    $("stat-maxdist").textContent = maxDist > 0 ? Math.round(maxDist).toLocaleString() + " km" : "—";
  }

  // ---- time control ------------------------------------------------------ //
  function setTime(min, fromSlider) {
    state.tMin = Math.max(0, Math.min(MAX_MIN, Math.round(min / STEP_MIN) * STEP_MIN));
    $("tc-current-value").textContent = fmt(state.tMin);
    if (!fromSlider) $("time-slider").value = state.tMin;
    restyle();
  }
  function stepTime(delta) { stopPlay(); setTime(state.tMin + delta); }
  function startPlay() {
    if (state.playing) return;
    if (state.tMin >= MAX_MIN) setTime(0);
    state.playing = true;
    $("btn-play").classList.add("active");
    state.timer = setInterval(() => {
      if (state.tMin >= MAX_MIN) { stopPlay(); return; }
      setTime(state.tMin + STEP_MIN);
    }, 650);
  }
  function stopPlay() {
    state.playing = false;
    $("btn-play").classList.remove("active");
    if (state.timer) { clearInterval(state.timer); state.timer = null; }
  }

  // ---- wiring ------------------------------------------------------------ //
  function wireControls() {
    $("time-slider").addEventListener("input", (e) => { stopPlay(); setTime(+e.target.value, true); });
    $("btn-back").addEventListener("click", () => stepTime(-STEP_MIN));
    $("btn-fwd").addEventListener("click", () => stepTime(STEP_MIN));
    $("btn-play").addEventListener("click", startPlay);
    $("btn-pause").addEventListener("click", stopPlay);
    $("btn-reset").addEventListener("click", () => { stopPlay(); setTime(0); });

    const bind = (id, key, after) => $(id).addEventListener("change", (e) => {
      state[key] = e.target.checked; if (after) after(); restyle();
    });
    bind("lyr-conv", "showConv");
    bind("lyr-hsr", "showHsr");
    bind("lyr-conv-ctx", "showConvCtx");
    bind("lyr-hsr-ctx", "showHsrCtx");
    bind("lyr-conv-st", "showConvSt");
    bind("lyr-hsr-st", "showHsrSt");
    $("lyr-base").addEventListener("change", (e) => {
      if (e.target.checked) baseLayer.addTo(map); else map.removeLayer(baseLayer);
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") stepTime(STEP_MIN);
      else if (e.key === "ArrowLeft") stepTime(-STEP_MIN);
      else if (e.key === " ") { e.preventDefault(); state.playing ? stopPlay() : startPlay(); }
    });
  }

  // ---- bootstrap --------------------------------------------------------- //
  function buildMap() {
    map = L.map("map", { preferCanvas: true, zoomControl: true, minZoom: 5, maxZoom: 12 })
      .setView([40.0, -3.7], 6);
    baseLayer = L.tileLayer(
      "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
      { attribution: '&copy; OpenStreetMap &copy; CARTO', subdomains: "abcd", maxZoom: 20 }
    ).addTo(map);
  }

  function addLayers(edges, stations, originFc) {
    const canvas = L.canvas({ padding: 0.5 });

    // line layers (order: glow under main; conventional under HSR)
    convGlow = L.geoJSON(edges, { renderer: canvas, style: (f) => styleEdge(f, "convGlow"),
      filter: (f) => f.properties.rail_type === "conventional" }).addTo(map);
    convMain = L.geoJSON(edges, { renderer: canvas, style: (f) => styleEdge(f, "convMain"),
      filter: (f) => f.properties.rail_type === "conventional",
      onEachFeature: (f, l) => l.bindTooltip(edgeTooltip(f.properties), { sticky: true }) }).addTo(map);
    hsrGlow = L.geoJSON(edges, { renderer: canvas, style: (f) => styleEdge(f, "hsrGlow"),
      filter: (f) => f.properties.rail_type === "hsr" }).addTo(map);
    hsrMain = L.geoJSON(edges, { renderer: canvas, style: (f) => styleEdge(f, "hsrMain"),
      filter: (f) => f.properties.rail_type === "hsr",
      onEachFeature: (f, l) => l.bindTooltip(edgeTooltip(f.properties), { sticky: true }) }).addTo(map);

    // conventional stations -> canvas circle markers
    convStLayer = L.geoJSON(stations, {
      renderer: canvas,
      filter: (f) => f.properties.rail_type === "conventional",
      pointToLayer: (f, latlng) => L.circleMarker(latlng, styleConvStation(f)),
      onEachFeature: (f, l) => l.bindPopup(() => stationPopup(f.properties)),
    }).addTo(map);

    // HSR stations -> diamond divIcons (only 38, cheap)
    hsrStLayer = L.geoJSON(stations, {
      filter: (f) => f.properties.rail_type === "hsr",
      pointToLayer: (f, latlng) => {
        const m = L.marker(latlng, {
          icon: L.divIcon({ className: "", html: '<div class="hsr-marker"></div>',
                            iconSize: [12, 12], iconAnchor: [6, 6] }),
        });
        hsrStMarkers.push({ marker: m, props: f.properties });
        return m;
      },
      onEachFeature: (f, l) => l.bindPopup(() => stationPopup(f.properties)),
    }).addTo(map);

    // origin star
    const o = originFc.features[0];
    origin = { lat: o.properties.latitude, lon: o.properties.longitude,
               name: o.properties.origin_name };
    L.marker([origin.lat, origin.lon], {
      zIndexOffset: 1000,
      icon: L.divIcon({ className: "",
        html: '<div class="origin-marker">&#9733;<span class="origin-label">Barcelona</span></div>',
        iconSize: [20, 20], iconAnchor: [10, 10] }),
    }).addTo(map).bindPopup(
      `<div class="popup"><h3>${origin.name}</h3>
       <div class="row"><span class="k">Origin of the analysis</span></div></div>`);

    // fit to the network
    try { map.fitBounds(convMain.getBounds().extend(hsrMain.getBounds()), { padding: [30, 30] }); }
    catch (e) { /* keep default view */ }
  }

  function prepareStats(edges, stations) {
    edgeStats = edges.features.map((f) => ({
      a: f.properties.arrival_time_h, len: f.properties.length_km || 0,
      type: f.properties.rail_type }));
    stationStats = stations.features.map((f) => ({
      a: f.properties.arrival_time_h, type: f.properties.rail_type,
      name: f.properties.station_name,
      lat: f.geometry.coordinates[1], lon: f.geometry.coordinates[0] }));
    maxArrival = Math.max(8, ...edgeStats.map((e) => e.a || 0));
    convScale = chroma.scale(["#a8f0ff", "#2bc4e0", "#0e7fa0", "#0a4f6b"]).domain([0, maxArrival]);
    hsrScale = chroma.scale(["#fff2c2", "#ffd24c", "#ff8c1a", "#ff2d95"]).domain([0, maxArrival]);
  }

  async function loadJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return r.json();
  }

  async function init() {
    buildMap();
    try {
      const [edges, stations, originFc] = await Promise.all([
        loadJSON("data/rail_edges.geojson"),
        loadJSON("data/stations.geojson"),
        loadJSON("data/origin.geojson"),
      ]);
      prepareStats(edges, stations);
      addLayers(edges, stations, originFc);
      wireControls();
      setTime(0);
      $("loading").classList.add("hidden");
    } catch (err) {
      console.error(err);
      $("loading").classList.add("hidden");
      $("error").classList.remove("hidden");
      $("error-text").textContent =
        "Could not load the dashboard data. Make sure you are serving the folder " +
        "(cd docs && python -m http.server 8000) and that docs/data/ contains the GeoJSON files. " +
        "Details: " + err.message;
    }
  }

  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", init);
  else init();
})();
