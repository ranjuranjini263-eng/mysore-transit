/* ============================================================================
   MYSURU TRANSIT — Passenger Frontend
   Vanilla JS + Fetch API + Leaflet.js (OpenStreetMap) + Browser Geolocation
   ============================================================================ */

const MYSURU_CENTER = [12.318, 76.635];

const appState = {
  stops: [],
  routes: [],
  maps: {
    assistant: null,
    tracking: null,
    route: null,
    suggest: null,
    nearby: null,
    adminPreview: null,
    adminPlayback: null,
  },
  routeMarkers: {},
  activeRouteId: null,
  activeRouteNumber: null,
  pendingSelectStopId: null,
  selectedStopId: null,
  trackingMode: "real", // 'real' | 'simulated'
  trackingTimer: null,
  liveBusMarkers: {},
  liveRouteOverlay: null,
  passengerMarker: null,
  selectedLiveBusId: null,
  liveHasCentered: false,
  phoneDemoTimer: null,
  phoneDemoMarkers: {},
  phoneDemoHasCentered: false,
  phoneDemoFeeds: [],
  liveBuses: [],
  simSampleTime: null,
  userLat: null,
  userLon: null,
};

function escapeHtml(text) {
  if (text === null || text === undefined) return "";
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function verificationBadge(status) {
  const map = {
    verified: ["badge-verified", "Verified"],
    partially_verified: ["badge-partially_verified", "Partially Verified"],
    needs_verification: ["badge-needs_verification", "Needs Verification"],
    unverified: ["badge-unverified", "Data not yet verified"],
  };
  const [cls, label] = map[status] || map.needs_verification;
  return `<span class="badge ${cls}">${label}</span>`;
}

function showBanner(message, type = "info") {
  const el = document.getElementById("global-banner");
  if (!el) return;
  el.textContent = message;
  el.className = `banner ${type}`;
}

function hideBanner() {
  const el = document.getElementById("global-banner");
  if (el) el.className = "banner hidden";
}

function setStatusBox(id, message, type = "info", allowHtml = false) {
  const el = document.getElementById(id);
  if (!el) return;
  if (!message) {
    el.className = "status-box hidden";
    el.innerHTML = "";
    return;
  }
  el.className = `status-box ${type}`;
  if (allowHtml) {
    el.innerHTML = message;
  } else {
    el.textContent = message;
  }
}

async function apiRequest(url, options = {}) {
  try {
    const response = await fetch(url, {
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.error || `Request failed (${response.status})`);
    }
    return payload;
  } catch (err) {
    if (err instanceof TypeError) {
      throw new Error("Network error: Unable to reach the Flask server.");
    }
    throw err;
  }
}

function ensureMap(key, elementId) {
  const el = document.getElementById(elementId);
  if (!el) return null;
  if (!appState.maps[key]) {
    const map = L.map(elementId).setView(MYSURU_CENTER, 12.5);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);
    const layerGroup = L.layerGroup().addTo(map);
    appState.maps[key] = { map, layerGroup };
  } else {
    appState.maps[key].layerGroup.clearLayers();
  }
  setTimeout(() => appState.maps[key].map.invalidateSize(), 80);
  return appState.maps[key];
}

function createNumberedStopIcon(num, role = "mid") {
  const extra = role === "start" ? " stop-pin-start" : role === "end" ? " stop-pin-end" : "";
  const size = role === "mid" ? 26 : 30;
  return L.divIcon({
    className: "stop-pin-wrap",
    html: `<div class="stop-pin-num${extra}">${escapeHtml(num)}</div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    popupAnchor: [0, -size / 2],
  });
}

async function drawRoadPolyline(mapObj, routeId, fallbackPts, color = "#0b2545") {
  let coords = fallbackPts;
  if (routeId) {
    try {
      const geo = await apiRequest(`/api/routes/${routeId}/geometry`);
      if (geo && Array.isArray(geo.coordinates) && geo.coordinates.length >= 2) {
        coords = geo.coordinates;
      }
    } catch (_err) {
      // Fallback to stop points gracefully
    }
  }
  if (coords && coords.length >= 2) {
    const poly = L.polyline(coords, { color, weight: 5, opacity: 0.9 }).addTo(mapObj.layerGroup);
    mapObj.map.fitBounds(poly.getBounds(), { padding: [30, 30] });
    return poly;
  }
  return null;
}

function toggleMobileNav() {
  const nav = document.getElementById("main-nav");
  if (nav) nav.classList.toggle("open");
}

function navigateTo(viewName) {
  document.querySelectorAll(".view").forEach((sec) => sec.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  const nav = document.getElementById("main-nav");
  if (nav) nav.classList.remove("open");

  const target = document.getElementById(`view-${viewName}`);
  if (target) target.classList.add("active");
  hideBanner();

  if (viewName !== "tracking") {
    stopTrackingPolling();
  }

  if (viewName === "home") {
    loadHomeSummary();
  } else if (viewName === "assistant") {
    ensureMap("assistant", "assistant-map");
  } else if (viewName === "tracking") {
    initTrackingPage();
  } else if (viewName === "routes") {
    initRouteDetailsPage();
  } else if (viewName === "suggest") {
    initSuggestPage();
  } else if (viewName === "nearby") {
    loadNearbyStops();
  } else if (viewName === "login") {
    initUserAuthView();
  } else if (viewName === "admin" && typeof initAdminView === "function") {
    initAdminView();
  }
}

async function refreshAllStops() {
  const data = await apiRequest("/api/stops");
  appState.stops = data.stops || [];
  return appState.stops;
}

async function refreshAllRoutes() {
  const data = await apiRequest("/api/routes");
  appState.routes = data.routes || [];
  const datalist = document.getElementById("route-number-suggestions");
  if (datalist) {
    const uniqueNums = [...new Set(appState.routes.map((r) => r.route_number))];
    datalist.innerHTML = uniqueNums
      .map((num) => `<option value="${escapeHtml(num)}"></option>`)
      .join("");
  }
  return appState.routes;
}

// ---------------------------------------------------------------------------
// View 1: Home
// ---------------------------------------------------------------------------

async function loadHomeSummary() {
  try {
    const [info, routes] = await Promise.all([
      apiRequest("/api/system/info"),
      refreshAllRoutes(),
    ]);

    document.getElementById("stat-route-count").textContent = info.counts.route_numbers;
    document.getElementById("stat-stop-count").textContent = info.counts.stops;
    const gpsEl = document.getElementById("stat-gps-status");
    const gpsText = document.getElementById("home-gps-text");
    const overall = info.gps.overall_status || (info.gps.live_gps_available ? "LIVE" : "UNCONFIGURED");
    gpsEl.textContent = overall;
    if (overall === "LIVE") {
      gpsEl.className = "status-text-ok";
      gpsText.textContent = `Receiving live authenticated GPS signals (${info.gps.active_buses} active, ${info.gps.stale_buses} stale).`;
    } else if (overall === "STALE") {
      gpsEl.className = "status-text-warn";
      gpsText.textContent = `${info.gps.stale_buses} bus(es) have stale GPS signals (no recent updates within freshness threshold).`;
    } else if (overall === "OFFLINE") {
      gpsEl.className = "status-text-warn";
      gpsText.textContent = "GPS devices/API configured, but no bus is currently transmitting live coordinates.";
    } else {
      gpsEl.className = "status-text-warn";
      const reason = (info.gps.missing_config || [])[0] || "No real GPS provider or device token configured.";
      gpsText.textContent = `Unconfigured — ${reason}. Configure in environment / Admin -> Fleet & Buses.`;
    }

    // Group outbound routes for clean home overview (5 supported routes)
    const grid = document.getElementById("home-routes-grid");
    const seen = new Set();
    const cards = [];
    routes.forEach((r) => {
      if (seen.has(r.route_number)) return;
      seen.add(r.route_number);
      cards.push(r);
    });
    grid.innerHTML = cards
      .map(
        (r) => `
        <button type="button" class="route-mini-card" onclick="openRouteById(${r.id})">
          <span class="route-num-badge">Route ${escapeHtml(r.route_number)}</span>
          <strong>${r.route_number === "201" ? "Chamundi Betta / Chamundi Hill" : `${escapeHtml(r.start_point)} &harr; ${escapeHtml(r.destination)}`}</strong>
          <div class="muted" style="font-size:0.78rem;margin-bottom:5px;">${r.route_number === "201" ? `${escapeHtml(r.start_point)} &harr; ${escapeHtml(r.destination)}` : "Mysuru City"}</div>
          <div>${verificationBadge(r.verification_status)}</div>
        </button>`
      )
      .join("");
  } catch (err) {
    const gpsText = document.getElementById("home-gps-text");
    if (gpsText) gpsText.textContent = err.message;
  }
}

function openRouteById(routeId) {
  appState.activeRouteId = Number(routeId);
  navigateTo("routes");
}

async function handleHomeRouteSearch(event) {
  event.preventDefault();
  const raw = document.getElementById("home-route-number").value.trim();
  setStatusBox("home-route-error", "");
  if (!raw) {
    setStatusBox("home-route-error", "Please enter one of the supported routes: 119, 116, 62, 303, or 201.", "error");
    return;
  }
  await refreshAllRoutes();
  const match = appState.routes.find((r) => String(r.route_number).toLowerCase() === raw.toLowerCase());
  if (!match) {
    setStatusBox("home-route-error", `Route "${raw}" is not supported. Supported Mysuru routes: 119, 116, 62, 303, 201.`, "warning");
    return;
  }
  openRouteById(match.id);
}

// ---------------------------------------------------------------------------
// View 2: Intelligent Bus Assistant
// ---------------------------------------------------------------------------

function renderTrackingCardHtml(card) {
  if (!card) return "";
  const status = card.overall_status || "UNCONFIGURED";
  const bus = card.bus || {};
  const hasCoords = bus.latitude !== null && bus.latitude !== undefined && bus.longitude !== null && bus.longitude !== undefined;
  const routeDist = card.total_distance_km !== null && card.total_distance_km !== undefined
    ? `${card.stops_count} stops • ${Number(card.total_distance_km).toFixed(2)} km`
    : (card.stops_count ? `${card.stops_count} stops` : "—");

  const gpsSection = hasCoords
    ? `
      <div class="trk-card-grid">
        <div class="trk-kv"><small>Coordinates</small><strong>${Number(bus.latitude).toFixed(5)}, ${Number(bus.longitude).toFixed(5)}${bus.nearest_stop_name ? ` (near ${escapeHtml(bus.nearest_stop_name)})` : ""}</strong></div>
        <div class="trk-kv"><small>Speed &amp; Last Updated</small><strong>${bus.speed_kmh !== null && bus.speed_kmh !== undefined ? `${Number(bus.speed_kmh).toFixed(1)} km/h` : "Not reported"} • ${escapeHtml(bus.last_updated || "—")}</strong></div>
      </div>`
    : `
      <div class="trk-card-grid">
        <div class="trk-kv"><small>GPS Coordinates</small><strong>No live GPS signal received</strong></div>
      </div>`;

  const setupHtml = (card.setup_steps || []).length
    ? `<div class="trk-setup"><strong>To enable live tracking:</strong><ol>${card.setup_steps.map((st) => `<li>${escapeHtml(st)}</li>`).join("")}</ol></div>`
    : "";

  const distNote = card.distinction_note
    ? `<div class="trk-note" style="color:#1e3a8a;"><strong>Route Note:</strong> ${escapeHtml(card.distinction_note)}</div>`
    : "";

  const gmapsLink = card.map_url
    ? `<a href="${escapeHtml(card.map_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-ghost">Open in Google Maps</a>`
    : "";

  const routeBtn = card.route_id
    ? `<button type="button" class="btn btn-sm btn-ghost" onclick="openRouteById(${card.route_id})">View Route Map</button>`
    : "";

  const liveBtn = card.route_number
    ? `<button type="button" class="btn btn-sm btn-primary" onclick="openTrackingForRouteNumber('${escapeHtml(card.route_number)}')">View Live Map</button>`
    : `<button type="button" class="btn btn-sm btn-primary" onclick="navigateTo('tracking')">View Live Map</button>`;

  const destHtml = card.destination
    ? `<div class="trk-kv"><small>Destination</small><strong>${escapeHtml(card.destination)}</strong></div>`
    : "";

  const interHtml = (card.intermediate_stops || []).length
    ? `<div class="trk-kv"><small>Verified Intermediate Stops (${card.intermediate_stops.length})</small><strong>${card.intermediate_stops.map((nm) => escapeHtml(nm)).join(" → ")}</strong></div>`
    : "";

  const refreshBtn = card.route_number
    ? `<button type="button" class="btn btn-sm btn-ghost" onclick="sendAssistantQuery('Where is bus ${escapeHtml(card.route_number)} now?')">Refresh Status</button>`
    : "";

  return `
    <div class="trk-card">
      <div class="trk-card-head">
        <div>
          <div class="trk-card-title">${escapeHtml(card.route_title)}</div>
          <div class="trk-card-sub">
            ${bus.bus_number ? `Bus: ${escapeHtml(bus.bus_number)} • ` : ""}${escapeHtml(routeDist)}
          </div>
        </div>
        <span class="badge badge-${escapeHtml(status)}">${escapeHtml(status)}</span>
      </div>
      <div class="trk-card-grid">
        <div class="trk-kv"><small>Boarding Location</small><strong>${escapeHtml(card.boarding_location || "—")}</strong></div>
        <div class="trk-kv"><small>Platform Information</small><strong>${escapeHtml(card.platform_info || "Data not yet verified")}</strong></div>
        ${destHtml}
        ${interHtml}
      </div>
      ${distNote}
      ${gpsSection}
      ${setupHtml}
      <div class="trk-note">${escapeHtml(card.historical_note || "")}</div>
      <div class="trk-actions">
        ${liveBtn}
        ${routeBtn}
        ${refreshBtn}
        ${gmapsLink}
      </div>
    </div>`;
}

function openTrackingForRouteNumber(routeNum) {
  const filter = document.getElementById("trk-route-filter");
  if (filter) filter.value = String(routeNum);
  appState.trackingMode = "real";
  navigateTo("tracking");
}

function appendChatMessage(sender, text, meta = "", extraHtml = "") {
  const wrap = document.getElementById("assistant-messages");
  const div = document.createElement("div");
  div.className = `chat-msg ${sender}`;
  div.innerHTML =
    (meta ? `<div class="msg-meta">${escapeHtml(meta)}</div>` : "") +
    `<div class="msg-body">${escapeHtml(text)}</div>` +
    (extraHtml || "");
  wrap.appendChild(div);
  wrap.scrollTop = wrap.scrollHeight;
}

function askSuggestedPrompt(btn) {
  const input = document.getElementById("assistant-input");
  input.value = btn.textContent.trim();
  sendAssistantQuery(input.value);
  input.value = "";
}

function shareLocationWithAssistant() {
  if (!navigator.geolocation) {
    appendChatMessage("bot", "Browser geolocation is not supported on this device.", "System");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      appState.userLat = pos.coords.latitude;
      appState.userLon = pos.coords.longitude;
      sendAssistantQuery("Where is my nearest bus stop?");
    },
    () => {
      appendChatMessage("bot", "Location permission denied. Please open Nearby Bus Stops to select a stop manually.", "System");
    },
    { enableHighAccuracy: true, timeout: 10000 }
  );
}

async function handleAssistantSubmit(event) {
  event.preventDefault();
  const input = document.getElementById("assistant-input");
  const msg = input.value.trim();
  if (!msg) return;
  input.value = "";
  await sendAssistantQuery(msg);
}

async function sendAssistantQuery(message) {
  appendChatMessage("user", message, getCurrentLanguage() === "kn" ? "ನೀವು" : "You");
  try {
    const res = await apiRequest("/api/assistant/query", {
      method: "POST",
      body: JSON.stringify({
        message,
        language: getCurrentLanguage(),
        lat: appState.userLat,
        lon: appState.userLon,
      }),
    });

    const meta = `MYSURU TRANSIT Assistant • ${res.intent || "info"} • ${res.engine === "ai_api" ? "AI" : "Rule-based NLP"}`;
    const cardHtml = res.tracking_card ? renderTrackingCardHtml(res.tracking_card) : "";
    appendChatMessage("bot", res.reply, meta, cardHtml);

    const mapStops = res.map_stops || [];
    const livePt = res.live_bus_point || null;
    const cap = document.getElementById("assistant-map-caption");

    if (typeof mtGoogleMaps !== "undefined" && mtGoogleMaps.loaded && (mapStops.length || livePt)) {
      const gInst = ensureGoogleMap("assistant-map");
      if (gInst) {
        clearGoogleOverlays(gInst);
        const bounds = new google.maps.LatLngBounds();
        const pathPts = [];
        mapStops.forEach((s, idx) => {
          if (s.latitude === null || s.longitude === null) return;
          const pos = { lat: s.latitude, lng: s.longitude };
          bounds.extend(pos);
          pathPts.push(pos);
          const m = new google.maps.Marker({
            position: pos,
            map: gInst.map,
            label: { text: String(s.sequence_no || idx + 1), color: "#ffffff", fontSize: "10px", fontWeight: "bold" },
            title: s.name,
          });
          m.addListener("click", () => {
            gInst.infoWindow.setContent(`<strong>#${idx + 1} ${escapeHtml(s.name)}</strong>${s.facilities ? "<br/>" + escapeHtml(s.facilities) : ""}`);
            gInst.infoWindow.open(gInst.map, m);
          });
          gInst.overlays.push(m);
        });
        if (pathPts.length >= 2) {
          let lineCoords = pathPts;
          if (res.route && res.route.id) {
            try {
              const geo = await apiRequest(`/api/routes/${res.route.id}/geometry`);
              if (geo && Array.isArray(geo.coordinates) && geo.coordinates.length >= 2) {
                lineCoords = geo.coordinates.map((p) => ({ lat: p[0], lng: p[1] }));
              }
            } catch (_e) {}
          }
          const poly = new google.maps.Polyline({ path: lineCoords, strokeColor: "#0b2545", strokeWeight: 5, strokeOpacity: 0.9, map: gInst.map });
          gInst.overlays.push(poly);
        }
        if (livePt && livePt.latitude !== null && livePt.longitude !== null) {
          const bPos = { lat: livePt.latitude, lng: livePt.longitude };
          bounds.extend(bPos);
          const bm = new google.maps.Marker({
            position: bPos,
            map: gInst.map,
            label: { text: String(livePt.route_number || "BUS"), color: "#ffffff", fontWeight: "bold", fontSize: "11px" },
            title: `${livePt.bus_number} (${livePt.status_label})`,
          });
          bm.addListener("click", () => {
            gInst.infoWindow.setContent(`<strong>${escapeHtml(livePt.bus_number)} (${escapeHtml(livePt.status_label)})</strong><br/>Updated: ${escapeHtml(livePt.last_updated || "—")}`);
            gInst.infoWindow.open(gInst.map, bm);
          });
          gInst.overlays.push(bm);
          gInst.map.setCenter(bPos);
          gInst.map.setZoom(14);
          cap.textContent = `Showing ${livePt.status_label} GPS position on Google Maps for ${livePt.bus_number}.`;
        } else {
          gInst.map.fitBounds(bounds);
          cap.textContent = res.intent === "tracking"
            ? `Showing verified route map on Google Maps (${mapStops.length} stops). No live GPS signal available.`
            : `Showing ${mapStops.length} stop(s) on Google Maps.`;
        }
        return;
      }
    }

    const mapObj = ensureMap("assistant", "assistant-map");
    if (mapObj && (mapStops.length || livePt)) {
      const pts = [];
      mapStops.forEach((s, idx) => {
        if (s.latitude === null || s.longitude === null) return;
        const pt = [s.latitude, s.longitude];
        pts.push(pt);
        const role = idx === 0 ? "start" : idx === mapStops.length - 1 && mapStops.length > 1 ? "end" : "mid";
        const roleLbl = role === "start" ? "Start Stop" : role === "end" ? "Destination" : "Stop";
        L.marker(pt, { icon: createNumberedStopIcon(s.sequence_no || idx + 1, role) })
          .addTo(mapObj.layerGroup)
          .bindPopup(`<strong>#${idx + 1} ${escapeHtml(s.name)}</strong> (${roleLbl})${s.facilities ? "<br/>" + escapeHtml(s.facilities) : ""}`);
      });
      if (pts.length >= 2) {
        const rid = res.route && res.route.id ? res.route.id : null;
        await drawRoadPolyline(mapObj, (res.intent === "route_info" || res.intent === "tracking") ? rid : null, pts, "#0b2545");
      } else if (pts.length === 1) {
        mapObj.map.setView(pts[0], 15);
      }

      if (livePt && livePt.latitude !== null && livePt.longitude !== null) {
        const busIcon = L.divIcon({
          className: livePt.status_label === "LIVE" ? "bus-pin-live" : "bus-pin-sim",
          html: escapeHtml(livePt.route_number || "BUS"),
          iconSize: [36, 36],
          iconAnchor: [18, 18],
        });
        L.marker([livePt.latitude, livePt.longitude], { icon: busIcon, zIndexOffset: 1200 })
          .addTo(mapObj.layerGroup)
          .bindPopup(
            `<strong>${escapeHtml(livePt.bus_number)} (${escapeHtml(livePt.status_label)})</strong><br/>` +
            `Route ${escapeHtml(livePt.route_number)}<br/>Updated: ${escapeHtml(livePt.last_updated || "—")}`
          )
          .openPopup();
        mapObj.map.setView([livePt.latitude, livePt.longitude], 14);
        cap.textContent = `Showing ${livePt.status_label} GPS position for ${livePt.bus_number} (Route ${livePt.route_number}).`;
      } else if (pts.length) {
        cap.textContent = res.intent === "tracking"
          ? `Showing verified route map (${pts.length} stops). No live GPS signal is currently available.`
          : `Showing ${pts.length} stop(s) on map.`;
      }
    } else if (cap) {
      cap.textContent = "Ask about a route, journey, or stop to display it on the map.";
    }
  } catch (err) {
    appendChatMessage("bot", err.message, "Error");
  }
}

// ---------------------------------------------------------------------------
// View 3: Live Bus Tracking Dashboard
// ---------------------------------------------------------------------------

function stopTrackingPolling() {
  if (appState.trackingTimer) {
    clearInterval(appState.trackingTimer);
    appState.trackingTimer = null;
  }
  if (appState.phoneDemoTimer) {
    clearInterval(appState.phoneDemoTimer);
    appState.phoneDemoTimer = null;
  }
}

function startTrackingPolling() {
  stopTrackingPolling();
  // Poll genuine live GPS every 5 seconds without reloading the page
  appState.trackingTimer = setInterval(() => {
    if (appState.trackingMode === "real") {
      loadLiveTracking();
    }
  }, 5000);
  // Poll Phone-as-GPS Demo Feed every 5 seconds for smooth marker movement
  appState.phoneDemoTimer = setInterval(() => {
    if (appState.trackingMode === "real") {
      loadPhoneDemoTracking();
    }
  }, 5000);
}

function clearLiveBusMarkers() {
  if (appState.maps.tracking) {
    Object.values(appState.liveBusMarkers).forEach((m) => appState.maps.tracking.map.removeLayer(m));
    if (appState.liveRouteOverlay) {
      appState.liveRouteOverlay.clearLayers();
    }
  }
  appState.liveBusMarkers = {};
  appState.liveHasCentered = false;
}

async function selectLiveBus(busId, routeId) {
  appState.selectedLiveBusId = Number(busId);
  const mapObj = appState.maps.tracking;
  if (!mapObj) return;

  const bus = (appState.liveBuses || []).find((b) => Number(b.bus_id) === Number(busId));
  if (bus && bus.latitude !== null && bus.longitude !== null) {
    mapObj.map.setView([bus.latitude, bus.longitude], 14.5);
    const marker = appState.liveBusMarkers[String(busId)];
    if (marker) marker.openPopup();
  }

  // Overlay assigned route road path + numbered stops on tracking map
  if (!appState.liveRouteOverlay) {
    appState.liveRouteOverlay = L.layerGroup().addTo(mapObj.map);
  } else {
    appState.liveRouteOverlay.clearLayers();
  }
  const targetRouteId = routeId || (bus && bus.route_id);
  if (!targetRouteId) return;
  try {
    const detail = await apiRequest(`/api/routes/${targetRouteId}`);
    const stops = detail.stops || [];
    const pts = [];
    stops.forEach((s, idx) => {
      if (s.latitude === null || s.longitude === null) return;
      pts.push([s.latitude, s.longitude]);
      const role = idx === 0 ? "start" : idx === stops.length - 1 && stops.length > 1 ? "end" : "mid";
      L.marker([s.latitude, s.longitude], { icon: createNumberedStopIcon(s.sequence_no, role) })
        .addTo(appState.liveRouteOverlay)
        .bindPopup(`<strong>#${s.sequence_no} ${escapeHtml(s.name)}</strong><br/>Route ${escapeHtml(detail.route.route_number)}`);
    });
    const fakeObj = { map: mapObj.map, layerGroup: appState.liveRouteOverlay };
    if (pts.length >= 2) {
      let coords = pts;
      try {
        const geo = await apiRequest(`/api/routes/${targetRouteId}/geometry`);
        if (geo && Array.isArray(geo.coordinates) && geo.coordinates.length >= 2) {
          coords = geo.coordinates;
        }
      } catch (_e) {}
      L.polyline(coords, { color: "#0b2545", weight: 4, opacity: 0.72 }).addTo(fakeObj.layerGroup);
    }
  } catch (_err) {}
}

function showPassengerOnTrackingMap() {
  const mapObj = ensureMap("tracking", "tracking-map");
  if (!mapObj || !navigator.geolocation) {
    setStatusBox("tracking-mode-banner", "Geolocation is not supported by your browser.", "warning");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const latlng = [pos.coords.latitude, pos.coords.longitude];
      if (appState.passengerMarker) {
        appState.passengerMarker.setLatLng(latlng);
      } else {
        appState.passengerMarker = L.circleMarker(latlng, {
          radius: 9,
          color: "#1d4ed8",
          fillColor: "#3b82f6",
          fillOpacity: 0.92,
          weight: 2,
        })
          .addTo(mapObj.map)
          .bindPopup("<strong>Your Current Location</strong>");
      }
      mapObj.map.setView(latlng, 14);
      appState.passengerMarker.openPopup();
    },
    () => setStatusBox("tracking-mode-banner", "Location permission denied. Enable GPS to view your position.", "warning"),
    { enableHighAccuracy: true, timeout: 10000 }
  );
}

function clearPhoneDemoMarkers() {
  if (appState.maps.tracking) {
    Object.values(appState.phoneDemoMarkers).forEach((m) => {
      appState.maps.tracking.map.removeLayer(m);
    });
  }
  appState.phoneDemoMarkers = {};
  appState.phoneDemoHasCentered = false;
}

function normalizeRouteKey(val) {
  const m = String(val || "").match(/(\d+)/);
  return m ? m[1] : String(val || "").trim();
}

function renderTrackingTable() {
  const tbody = document.getElementById("tracking-tbody");
  if (!tbody) return;
  const searchVal = (document.getElementById("trk-search-input")?.value || "").trim().toLowerCase();
  const buses = (appState.liveBuses || []).filter((b) => {
    if (!searchVal) return true;
    const hay = `${b.bus_number} ${b.route_number} ${b.route_name || ""} ${b.destination || ""}`.toLowerCase();
    return hay.includes(searchVal);
  });
  const demoByRoute = {};
  (appState.phoneDemoFeeds || []).forEach((f) => {
    const key = normalizeRouteKey(f.route_number || f.route_id);
    // Treat phone-demo record within 30s as Active
    if (key && (f.age_seconds === undefined || f.age_seconds <= 30 || f.signal_status === "active")) {
      demoByRoute[key] = f;
    } else if (key && f.signal_status === "stale") {
      demoByRoute[key] = f;
    }
  });

  if (!buses.length && !Object.keys(demoByRoute).length) {
    tbody.innerHTML = '<tr><td colspan="7" class="muted">No buses registered for this filter.</td></tr>';
    return;
  }

  const matchedDemoKeys = new Set();
  const rowsHtml = buses.map((b) => {
    const rKey = normalizeRouteKey(b.route_number);
    const hasRealFix = b.signal_status === "active" || b.signal_status === "stale";
    const demo = !hasRealFix ? demoByRoute[rKey] : null;

    if (demo) {
      matchedDemoKeys.add(rKey);
      const isRecent = demo.age_seconds === undefined ? demo.signal_status === "active" : demo.age_seconds <= 30;
      const lat = Number(demo.lat ?? demo.latitude);
      const lng = Number(demo.lng ?? demo.longitude);
      const speedVal = demo.speed ?? demo.speed_kmh;
      const speedStr = speedVal !== null && speedVal !== undefined ? `${Number(speedVal).toFixed(1)} km/h` : "—";
      const nearestName = demo.location_context && demo.location_context.nearest_stop_name
        ? `${escapeHtml(demo.location_context.nearest_stop_name)} — `
        : "";
      const eta =
        demo.location_context && demo.location_context.eta_to_next_stop_min !== null
          ? `${demo.location_context.eta_to_next_stop_min} min to ${escapeHtml(demo.location_context.next_stop_name || "stop")}`
          : "—";
      const statusBadge = isRecent
        ? '<span class="badge badge-active">Active</span>'
        : '<span class="badge badge-stale">stale</span>';
      return `
        <tr class="phone-demo-row" style="background:#f5f7ff;">
          <td><strong>${escapeHtml(b.bus_number)}</strong><br/><span class="badge badge-phone-demo">Demo GPS (Phone Feed)</span></td>
          <td>${escapeHtml(b.route_number)}${demo.direction ? `<br/><small class="muted">${escapeHtml(demo.direction)}</small>` : ""}</td>
          <td>${nearestName}${lat.toFixed(5)}, ${lng.toFixed(5)}<br/><small class="muted">Demo GPS (Phone Feed)${demo.accuracy_m !== null && demo.accuracy_m !== undefined ? ` &bull; &plusmn;${Math.round(demo.accuracy_m)} m` : ""}</small></td>
          <td>${speedStr}</td>
          <td>${escapeHtml(demo.last_updated || demo.updated_at || "—")}</td>
          <td>${statusBadge}</td>
          <td>${eta}</td>
        </tr>`;
    }

    const loc = b.location_context
      ? `${escapeHtml(b.location_context.nearest_stop_name)} (${b.latitude.toFixed(4)}, ${b.longitude.toFixed(4)})`
      : "Live GPS unavailable";
    const accTxt = b.accuracy_m !== null && b.accuracy_m !== undefined ? `<br/><small class="muted">&plusmn;${Math.round(b.accuracy_m)} m accuracy</small>` : "";
    const navLink = b.latitude !== null && b.longitude !== null
      ? `<br/><a href="https://www.google.com/maps/dir/?api=1&destination=${b.latitude},${b.longitude}" target="_blank" rel="noopener noreferrer" style="font-size:0.76rem;">Navigate in Google Maps</a>`
      : "";
    const speed = b.speed_kmh !== null ? `${b.speed_kmh.toFixed(1)} km/h` : "—";
    const eta =
      b.location_context && b.location_context.eta_to_next_stop_min !== null
        ? `${b.location_context.eta_to_next_stop_min} min to ${escapeHtml(b.location_context.next_stop_name || "stop")}`
        : "—";
    const lbl = b.status_label || (b.signal_status === "active" ? "LIVE" : b.signal_status === "stale" ? "STALE" : "OFFLINE");
    return `
      <tr style="cursor:pointer;" onclick="selectLiveBus(${b.bus_id}, ${b.route_id || 'null'})" title="Click to focus bus & show route">
        <td><strong>${escapeHtml(b.bus_number)}</strong><br/><small class="muted">REAL</small></td>
        <td>${escapeHtml(b.route_number)}${b.route_number === "201" ? '<br/><small class="muted">Chamundi Betta</small>' : (b.direction ? `<br/><small class="muted">${escapeHtml(b.direction)}</small>` : "")}</td>
        <td>${loc}${accTxt}${navLink}</td>
        <td>${speed}</td>
        <td>${escapeHtml(b.last_updated || "No signal")}</td>
        <td><span class="badge badge-${escapeHtml(lbl)}">${escapeHtml(lbl)}</span></td>
        <td>${eta}</td>
      </tr>`;
  });

  // Also include any phone-demo route that has no placeholder row in `buses`
  Object.keys(demoByRoute).forEach((k) => {
    if (matchedDemoKeys.has(k)) return;
    const demo = demoByRoute[k];
    const lat = Number(demo.lat ?? demo.latitude);
    const lng = Number(demo.lng ?? demo.longitude);
    const speedVal = demo.speed ?? demo.speed_kmh;
    const isRecent = demo.age_seconds === undefined ? demo.signal_status === "active" : demo.age_seconds <= 30;
    rowsHtml.unshift(`
      <tr class="phone-demo-row" style="background:#f5f7ff;">
        <td><strong>${escapeHtml(demo.bus_label)}</strong><br/><span class="badge badge-phone-demo">Demo GPS (Phone Feed)</span></td>
        <td>${escapeHtml(demo.route_number)}<br/><small class="muted">${escapeHtml(demo.direction || "")}</small></td>
        <td>${lat.toFixed(5)}, ${lng.toFixed(5)}<br/><small class="muted">Demo GPS (Phone Feed)</small></td>
        <td>${speedVal !== null && speedVal !== undefined ? Number(speedVal).toFixed(1) + " km/h" : "—"}</td>
        <td>${escapeHtml(demo.last_updated || demo.updated_at || "—")}</td>
        <td><span class="badge ${isRecent ? "badge-active" : "badge-stale"}">${isRecent ? "Active" : "stale"}</span></td>
        <td>—</td>
      </tr>`);
  });

  tbody.innerHTML = rowsHtml.join("");
}

function renderPhoneDemoRows(_feeds) {
  renderTrackingTable();
}

async function loadPhoneDemoTracking() {
  if (appState.trackingMode !== "real") return;
  const filter = document.getElementById("trk-route-filter").value;
  const qs = filter ? `?route_number=${encodeURIComponent(filter)}` : "";
  const banner = document.getElementById("phone-demo-banner");
  try {
    const data = await apiRequest(`/api/tracking/phone-demo${qs}`);
    const feeds = data.feeds || [];
    appState.phoneDemoFeeds = feeds;

    if (banner) {
      if (feeds.length) {
        banner.classList.remove("hidden");
        banner.innerHTML =
          `<strong>Demo GPS (Phone Feed):</strong> Showing ${feeds.length} active phone-transmitted route marker(s) (refreshes every 3s). ` +
          `This is a demonstration feed — official KSRTC live GPS remains separate above.`;
      } else {
        banner.classList.add("hidden");
        banner.innerHTML = "";
      }
    }

    renderPhoneDemoRows(feeds);

    const mapObj = appState.maps.tracking;
    if (!mapObj) return;

    const seenRoutes = new Set();
    const pts = [];
    feeds.forEach((f) => {
      const key = `${f.route_number}`;
      seenRoutes.add(key);
      const latlng = [f.latitude, f.longitude];
      pts.push(latlng);
      const popupHtml =
        `<strong>Demo GPS (Phone Feed)</strong><br/>` +
        `Route ${escapeHtml(f.route_number)} (${escapeHtml(f.direction)}) &bull; ${escapeHtml(f.bus_label)}<br/>` +
        `Coords: ${f.latitude.toFixed(5)}, ${f.longitude.toFixed(5)}<br/>` +
        `Speed: ${f.speed_kmh !== null ? f.speed_kmh.toFixed(1) + " km/h" : "—"}<br/>` +
        `Updated: ${escapeHtml(f.last_updated || "—")} (${escapeHtml(f.signal_status)})`;

      if (appState.phoneDemoMarkers[key]) {
        // Smoothly move existing marker every 3 seconds without flickering
        appState.phoneDemoMarkers[key].setLatLng(latlng);
        appState.phoneDemoMarkers[key].setPopupContent(popupHtml);
      } else {
        const icon = L.divIcon({
          className: "bus-pin-phone",
          html: escapeHtml(f.route_number),
          iconSize: [36, 36],
          iconAnchor: [18, 18],
        });
        appState.phoneDemoMarkers[key] = L.marker(latlng, {
          icon,
          zIndexOffset: 1200,
        })
          .addTo(mapObj.map)
          .bindPopup(popupHtml);
      }
    });

    // Remove markers whose demo feed stopped/expired
    Object.keys(appState.phoneDemoMarkers).forEach((key) => {
      if (!seenRoutes.has(key)) {
        mapObj.map.removeLayer(appState.phoneDemoMarkers[key]);
        delete appState.phoneDemoMarkers[key];
      }
    });

    if (pts.length && !appState.phoneDemoHasCentered) {
      appState.phoneDemoHasCentered = true;
      if (pts.length === 1) {
        mapObj.map.setView(pts[0], 15);
      } else {
        mapObj.map.fitBounds(pts, { padding: [40, 40], maxZoom: 15 });
      }
    }
  } catch (_err) {
    // Keep UI stable if transient poll fails
  }
}

async function initTrackingPage() {
  await refreshAllRoutes();
  const simSel = document.getElementById("sim-route-select");
  if (simSel) {
    simSel.innerHTML = appState.routes
      .map((r) => `<option value="${r.id}">Route ${escapeHtml(r.route_number)} (${escapeHtml(r.direction)})</option>`)
      .join("");
  }
  ensureMap("tracking", "tracking-map");
  setTrackingMode(appState.trackingMode);
}

function setTrackingMode(mode) {
  appState.trackingMode = mode === "simulated" ? "simulated" : "real";
  const isReal = appState.trackingMode === "real";

  document.getElementById("btn-mode-real").className = `btn ${isReal ? "btn-primary" : "btn-ghost"}`;
  document.getElementById("btn-mode-sim").className = `btn ${!isReal ? "btn-primary" : "btn-ghost"}`;
  document.getElementById("real-controls-bar").classList.toggle("hidden", !isReal);
  document.getElementById("sim-controls-bar").classList.toggle("hidden", isReal);

  if (isReal) {
    stopRouteSimulation(true);
    document.getElementById("tracking-map-title").textContent = "Live GPS Map (REAL GPS Mode)";
    document.getElementById("tracking-table-title").textContent = "Registered Fleet & GPS Status (REAL)";
    loadLiveTracking().then(() => loadPhoneDemoTracking());
    startTrackingPolling();
  } else {
    stopTrackingPolling();
    clearPhoneDemoMarkers();
    clearLiveBusMarkers();
    const banner = document.getElementById("phone-demo-banner");
    if (banner) banner.classList.add("hidden");
    document.getElementById("tracking-map-title").textContent = "Simulated GPS Map (SIMULATED Mode)";
    document.getElementById("tracking-table-title").textContent = "Simulated Bus Status (SIMULATED GPS)";
    setStatusBox(
      "tracking-mode-banner",
      "<strong>SIMULATED GPS TRACKING:</strong> Virtual bus moves smoothly along verified Mysuru route coordinates. Completely separate from REAL GPS data.",
      "warning",
      true
    );
    prepareRouteSimulation();
  }
}

async function loadLiveTracking() {
  const filter = document.getElementById("trk-route-filter").value;
  const qs = filter ? `?route_number=${encodeURIComponent(filter)}` : "";
  try {
    const data = await apiRequest(`/api/tracking/live${qs}`);
    appState.liveBuses = data.buses || [];
    document.getElementById("trk-active-cnt").textContent = data.active_buses;
    document.getElementById("trk-stale-cnt").textContent = data.stale_buses;
    document.getElementById("trk-unavail-cnt").textContent = data.unavailable_buses;
    document.getElementById("trk-checked-at").textContent = data.checked_at || "—";

    if (data.overall_status === "LIVE") {
      setStatusBox(
        "tracking-mode-banner",
        `<strong>LIVE GPS:</strong> ${escapeHtml(data.summary_message)} Provider: ${escapeHtml(data.provider_name)}.`,
        "success",
        true
      );
    } else if (data.overall_status === "STALE") {
      setStatusBox(
        "tracking-mode-banner",
        `<strong>STALE GPS:</strong> ${escapeHtml(data.summary_message)}`,
        "warning",
        true
      );
    } else if (data.overall_status === "OFFLINE") {
      setStatusBox(
        "tracking-mode-banner",
        `<strong>OFFLINE:</strong> ${escapeHtml(data.summary_message)} Open <em>Bus Driver GPS Tracker</em> or push from an authorised GPS device.`,
        "warning",
        true
      );
    } else {
      const missingHtml = (data.missing_config || []).length
        ? `<br/><small><strong>Missing configuration:</strong> ${data.missing_config.map((m) => escapeHtml(m)).join(" • ")}</small>`
        : "";
      setStatusBox(
        "tracking-mode-banner",
        `<strong>UNCONFIGURED:</strong> ${escapeHtml(data.summary_message)}${missingHtml}`,
        "warning",
        true
      );
    }

    const buses = appState.liveBuses;
    renderTrackingTable();

    // Render live bus markers using Google Maps JS API if configured, else Leaflet fallback
    if (typeof mtGoogleMaps !== "undefined" && mtGoogleMaps.loaded) {
      const gInst = ensureGoogleMap("tracking-map");
      if (gInst) {
        const seenBusIds = new Set();
        const bounds = new google.maps.LatLngBounds();
        let hasPoint = false;
        buses.forEach((b) => {
          if (b.latitude === null || b.longitude === null) return;
          hasPoint = true;
          const key = String(b.bus_id);
          seenBusIds.add(key);
          const pos = { lat: b.latitude, lng: b.longitude };
          bounds.extend(pos);
          const lbl = b.status_label || "OFFLINE";
          const content =
            `<strong>${escapeHtml(b.bus_number)} (Route ${escapeHtml(b.route_number)})</strong><br/>` +
            `${escapeHtml(b.route_name || "")}<br/>Status: <strong>${escapeHtml(lbl)}</strong><br/>` +
            `Speed: ${b.speed_kmh !== null ? b.speed_kmh.toFixed(1) + " km/h" : "—"}<br/>` +
            `Last update: ${escapeHtml(b.last_updated || "N/A")}`;
          if (gInst.busMarkers[key]) {
            smoothMoveGoogleMarker(gInst.busMarkers[key], b.latitude, b.longitude, 700);
          } else {
            const m = new google.maps.Marker({
              position: pos,
              map: gInst.map,
              label: { text: String(b.route_number), color: "#ffffff", fontWeight: "bold", fontSize: "11px" },
              title: `${b.bus_number} (Route ${b.route_number})`,
            });
            m.addListener("click", () => {
              gInst.infoWindow.setContent(content);
              gInst.infoWindow.open(gInst.map, m);
            });
            gInst.busMarkers[key] = m;
          }
        });
        Object.keys(gInst.busMarkers).forEach((k) => {
          if (!seenBusIds.has(k)) {
            gInst.busMarkers[k].setMap(null);
            delete gInst.busMarkers[k];
          }
        });
        if (hasPoint && !appState.liveHasCentered) {
          appState.liveHasCentered = true;
          gInst.map.fitBounds(bounds);
        }
      }
    } else {
      const mapObj = appState.maps.tracking || ensureMap("tracking", "tracking-map");
      if (mapObj) {
        const seenBusIds = new Set();
        const pts = [];
        buses.forEach((b) => {
          if (b.latitude === null || b.longitude === null) return;
          const key = String(b.bus_id);
          seenBusIds.add(key);
          const latlng = [b.latitude, b.longitude];
          pts.push(latlng);
          const lbl = b.status_label || (b.signal_status === "active" ? "LIVE" : "STALE");
          const popupHtml =
            `<strong>${escapeHtml(b.bus_number)} (Route ${escapeHtml(b.route_number)})</strong><br/>` +
            (b.route_name ? `${escapeHtml(b.route_name)}<br/>` : "") +
            `Status: <strong>${escapeHtml(lbl)}</strong><br/>` +
            `Coords: ${b.latitude.toFixed(5)}, ${b.longitude.toFixed(5)}<br/>` +
            `Speed: ${b.speed_kmh !== null ? b.speed_kmh.toFixed(1) + " km/h" : "—"}<br/>` +
            `Last update: ${escapeHtml(b.last_updated || "N/A")}`;

          if (appState.liveBusMarkers[key]) {
            appState.liveBusMarkers[key].setLatLng(latlng);
            appState.liveBusMarkers[key].setPopupContent(popupHtml);
          } else {
            const icon = L.divIcon({
              className: "bus-pin-live",
              html: escapeHtml(b.route_number),
              iconSize: [36, 36],
              iconAnchor: [18, 18],
            });
            const marker = L.marker(latlng, { icon, zIndexOffset: 1100 })
              .addTo(mapObj.map)
              .bindPopup(popupHtml);
            marker.on("click", () => selectLiveBus(b.bus_id, b.route_id));
            appState.liveBusMarkers[key] = marker;
          }
        });

        Object.keys(appState.liveBusMarkers).forEach((key) => {
          if (!seenBusIds.has(key)) {
            mapObj.map.removeLayer(appState.liveBusMarkers[key]);
            delete appState.liveBusMarkers[key];
          }
        });

        if (pts.length && !appState.liveHasCentered) {
          appState.liveHasCentered = true;
          if (pts.length === 1) {
            mapObj.map.setView(pts[0], 14.5);
          } else {
            mapObj.map.fitBounds(pts, { padding: [38, 38], maxZoom: 15 });
          }
        }
      }
    }
    if (appState.phoneDemoFeeds.length) {
      renderTrackingTable();
    }
  } catch (err) {
    setStatusBox("tracking-mode-banner", err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// B. SIMULATED GPS TRACKING (Smooth Virtual Bus Along Verified Route Coords)
// ---------------------------------------------------------------------------

const simState = {
  route: null,
  stops: [],
  coords: [],
  idx: 0,
  timer: null,
  paused: false,
  running: false,
  marker: null,
  googleMarker: null,
  persistTick: 0,
};

async function prepareRouteSimulation() {
  const routeId = document.getElementById("sim-route-select")?.value;
  if (!routeId) return;
  try {
    const [detail, geo] = await Promise.all([
      apiRequest(`/api/routes/${routeId}`),
      apiRequest(`/api/routes/${routeId}/geometry`),
    ]);
    simState.route = detail.route;
    simState.stops = detail.stops || [];
    simState.coords = (geo.coordinates && geo.coordinates.length >= 2)
      ? geo.coordinates
      : simState.stops.filter((s) => s.latitude !== null && s.longitude !== null).map((s) => [s.latitude, s.longitude]);
    simState.idx = 0;

    // Render verified route + individual stops
    if (typeof mtGoogleMaps !== "undefined" && mtGoogleMaps.loaded) {
      const gInst = ensureGoogleMap("tracking-map");
      clearGoogleOverlays(gInst);
      const bounds = new google.maps.LatLngBounds();
      const pathPts = simState.coords.map((p) => { const pt = { lat: p[0], lng: p[1] }; bounds.extend(pt); return pt; });
      const poly = new google.maps.Polyline({ path: pathPts, strokeColor: "#0b2545", strokeWeight: 5, strokeOpacity: 0.85, map: gInst.map });
      gInst.overlays.push(poly);
      simState.stops.forEach((s, i) => {
        if (s.latitude === null || s.longitude === null) return;
        const m = new google.maps.Marker({
          position: { lat: s.latitude, lng: s.longitude },
          map: gInst.map,
          label: { text: String(s.sequence_no), color: "#ffffff", fontSize: "10px", fontWeight: "bold" },
          title: s.name,
        });
        gInst.overlays.push(m);
      });
      gInst.map.fitBounds(bounds);
      simState.googleMarker = null;
    } else {
      const mapObj = ensureMap("tracking", "tracking-map");
      simState.stops.forEach((s, i) => {
        if (s.latitude === null || s.longitude === null) return;
        const role = i === 0 ? "start" : i === simState.stops.length - 1 ? "end" : "mid";
        L.marker([s.latitude, s.longitude], { icon: createNumberedStopIcon(s.sequence_no, role) })
          .addTo(mapObj.layerGroup)
          .bindPopup(`<strong>#${s.sequence_no} ${escapeHtml(s.name)}</strong>`);
      });
      if (simState.coords.length >= 2) {
        const poly = L.polyline(simState.coords, { color: "#0b2545", weight: 5, opacity: 0.88 }).addTo(mapObj.layerGroup);
        mapObj.map.fitBounds(poly.getBounds(), { padding: [28, 28] });
      }
      simState.marker = null;
    }

    const navEl = document.getElementById("sim-gmaps-nav");
    if (navEl && simState.stops.length) {
      const last = simState.stops[simState.stops.length - 1];
      if (last.latitude !== null && last.longitude !== null) {
        navEl.href = `https://www.google.com/maps/dir/?api=1&destination=${last.latitude},${last.longitude}`;
        navEl.classList.remove("hidden");
      }
    }

    renderSimStatusRow();
    document.getElementById("sim-progress-text").textContent =
      `Route ${simState.route.route_number} (${simState.route.direction}) ready: ${simState.stops.length} stops, ${simState.coords.length} verified road points. Click Start.`;
  } catch (err) {
    setStatusBox("tracking-mode-banner", err.message, "error");
  }
}

function renderSimStatusRow() {
  const tbody = document.getElementById("tracking-tbody");
  if (!tbody || !simState.route || !simState.coords.length) return;
  const pt = simState.coords[Math.min(simState.idx, simState.coords.length - 1)];
  const pct = Math.round((simState.idx / Math.max(1, simState.coords.length - 1)) * 100);
  const spdMult = Number(document.getElementById("sim-speed-select")?.value || 1);
  const simSpeed = (20 * spdMult).toFixed(1);
  tbody.innerHTML = `
    <tr style="background:#fff7ed;">
      <td><strong>SIM-BUS-${escapeHtml(simState.route.route_number)}</strong><br/><span class="badge badge-SIMULATED">SIMULATED</span></td>
      <td>Route ${escapeHtml(simState.route.route_number)}<br/><small class="muted">${escapeHtml(simState.route.direction)}</small></td>
      <td>${pt[0].toFixed(5)}, ${pt[1].toFixed(5)}<br/><small class="muted">Virtual bus (${pct}% along route)</small><br/><a href="https://www.google.com/maps/dir/?api=1&destination=${pt[0]},${pt[1]}" target="_blank" rel="noopener noreferrer" style="font-size:0.76rem;">Navigate in Google Maps</a></td>
      <td>~${simSpeed} km/h (sim)</td>
      <td>${new Date().toLocaleTimeString()}</td>
      <td><span class="badge badge-SIMULATED">${simState.paused ? "PAUSED" : simState.running ? "SIMULATED" : "READY"}</span></td>
      <td>${pct}% complete</td>
    </tr>`;
}

function moveSimMarker(pt) {
  const popup =
    `<strong>SIMULATED GPS – Demonstration Only</strong><br/>` +
    `Route ${escapeHtml(simState.route.route_number)} (${escapeHtml(simState.route.direction)})<br/>` +
    `Coords: ${pt[0].toFixed(5)}, ${pt[1].toFixed(5)}`;
  if (typeof mtGoogleMaps !== "undefined" && mtGoogleMaps.loaded) {
    const gInst = ensureGoogleMap("tracking-map");
    if (!simState.googleMarker) {
      simState.googleMarker = new google.maps.Marker({
        position: { lat: pt[0], lng: pt[1] },
        map: gInst.map,
        label: { text: "SIM", color: "#ffffff", fontWeight: "bold", fontSize: "10px" },
        title: `SIM-BUS-${simState.route.route_number} (SIMULATED)`,
      });
      gInst.overlays.push(simState.googleMarker);
    } else {
      smoothMoveGoogleMarker(simState.googleMarker, pt[0], pt[1], 320);
    }
  } else if (appState.maps.tracking) {
    if (!simState.marker) {
      const icon = L.divIcon({ className: "bus-pin-sim", html: "SIM", iconSize: [36, 36], iconAnchor: [18, 18] });
      simState.marker = L.marker(pt, { icon, zIndexOffset: 1300 }).addTo(appState.maps.tracking.layerGroup).bindPopup(popup);
    } else {
      simState.marker.setLatLng(pt).setPopupContent(popup);
    }
  }
}

async function startRouteSimulation() {
  if (!simState.coords.length) await prepareRouteSimulation();
  if (!simState.coords.length) return;
  if (simState.timer) clearInterval(simState.timer);

  simState.running = true;
  simState.paused = false;
  document.getElementById("sim-start-btn").disabled = true;
  document.getElementById("sim-pause-btn").disabled = false;
  document.getElementById("sim-pause-btn").textContent = "Pause";
  document.getElementById("sim-stop-btn").disabled = false;

  const mult = Number(document.getElementById("sim-speed-select")?.value || 1);
  const stepMs = Math.max(120, Math.round(600 / mult));

  moveSimMarker(simState.coords[simState.idx]);
  simState.timer = setInterval(() => {
    if (simState.paused) return;
    simState.idx = (simState.idx + 1) % simState.coords.length;
    const pt = simState.coords[simState.idx];
    moveSimMarker(pt);
    renderSimStatusRow();
    const pct = Math.round((simState.idx / Math.max(1, simState.coords.length - 1)) * 100);
    document.getElementById("sim-progress-text").textContent =
      `SIMULATED GPS running on Route ${simState.route.route_number} (${pct}% • point ${simState.idx + 1}/${simState.coords.length})`;

    // Persist periodic sample into isolated simulated_gps_locations table (never touches real GPS)
    simState.persistTick += 1;
    if (simState.persistTick % 5 === 0) {
      fetch("/api/simulation/record", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          route_id: simState.route.id,
          bus_label: `SIM-BUS-${simState.route.route_number}`,
          latitude: pt[0],
          longitude: pt[1],
          speed_kmh: 20 * mult,
        }),
      }).catch(() => {});
    }
  }, stepMs);
}

function togglePauseRouteSimulation() {
  if (!simState.running) return;
  simState.paused = !simState.paused;
  document.getElementById("sim-pause-btn").textContent = simState.paused ? "Resume" : "Pause";
  renderSimStatusRow();
}

function stopRouteSimulation(silent = false) {
  if (simState.timer) { clearInterval(simState.timer); simState.timer = null; }
  simState.running = false;
  simState.paused = false;
  simState.idx = 0;
  const startBtn = document.getElementById("sim-start-btn");
  const pauseBtn = document.getElementById("sim-pause-btn");
  const stopBtn = document.getElementById("sim-stop-btn");
  if (startBtn) startBtn.disabled = false;
  if (pauseBtn) { pauseBtn.disabled = true; pauseBtn.textContent = "Pause"; }
  if (stopBtn) stopBtn.disabled = true;
  if (simState.route) {
    fetch("/api/simulation/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ route_id: simState.route.id }),
    }).catch(() => {});
  }
  if (!silent && simState.coords.length) {
    moveSimMarker(simState.coords[0]);
    renderSimStatusRow();
    document.getElementById("sim-progress-text").textContent = "Simulation stopped and reset to starting stop.";
  }
}

async function resetRouteSimulation() {
  stopRouteSimulation(true);
  await prepareRouteSimulation();
}

async function runSimulatedTracking(_focus) {
  await prepareRouteSimulation();
}

function pickSampleDemoTime() {
  if (appState.simSampleTime) {
    document.getElementById("sim-time-input").value = appState.simSampleTime;
    runSimulatedTracking(true);
  } else {
    document.getElementById("sim-time-input").value = "09:15";
    runSimulatedTracking(true);
  }
}

function openTrackingForActiveRoute() {
  const filter = document.getElementById("trk-route-filter");
  if (filter && appState.activeRouteNumber) {
    filter.value = appState.activeRouteNumber;
  }
  appState.trackingMode = "real";
  navigateTo("tracking");
}

// ---------------------------------------------------------------------------
// View 4: Route Explorer
// ---------------------------------------------------------------------------

async function initRouteDetailsPage() {
  showBanner("Loading Mysuru routes...");
  try {
    await refreshAllRoutes();
    const select = document.getElementById("route-select");
    select.innerHTML = appState.routes
      .map(
        (r) =>
          `<option value="${r.id}">Route ${escapeHtml(r.route_number)}: ${escapeHtml(r.start_point)} → ${escapeHtml(r.destination)} (${escapeHtml(r.direction)})</option>`
      )
      .join("");

    const chosenId = appState.routes.some((r) => r.id === appState.activeRouteId)
      ? appState.activeRouteId
      : appState.routes[0]?.id;

    if (chosenId) {
      select.value = String(chosenId);
      await loadRouteDetail(chosenId);
    }
    hideBanner();
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function handleRouteNumberSearch(event) {
  event.preventDefault();
  const raw = document.getElementById("route-number-input").value.trim();
  if (!raw) return;
  await refreshAllRoutes();
  const match = appState.routes.find((r) => String(r.route_number).toLowerCase() === raw.toLowerCase());
  if (!match) {
    setStatusBox("route-search-status", `Route "${raw}" not found. Supported Mysuru routes: 119, 116, 62, 303, 201.`, "warning");
    return;
  }
  setStatusBox("route-search-status", "");
  await loadRouteDetail(match.id);
}

function renderDirectionBar(routeNumber) {
  const bar = document.getElementById("route-direction-bar");
  const siblings = appState.routes.filter((r) => String(r.route_number) === String(routeNumber));
  if (siblings.length <= 1) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  bar.innerHTML =
    `<span class="muted"><strong>Direction:</strong></span>` +
    siblings
      .map(
        (r) => `
        <button type="button" class="btn btn-sm ${r.id === appState.activeRouteId ? "btn-primary" : "btn-ghost"}" onclick="loadRouteDetail(${r.id})">
          ${escapeHtml(r.direction)}: ${escapeHtml(r.start_point)} &rarr; ${escapeHtml(r.destination)}
        </button>`
      )
      .join("");
}

async function loadRouteDetail(routeId) {
  if (!routeId) return;
  appState.activeRouteId = Number(routeId);
  try {
    const data = await apiRequest(`/api/routes/${routeId}`);
    const route = data.route;
    const stops = data.stops || [];
    appState.activeRouteNumber = route.route_number;

    document.getElementById("route-number-input").value = route.route_number;
    document.getElementById("route-select").value = String(route.id);
    renderDirectionBar(route.route_number);

    const distTxt = data.total_distance_km !== null ? `${data.total_distance_km.toFixed(2)} km` : "Data not yet verified";
    const durTxt = data.estimated_duration_minutes !== null ? `~${data.estimated_duration_minutes} min` : "Data not yet verified";

    const sum = document.getElementById("route-summary-bar");
    sum.classList.remove("hidden");
    sum.innerHTML = `
      <div class="stat-card"><div class="stat-label">Route</div><div class="stat-value">${escapeHtml(route.route_number)} (${escapeHtml(route.direction)})</div></div>
      <div class="stat-card"><div class="stat-label">Total Stops</div><div class="stat-value">${stops.length}</div></div>
      <div class="stat-card"><div class="stat-label">Distance</div><div class="stat-value">${distTxt}</div></div>
      <div class="stat-card"><div class="stat-label">Est. Duration</div><div class="stat-value">${durTxt}</div></div>
      <div class="stat-card"><div class="stat-label">Platform / Fare</div><div class="stat-value" style="font-size:0.86rem;">${escapeHtml(route.platform_info)}<br/><span class="muted">Fare: ${escapeHtml(route.fare_info)}</span></div></div>
    `;

    const vbox = document.getElementById("route-verification-box");
    const vType = route.verification_status === "verified" ? "success" : route.verification_status === "partially_verified" ? "info" : "warning";
    const auditInfo = route.verified_at ? ` &bull; <strong>Reviewed:</strong> ${escapeHtml(String(route.verified_at).slice(0, 10))}${route.verified_by ? ` (${escapeHtml(route.verified_by)})` : ""}` : "";
    setStatusBox(
      "route-verification-box",
      `${verificationBadge(route.verification_status)} <strong>Operating Hours:</strong> ${escapeHtml(route.operating_hours)}${auditInfo} &bull; <strong>Note:</strong> ${escapeHtml(route.source_note || "Data not yet verified")}`,
      vType,
      true
    );

    const listEl = document.getElementById("route-stops-list");
    listEl.innerHTML = stops.length
      ? stops
          .map(
            (s) => `
          <li class="stop-item" data-stop-id="${s.stop_id}" onclick="selectRouteStop(${s.stop_id})">
            <div class="stop-item-head">
              <span><span class="seq-pill">${s.sequence_no}</span>${escapeHtml(s.name)}</span>
              <span class="muted">${s.cumulative_distance_km !== null ? s.cumulative_distance_km.toFixed(2) + " km" : "—"}</span>
            </div>
            <div class="muted" style="font-size:0.8rem;margin-top:3px;">
              ${escapeHtml(s.name_kn || "")} ${s.name_kn ? "• " : ""}${escapeHtml(s.facilities)}
            </div>
          </li>`
          )
          .join("")
      : '<li class="muted">No stops assigned yet.</li>';

    const mapObj = ensureMap("route", "route-map");
    appState.routeMarkers = {};
    const latLngs = [];
    stops.forEach((s, idx) => {
      if (s.latitude === null || s.longitude === null) return;
      const pt = [s.latitude, s.longitude];
      latLngs.push(pt);
      const role = idx === 0 ? "start" : idx === stops.length - 1 && stops.length > 1 ? "end" : "mid";
      const roleLabel = role === "start" ? "Starting Stop" : role === "end" ? "Destination" : "Intermediate Stop";
      const marker = L.marker(pt, { icon: createNumberedStopIcon(s.sequence_no, role) }).addTo(mapObj.layerGroup);
      marker.bindPopup(
        `<strong>#${s.sequence_no} ${escapeHtml(s.name)}</strong><br/>` +
        `<em>${roleLabel}</em>` +
        (s.name_kn ? `<br/>${escapeHtml(s.name_kn)}` : "") +
        `<br/>Facilities: ${escapeHtml(s.facilities)}`
      );
      marker.on("click", () => selectRouteStop(s.stop_id));
      appState.routeMarkers[s.stop_id] = { marker, stop: s };
    });

    if (latLngs.length >= 2) {
      await drawRoadPolyline(mapObj, route.id, latLngs, "#0b2545");
    } else if (latLngs.length === 1) {
      mapObj.map.setView(latLngs[0], 15);
    }

    if (stops.length) {
      const pickId =
        appState.pendingSelectStopId && stops.some((s) => s.stop_id === appState.pendingSelectStopId)
          ? appState.pendingSelectStopId
          : stops[0].stop_id;
      appState.pendingSelectStopId = null;
      await selectRouteStop(pickId);
    }
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function selectRouteStop(stopId) {
  appState.selectedStopId = stopId;
  document.querySelectorAll("#route-stops-list .stop-item").forEach((el) => {
    el.classList.toggle("selected", Number(el.dataset.stopId) === Number(stopId));
  });

  const entry = appState.routeMarkers[stopId];
  const titleEl = document.getElementById("selected-stop-title");
  const facEl = document.getElementById("selected-stop-facilities");
  const wrapEl = document.getElementById("timings-table-wrap");
  const clockEl = document.getElementById("timings-clock");

  if (entry) {
    titleEl.textContent = entry.stop.name;
    facEl.innerHTML = `${verificationBadge(entry.stop.verification_status)} Facilities: ${escapeHtml(entry.stop.facilities)}`;
    entry.marker.openPopup();
  }

  try {
    const data = await apiRequest(`/api/timings?stop_id=${stopId}&route_id=${appState.activeRouteId}`);
    clockEl.textContent = `IST: ${data.current_time}`;
    const timings = data.timings || [];
    if (!timings.length) {
      wrapEl.innerHTML = '<div class="status-box warning" style="margin:0;">Data not yet verified — no stop-level schedule timings recorded yet.</div>';
      return;
    }
    wrapEl.innerHTML = `
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>Route</th><th>Arrival</th><th>Departure</th><th>Status</th></tr></thead>
          <tbody>
            ${timings
              .map(
                (t) => `
              <tr>
                <td>Route ${escapeHtml(t.route_number)}</td>
                <td>${escapeHtml(t.arrival_time)}</td>
                <td><strong>${escapeHtml(t.departure_time)}</strong></td>
                <td><span class="badge ${t.is_upcoming ? "badge-upcoming" : "badge-passed"}">${t.is_upcoming ? "Upcoming" : "Earlier"}</span></td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`;
  } catch (err) {
    wrapEl.innerHTML = `<div class="status-box error">${escapeHtml(err.message)}</div>`;
  }
}

// ---------------------------------------------------------------------------
// View 5: Journey Planner
// ---------------------------------------------------------------------------

async function initSuggestPage() {
  const stops = await refreshAllStops();
  const opts = '<option value="">-- Select Bus Stop --</option>' +
    stops.map((s) => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join("");
  const fromSel = document.getElementById("suggest-from");
  const toSel = document.getElementById("suggest-to");
  const prevF = fromSel.value;
  const prevT = toSel.value;
  fromSel.innerHTML = opts;
  toSel.innerHTML = opts;
  if (prevF) fromSel.value = prevF;
  if (prevT) toSel.value = prevT;
}

function autoPickNearestBoarding() {
  setStatusBox("suggest-error", "Detecting nearest Mysuru stop...", "info");
  if (!navigator.geolocation) {
    setStatusBox("suggest-error", "Geolocation unsupported. Please choose manually.", "warning");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      try {
        const data = await apiRequest(`/api/stops/nearby?lat=${pos.coords.latitude}&lon=${pos.coords.longitude}&limit=1`);
        const nearest = (data.stops || [])[0];
        if (!nearest) return;
        document.getElementById("suggest-from").value = String(nearest.id);
        setStatusBox("suggest-error", `Starting stop set to: ${nearest.name} (${nearest.distance_km.toFixed(2)} km away).`, "success");
      } catch (err) {
        setStatusBox("suggest-error", err.message, "error");
      }
    },
    () => setStatusBox("suggest-error", "Location permission denied. Please choose manually.", "warning"),
    { enableHighAccuracy: true, timeout: 10000 }
  );
}

function swapSuggestStops() {
  const f = document.getElementById("suggest-from");
  const t = document.getElementById("suggest-to");
  const tmp = f.value;
  f.value = t.value;
  t.value = tmp;
}

async function handleSuggestSubmit(event) {
  event.preventDefault();
  const fromId = document.getElementById("suggest-from").value;
  const toId = document.getElementById("suggest-to").value;
  const resultsEl = document.getElementById("suggest-results");

  if (!fromId || !toId) {
    resultsEl.classList.add("hidden");
    setStatusBox("suggest-error", "Please choose both starting stop and destination stop.", "error");
    return;
  }
  if (fromId === toId) {
    resultsEl.classList.add("hidden");
    setStatusBox("suggest-error", "Starting stop and destination cannot be the same.", "error");
    return;
  }

  try {
    const data = await apiRequest(`/api/suggest?from=${fromId}&to=${toId}`);
    if (!data.found) {
      resultsEl.classList.add("hidden");
      setStatusBox("suggest-error", `${data.message}. ${data.detail || ""}`, "warning");
      return;
    }

    setStatusBox("suggest-error", "");
    resultsEl.classList.remove("hidden");

    const distTxt = data.distance_km !== null ? `${data.distance_km.toFixed(2)} km` : "Data not yet verified";
    const durTxt = data.travel_time_minutes !== null ? `~${data.travel_time_minutes} min` : "Data not yet verified";
    const altTxt = (data.alternatives || []).map((a) => `Route ${a.route_number}`).join(", ");

    document.getElementById("suggest-stats").innerHTML = `
      <div class="stat-card"><div class="stat-label">Recommended Route</div><div class="stat-value">Route ${escapeHtml(data.route.route_number)} (${escapeHtml(data.route.direction)})</div>${altTxt ? `<div class="muted" style="font-size:0.78rem;">Also: ${escapeHtml(altTxt)}</div>` : ""}</div>
      <div class="stat-card"><div class="stat-label">Distance</div><div class="stat-value">${distTxt}</div></div>
      <div class="stat-card"><div class="stat-label">Est. Duration</div><div class="stat-value">${durTxt}</div><div class="muted" style="font-size:0.78rem;">${escapeHtml(data.travel_time_source)}</div></div>
      <div class="stat-card"><div class="stat-label">Intermediate Stops</div><div class="stat-value">${data.intermediate_stops.length}</div></div>
    `;

    const deps = data.next_departures || [];
    const depHtml = deps.length
      ? deps.map((d) => `<span class="chip">${escapeHtml(d.departure_time)}</span>`).join("")
      : '<span class="badge badge-needs_verification">Scheduled departures: Data not yet verified</span>';

    const stops = data.stops || [];
    document.getElementById("suggest-journey-details").innerHTML = `
      <p style="margin-top:0;"><strong>Boarding:</strong> ${escapeHtml(data.from_stop.name)} &rarr; <strong>Destination:</strong> ${escapeHtml(data.to_stop.name)}</p>
      <div class="departures-chips">${depHtml}</div>
      <ol class="ordered-stops">
        ${stops
          .map((s, idx) => {
            const role = idx === 0 ? "Boarding" : idx === stops.length - 1 ? "Destination" : "Via";
            return `
            <li class="stop-item" style="cursor:default;">
              <div class="stop-item-head">
                <span><span class="seq-pill">${s.sequence_no}</span>${escapeHtml(s.name)}</span>
                <span class="badge">${role}</span>
              </div>
            </li>`;
          })
          .join("")}
      </ol>`;

    const mapObj = ensureMap("suggest", "suggest-map");
    const pts = [];
    stops.forEach((s, idx) => {
      if (s.latitude === null || s.longitude === null) return;
      pts.push([s.latitude, s.longitude]);
      const role = idx === 0 ? "start" : idx === stops.length - 1 ? "end" : "mid";
      const label = role === "start" ? "Boarding Stop" : role === "end" ? "Destination" : "Intermediate Stop";
      L.marker([s.latitude, s.longitude], { icon: createNumberedStopIcon(s.sequence_no, role) })
        .addTo(mapObj.layerGroup)
        .bindPopup(`<strong>#${s.sequence_no} ${escapeHtml(s.name)}</strong><br/><em>${label}</em>`);
    });
    if (pts.length >= 2) {
      const isFullRoute = data.route && data.route.route_number === "201" && stops.length >= 7;
      await drawRoadPolyline(mapObj, isFullRoute ? data.route.id : null, pts, "#0b2545");
    }
  } catch (err) {
    resultsEl.classList.add("hidden");
    setStatusBox("suggest-error", err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// View 6: Nearby Bus Stops
// ---------------------------------------------------------------------------

async function showNearbyFallback(reason) {
  setStatusBox("nearby-status", reason, "warning");
  document.getElementById("nearby-fallback").classList.remove("hidden");
  const stops = await refreshAllStops();
  const sel = document.getElementById("manual-stop-select");
  sel.innerHTML = '<option value="">-- Choose a Mysuru Bus Stop --</option>' +
    stops.map((s) => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join("");

  const mapObj = ensureMap("nearby", "nearby-map");
  const pts = [];
  stops.forEach((s) => {
    if (s.latitude === null || s.longitude === null) return;
    pts.push([s.latitude, s.longitude]);
    L.marker([s.latitude, s.longitude]).addTo(mapObj.layerGroup)
      .bindPopup(`<strong>${escapeHtml(s.name)}</strong><br/>${escapeHtml(s.facilities)}`);
  });
  if (pts.length) mapObj.map.fitBounds(pts, { padding: [24, 24] });
}

async function handleManualStopSelect() {
  const stopId = Number(document.getElementById("manual-stop-select").value);
  const stop = appState.stops.find((s) => s.id === stopId);
  const listEl = document.getElementById("nearby-list");
  if (!stop) return;
  listEl.innerHTML = `
    <div class="nearby-card">
      <div class="nearby-card-top">
        <strong>${escapeHtml(stop.name)}</strong>
        ${verificationBadge(stop.verification_status)}
      </div>
      <p class="muted">${stop.latitude !== null ? `${stop.latitude.toFixed(5)}, ${stop.longitude.toFixed(5)}` : "Coordinates unverified"}</p>
      <p><strong>Facilities:</strong> ${escapeHtml(stop.facilities)}</p>
    </div>`;
  if (stop.latitude !== null && stop.longitude !== null) {
    const mapObj = ensureMap("nearby", "nearby-map");
    L.marker([stop.latitude, stop.longitude]).addTo(mapObj.layerGroup)
      .bindPopup(`<strong>${escapeHtml(stop.name)}</strong>`).openPopup();
    mapObj.map.setView([stop.latitude, stop.longitude], 15);
  }
}

function loadNearbyStops() {
  document.getElementById("nearby-fallback").classList.add("hidden");
  setStatusBox("nearby-status", "Requesting location permission...", "info");
  ensureMap("nearby", "nearby-map");

  if (!navigator.geolocation) {
    showNearbyFallback("Browser geolocation is unavailable. Use manual stop selection below.");
    return;
  }

  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const lat = pos.coords.latitude;
      const lon = pos.coords.longitude;
      appState.userLat = lat;
      appState.userLon = lon;
      try {
        const data = await apiRequest(`/api/stops/nearby?lat=${lat}&lon=${lon}&limit=6`);
        const stops = data.stops || [];
        setStatusBox("nearby-status", `Showing ${stops.length} nearest stops to (${lat.toFixed(4)}, ${lon.toFixed(4)}).`, "success");

        document.getElementById("nearby-list").innerHTML = stops
          .map(
            (s, i) => `
            <div class="nearby-card">
              <div class="nearby-card-top">
                <strong>#${i + 1} ${escapeHtml(s.name)}</strong>
                <span class="distance-badge">${s.distance_km.toFixed(2)} km</span>
              </div>
              <p class="muted" style="margin:4px 0;"><strong>Facilities:</strong> ${escapeHtml(s.facilities)}</p>
              <div>${(s.routes || []).map((r) => `<button type="button" class="btn btn-sm btn-ghost" style="margin:3px 4px 0 0;" onclick="openRouteAtStop(${r.route_id}, ${s.id})">Route ${escapeHtml(r.route_number)} (${escapeHtml(r.direction)})</button>`).join("") || '<span class="muted">No route assigned</span>'}</div>
            </div>`
          )
          .join("");

        const mapObj = ensureMap("nearby", "nearby-map");
        const pts = [[lat, lon]];
        L.circleMarker([lat, lon], { radius: 8, color: "#1d4ed8", fillColor: "#3b82f6", fillOpacity: 0.9 })
          .addTo(mapObj.layerGroup)
          .bindPopup("<strong>Your Location</strong>").openPopup();
        stops.forEach((s) => {
          pts.push([s.latitude, s.longitude]);
          L.marker([s.latitude, s.longitude]).addTo(mapObj.layerGroup)
            .bindPopup(`<strong>${escapeHtml(s.name)}</strong><br/>${s.distance_km.toFixed(2)} km away`);
        });
        mapObj.map.fitBounds(pts, { padding: [30, 30] });
      } catch (err) {
        setStatusBox("nearby-status", err.message, "error");
      }
    },
    () => showNearbyFallback("Location permission denied or unavailable. Please choose a stop manually below."),
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
  );
}

function openRouteAtStop(routeId, stopId) {
  appState.activeRouteId = Number(routeId);
  appState.pendingSelectStopId = Number(stopId);
  navigateTo("routes");
}

async function submitPassengerRouteInfo(event) {
  event.preventDefault();
  const payload = {
    route_number: document.getElementById("sub-route").value,
    submission_type: document.getElementById("sub-type").value,
    submitter_name: document.getElementById("sub-name").value.trim(),
    submitter_contact: document.getElementById("sub-contact").value.trim(),
    stop_name: document.getElementById("sub-stop").value.trim(),
    details: document.getElementById("sub-details").value.trim(),
  };
  try {
    const res = await apiRequest("/api/route-submissions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    document.getElementById("passenger-submission-form").reset();
    setStatusBox("sub-feedback", res.message, "success");
  } catch (err) {
    setStatusBox("sub-feedback", err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Passenger Login & Registration (strictly separate from Admin Login)
// ---------------------------------------------------------------------------
appState.currentUser = null;

function switchUserAuthTab(tab) {
  const isReg = tab === "register";
  const loginTab = document.getElementById("auth-tab-login");
  const regTab = document.getElementById("auth-tab-register");
  const loginForm = document.getElementById("user-login-form");
  const regForm = document.getElementById("user-register-form");
  if (loginTab) loginTab.classList.toggle("active", !isReg);
  if (regTab) regTab.classList.toggle("active", isReg);
  if (loginForm) loginForm.classList.toggle("hidden", isReg);
  if (regForm) regForm.classList.toggle("hidden", !isReg);
  setStatusBox("user-login-error", "");
  setStatusBox("user-register-error", "");
}

function updateUserNavButton(user) {
  const btn = document.getElementById("nav-user-btn");
  if (!btn) return;
  if (user && user.name) {
    const shortName = user.name.split(" ")[0];
    btn.textContent = shortName;
    btn.title = `Signed in as ${user.email}`;
  } else {
    btn.textContent = (typeof t === "function" ? t("navLogin") : "Login") || "Login";
    btn.title = "Passenger Login / Register";
  }
}

async function checkUserSession() {
  try {
    const res = await apiRequest("/api/auth/me");
    appState.currentUser = res.authenticated ? res.user : null;
    updateUserNavButton(appState.currentUser);
    return appState.currentUser;
  } catch (_e) {
    appState.currentUser = null;
    updateUserNavButton(null);
    return null;
  }
}

async function initUserAuthView() {
  const user = await checkUserSession();
  const authCard = document.getElementById("user-auth-card");
  const accCard = document.getElementById("user-account-card");
  if (!authCard || !accCard) return;
  if (user) {
    authCard.classList.add("hidden");
    accCard.classList.remove("hidden");
    document.getElementById("user-acc-name").textContent = user.name;
    document.getElementById("user-acc-email").textContent = user.email;
    document.getElementById("user-acc-lang").value = user.preferred_language || "en";
    setStatusBox("user-acc-feedback", "");
  } else {
    authCard.classList.remove("hidden");
    accCard.classList.add("hidden");
    switchUserAuthTab(window.MT_INITIAL_AUTH_TAB || "login");
  }
}

async function handleUserLogin(event) {
  event.preventDefault();
  setStatusBox("user-login-error", "");
  const email = document.getElementById("user-login-email").value.trim();
  const password = document.getElementById("user-login-password").value;
  if (!email || !password) {
    setStatusBox("user-login-error", "Please enter your email and password.", "error");
    return;
  }
  try {
    const res = await apiRequest("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    document.getElementById("user-login-password").value = "";
    appState.currentUser = res.user;
    updateUserNavButton(res.user);
    if (res.user && res.user.preferred_language && typeof setLanguage === "function") {
      setLanguage(res.user.preferred_language);
    }
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", res.redirect_url || "/");
    }
    navigateTo("home");
    showBanner(`Welcome back, ${res.user.name}!`, "success");
  } catch (err) {
    setStatusBox("user-login-error", err.message, "error");
  }
}

async function handleUserRegister(event) {
  event.preventDefault();
  setStatusBox("user-register-error", "");
  const name = document.getElementById("user-reg-name").value.trim();
  const email = document.getElementById("user-reg-email").value.trim();
  const password = document.getElementById("user-reg-password").value;
  const confirm = document.getElementById("user-reg-confirm").value;
  const preferred_language = document.getElementById("user-reg-lang").value;
  if (!name || !email || !password) {
    setStatusBox("user-register-error", "Please fill in all required fields.", "error");
    return;
  }
  if (password !== confirm) {
    setStatusBox("user-register-error", "Passwords do not match.", "error");
    return;
  }
  try {
    const res = await apiRequest("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ name, email, password, preferred_language }),
    });
    document.getElementById("user-register-form").reset();
    appState.currentUser = res.user;
    updateUserNavButton(res.user);
    if (typeof setLanguage === "function") setLanguage(preferred_language);
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", res.redirect_url || "/");
    }
    navigateTo("home");
    showBanner(`Welcome to Mysuru Transit, ${res.user.name}!`, "success");
  } catch (err) {
    setStatusBox("user-register-error", err.message, "error");
  }
}

async function saveUserPreferences() {
  const lang = document.getElementById("user-acc-lang").value;
  try {
    await apiRequest("/api/auth/preferences", {
      method: "PUT",
      body: JSON.stringify({ preferred_language: lang }),
    });
    if (typeof setLanguage === "function") setLanguage(lang);
    if (appState.currentUser) appState.currentUser.preferred_language = lang;
    updateUserNavButton(appState.currentUser);
    setStatusBox("user-acc-feedback", "Language preference saved.", "success");
  } catch (err) {
    setStatusBox("user-acc-feedback", err.message, "error");
  }
}

async function handleUserLogout() {
  try {
    await apiRequest("/api/auth/logout", { method: "POST" });
  } catch (_e) {}
  appState.currentUser = null;
  updateUserNavButton(null);
  if (window.history && window.history.replaceState) {
    window.history.replaceState(null, "", "/login");
  }
  await initUserAuthView();
  showBanner("You have signed out.", "info");
}

// Initialize on load
document.addEventListener("DOMContentLoaded", () => {
  if (typeof setLanguage === "function") setLanguage(getCurrentLanguage());
  if (typeof loadGoogleMapsSdk === "function") loadGoogleMapsSdk();
  checkUserSession();
  const initialView = window.MT_INITIAL_VIEW || "home";
  if (initialView && initialView !== "home" && typeof navigateTo === "function") {
    navigateTo(initialView);
  }
  loadHomeSummary();
});
