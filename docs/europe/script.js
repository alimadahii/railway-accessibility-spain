/* =========================================================================
   Madrid Sunrise Wave -- European Rail Reach -- dashboard logic
   Vanilla JS + Leaflet (+ chroma.js). All UI text is English.

   Unlike the sibling Barcelona dashboard (which draws real track geometry),
   this one draws stylised bulging curves between city-hub nodes, computed
   client-side with the same quadratic-bezier maths used to render the
   static PNG preview in europe_madrid/src/utils.py::bezier_arc_points.
   ========================================================================= */

(function () {
  "use strict";

  const SUNRISE_COLORS = ["#231651", "#4b2e83", "#9b3fae", "#e0527a", "#ff8a3d", "#ffd166"];
  const BULGE = 0.12;
  const RECENT_WINDOW_H = 1.5;   // "just lit" pulse window
  const PLAY_INTERVAL_MS = 550;

  const state = {
    tHours: 0,
    maxHours: 28,
    showLinks: true, showAura: true, showCities: true, showCtx: true,
    playing: false, timer: null,
  };

  let colorScale;
  let map, baseLayer;
  let edgeStats = [];    // {main, glow, arrival, weight, crossBorder, distKm, fromName, toName, hours, mode}
  let cityStats = [];    // {aura, core, arrival, tier, name, country}
  let origin = { lat: 40.4168, lon: -3.7038, name: "Madrid" };

  const $ = (id) => document.getElementById(id);

  // ---- helpers ------------------------------------------------------------
  function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371, toRad = Math.PI / 180;
    const dLat = (lat2 - lat1) * toRad, dLon = (lon2 - lon1) * toRad;
    const a = Math.sin(dLat / 2) ** 2 +
      Math.cos(lat1 * toRad) * Math.cos(lat2 * toRad) * Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  function bezierLatLngs(lon1, lat1, lon2, lat2, bulge, n) {
    n = n || 24;
    const dx = lon2 - lon1, dy = lat2 - lat1;
    const mx = (lon1 + lon2) / 2, my = (lat1 + lat2) / 2;
    const len = Math.sqrt(dx * dx + dy * dy) || 1e-9;
    const px = -dy / len, py = dx / len;
    const b = bulge * len;
    const cx = mx + px * b, cy = my + py * b;
    const pts = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const x = (1 - t) ** 2 * lon1 + 2 * (1 - t) * t * cx + t ** 2 * lon2;
      const y = (1 - t) ** 2 * lat1 + 2 * (1 - t) * t * cy + t ** 2 * lat2;
      pts.push([y, x]); // Leaflet wants [lat, lon]
    }
    return pts;
  }

  function togglePulse(layer, on) {
    const el = layer.getElement && layer.getElement();
    if (!el) return;
    el.classList.toggle("pulse-el", on);
  }

  // ---- styling --------------------------------------------------------- //
  function styleEdge(e) {
    const reachable = e.arrival <= state.tHours;
    const recent = reachable && (state.tHours - e.arrival) <= RECENT_WINDOW_H;

    if (reachable) {
      if (!state.showLinks) {
        e.main.setStyle({ opacity: 0, weight: 0 });
        e.glow.setStyle({ opacity: 0, weight: 0 });
        return;
      }
      const col = colorScale(e.arrival).hex();
      e.main.setStyle({
        color: col, weight: e.weight, opacity: 0.92,
        dashArray: e.crossBorder ? "7,6" : null, lineCap: "round",
      });
      e.glow.setStyle({ color: col, weight: e.weight + 4.5, opacity: 0.16, lineCap: "round" });
      togglePulse(e.main, recent);
      togglePulse(e.glow, recent);
    } else {
      togglePulse(e.main, false);
      togglePulse(e.glow, false);
      e.glow.setStyle({ opacity: 0, weight: 0 });
      if (!state.showCtx) {
        e.main.setStyle({ opacity: 0, weight: 0 });
      } else {
        e.main.setStyle({ color: "#423455", weight: 1, opacity: 0.4, dashArray: "1,5", lineCap: "round" });
      }
    }
  }

  function styleCity(c) {
    const reachable = c.arrival <= state.tHours;
    const recent = reachable && (state.tHours - c.arrival) <= RECENT_WINDOW_H;

    if (reachable && state.showCities) {
      const col = colorScale(c.arrival).hex();
      c.core.setStyle({
        radius: c.tier === "hub" ? 5.5 : 3.4,
        color: "#fff8ea", weight: 1, fillColor: col, fillOpacity: 0.98, opacity: 0.9,
      });
      togglePulse(c.core, recent);
    } else {
      c.core.setStyle({
        radius: c.tier === "hub" ? 3.5 : 2,
        color: "#3a2f4d", weight: 0.6, fillColor: "#1c1530", fillOpacity: 0.5, opacity: 0.4,
      });
      togglePulse(c.core, false);
    }

    if (reachable && state.showAura) {
      const col = colorScale(c.arrival).hex();
      c.aura.setStyle({ stroke: false, fillColor: col, fillOpacity: recent ? 0.16 : 0.08 });
      togglePulse(c.aura, recent);
    } else {
      c.aura.setStyle({ fillOpacity: 0 });
      togglePulse(c.aura, false);
    }
  }

  function restyle() {
    edgeStats.forEach(styleEdge);
    cityStats.forEach(styleCity);
    updateStats();
  }

  function updateStats() {
    const t = state.tHours;
    let cities = 0, edges = 0, distKm = 0, farName = "—", farTime = -1;
    const countries = new Set();

    cityStats.forEach((c) => {
      if (c.arrival <= t) {
        cities++; countries.add(c.country);
        if (c.arrival > farTime) { farTime = c.arrival; farName = c.name; }
      }
    });
    edgeStats.forEach((e) => { if (e.arrival <= t) { edges++; distKm += e.distKm; } });

    $("stat-time").textContent = `${Math.round(t)}h`;
    $("stat-cities").textContent = cities.toLocaleString();
    $("stat-countries").textContent = countries.size.toLocaleString();
    $("stat-edges").textContent = edges.toLocaleString();
    $("stat-dist").textContent = Math.round(distKm).toLocaleString() + " km";
    $("stat-farthest").textContent = farTime < 0 ? "—" : `${farName} (${Math.round(farTime * 10) / 10}h)`;
  }

  // ---- time control ------------------------------------------------------
  function setTime(h, fromSlider) {
    state.tHours = Math.max(0, Math.min(state.maxHours, Math.round(h)));
    $("tc-current-value").textContent = `${state.tHours} hour${state.tHours === 1 ? "" : "s"}`;
    if (!fromSlider) $("time-slider").value = state.tHours;
    restyle();
  }
  function stepTime(delta) { stopPlay(); setTime(state.tHours + delta); }
  function startPlay() {
    if (state.playing) return;
    if (state.tHours >= state.maxHours) setTime(0);
    state.playing = true;
    $("btn-play").classList.add("active");
    state.timer = setInterval(() => {
      if (state.tHours >= state.maxHours) { stopPlay(); return; }
      setTime(state.tHours + 1);
    }, PLAY_INTERVAL_MS);
  }
  function stopPlay() {
    state.playing = false;
    $("btn-play").classList.remove("active");
    if (state.timer) { clearInterval(state.timer); state.timer = null; }
  }

  // ---- wiring -------------------------------------------------------------
  function wireControls() {
    $("time-slider").addEventListener("input", (e) => { stopPlay(); setTime(+e.target.value, true); });
    $("btn-back").addEventListener("click", () => stepTime(-1));
    $("btn-fwd").addEventListener("click", () => stepTime(1));
    $("btn-play").addEventListener("click", startPlay);
    $("btn-pause").addEventListener("click", stopPlay);
    $("btn-reset").addEventListener("click", () => { stopPlay(); setTime(0); });

    const bind = (id, key) => $(id).addEventListener("change", (e) => {
      state[key] = e.target.checked; restyle();
    });
    bind("lyr-links", "showLinks");
    bind("lyr-aura", "showAura");
    bind("lyr-cities", "showCities");
    bind("lyr-ctx", "showCtx");
    $("lyr-base").addEventListener("change", (e) => {
      if (e.target.checked) baseLayer.addTo(map); else map.removeLayer(baseLayer);
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") stepTime(1);
      else if (e.key === "ArrowLeft") stepTime(-1);
      else if (e.key === " ") { e.preventDefault(); state.playing ? stopPlay() : startPlay(); }
    });

    $("btn-panels").addEventListener("click", () => {
      document.body.classList.toggle("panels-hidden");
      setTimeout(() => map.invalidateSize(), 260);
    });
  }

  // Small screens start with the info panels collapsed so the map is fully
  // visible; desktop starts expanded. The toggle button always works either way.
  function initPanelVisibility() {
    if (window.innerWidth <= 560) document.body.classList.add("panels-hidden");
  }

  // ---- bootstrap ----------------------------------------------------------
  function buildMap() {
    map = L.map("map", { zoomControl: true, minZoom: 3, maxZoom: 9 })
      .setView([46.5, 8.5], 4);
    baseLayer = L.tileLayer(
      "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
      { attribution: '&copy; OpenStreetMap &copy; CARTO', subdomains: "abcd", maxZoom: 20 }
    ).addTo(map);
  }

  function addEdges(fc) {
    fc.features.forEach((f) => {
      const p = f.properties;
      const [lon1, lat1] = f.geometry.coordinates[0];
      const [lon2, lat2] = f.geometry.coordinates[1];
      const latlngs = bezierLatLngs(lon1, lat1, lon2, lat2, BULGE, 26);
      const weight = (p.speed_tier === "conventional") ? 1.8 : 3.1;

      const glow = L.polyline(latlngs, { weight: weight + 4.5, opacity: 0 }).addTo(map);
      const main = L.polyline(latlngs, { weight: weight, opacity: 0 })
        .addTo(map)
        .bindTooltip(
          `<div class="popup"><div class="row"><span class="k">Route</span><span>${p.from_name} &#8594; ${p.to_name}</span></div>` +
          `<div class="row"><span class="k">Travel time</span><span>${p.hours.toFixed(1)}h</span></div>` +
          `<div class="row"><span class="k">Reached at</span><span>${p.arrival_time_h.toFixed(1)}h from Madrid</span></div></div>`,
          { sticky: true }
        );

      edgeStats.push({
        main, glow, arrival: p.arrival_time_h, weight,
        crossBorder: !!p.cross_border,
        distKm: haversineKm(lat1, lon1, lat2, lon2),
        fromName: p.from_name, toName: p.to_name, hours: p.hours, mode: p.mode,
      });
    });
  }

  function addCities(fc) {
    fc.features.forEach((f) => {
      const p = f.properties;
      const [lon, lat] = f.geometry.coordinates;
      const latlng = [lat, lon];

      const aura = L.circle(latlng, { radius: p.aura_radius_m, stroke: false, fillOpacity: 0 }).addTo(map);
      const core = L.circleMarker(latlng, { radius: 2, fillOpacity: 0 })
        .addTo(map)
        .bindPopup(() => `<div class="popup"><h3>${p.name}</h3>
          <div class="row"><span class="k">Country</span><span>${p.country}</span></div>
          <div class="row"><span class="k">Tier</span><span class="badge ${p.tier}">${p.tier === "hub" ? "European hub" : "Iberian city"}</span></div>
          <div class="row"><span class="k">Reachable from Madrid</span><span>${p.is_origin ? "Origin" : p.arrival_label}</span></div></div>`);

      cityStats.push({ aura, core, arrival: p.arrival_time_h, tier: p.tier, name: p.name, country: p.country });
    });
  }

  function addOrigin(fc) {
    const o = fc.features[0];
    origin = { lat: o.geometry.coordinates[1], lon: o.geometry.coordinates[0], name: o.properties.name };
    L.marker([origin.lat, origin.lon], {
      zIndexOffset: 1000,
      icon: L.divIcon({ className: "",
        html: `<div class="origin-marker">&#9733;<span class="origin-label">${origin.name}</span></div>`,
        iconSize: [20, 20], iconAnchor: [10, 10] }),
    }).addTo(map).bindPopup(`<div class="popup"><h3>${origin.name}</h3>
      <div class="row"><span class="k">Origin of the analysis</span></div></div>`);
  }

  async function loadJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return r.json();
  }

  async function init() {
    initPanelVisibility();
    buildMap();
    try {
      const [cities, edges, originFc, meta] = await Promise.all([
        loadJSON("data/cities.geojson"),
        loadJSON("data/edges.geojson"),
        loadJSON("data/origin.geojson"),
        loadJSON("data/metadata.json"),
      ]);

      state.maxHours = meta.max_time_hours || 28;
      const slider = $("time-slider");
      slider.max = state.maxHours;
      const ticks = $("time-control").querySelector(".tc-ticks");
      const step = state.maxHours / 4;
      ticks.innerHTML = [0, 1, 2, 3, 4].map((i) => `<span>${Math.round(i * step)}h</span>`).join("");

      colorScale = chroma.scale(SUNRISE_COLORS).domain([0, state.maxHours]);

      addEdges(edges);
      addCities(cities);
      addOrigin(originFc);
      wireControls();
      setTime(0);
      $("loading").classList.add("hidden");
    } catch (err) {
      console.error(err);
      $("loading").classList.add("hidden");
      $("error").classList.remove("hidden");
      $("error-text").textContent =
        "Could not load the dashboard data. Make sure you are serving the repo's docs/ folder " +
        "(cd docs && python -m http.server 8000) and open /europe/ from there, so docs/europe/data/ " +
        "resolves correctly. Details: " + err.message;
    }
  }

  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", init);
  else init();
})();
