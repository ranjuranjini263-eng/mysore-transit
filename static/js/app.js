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
    route: null,
    suggest: null,
    nearby: null,
    adminPreview: null,
  },
  routeMarkers: {},
  activeRouteId: null,
  activeRouteNumber: null,
  pendingSelectStopId: null,
  selectedStopId: null,
  timetableRouteId: null,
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

function verificationBadge(_status) {
  return "";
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

  if (viewName === "home") {
    loadHomeSummary();
  } else if (viewName === "assistant") {
    ensureMap("assistant", "assistant-map");
  } else if (viewName === "timetable") {
    initTimetablePage();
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
    const schedEl = document.getElementById("stat-sched-count");
    const ttText = document.getElementById("home-timetable-text");
    const tt = info.timetable || {};
    if (schedEl) schedEl.textContent = tt.total_trips ?? 0;
    if (ttText) {
      ttText.textContent = tt.total_trips > 0
        ? `Daily scheduled timetables active (${tt.total_trips} trips across ${tt.routes_with_timetables} routes, 7:00 AM – 9:00 PM).`
        : "Daily scheduled timetables available across all 5 Mysuru routes.";
    }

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
          <div class="muted" style="font-size:0.78rem;">${r.route_number === "201" ? `${escapeHtml(r.start_point)} &harr; ${escapeHtml(r.destination)}` : "Mysuru City"}</div>
        </button>`
      )
      .join("");
  } catch (err) {
    const ttText = document.getElementById("home-timetable-text");
    if (ttText) ttText.textContent = err.message;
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

function renderTimetableCardHtml(card) {
  if (!card) return "";
  const upcoming = card.upcoming || [];
  const rows = upcoming
    .map(
      (u) => `
      <div class="trk-card-meta-row">
        <span><strong>Route ${escapeHtml(u.route_number || "")}</strong> ${u.trip_label ? `(${escapeHtml(u.trip_label)})` : ""}</span>
        <span>${escapeHtml(u.departure_time_ampm || u.departure_time || u.arrival_time_ampm || u.arrival_time)}${u.waiting_time_min !== undefined && u.waiting_time_min !== null ? ` • wait ${u.waiting_time_min} min` : ""} • ${escapeHtml(u.operating_days || "Daily")}</span>
      </div>`
    )
    .join("");
  return `
    <div class="trk-card">
      <div class="trk-card-header">
        <strong>${escapeHtml(card.title || "Scheduled Timetable")}</strong>
        <span class="badge badge-partially_verified">SCHEDULED</span>
      </div>
      ${rows || '<div class="muted" style="font-size:0.84rem;">No upcoming published departures found.</div>'}
      <div class="trk-card-actions" style="margin-top:8px;">
        <button type="button" class="btn btn-sm btn-primary" onclick="openTimetableForRoute(${card.route_id || "null"})">Open Full Timetable &amp; ETA</button>
      </div>
    </div>`;
}

function renderEtaCardHtml(eta) {
  if (!eta || !eta.next_bus) return "";
  const nb = eta.next_bus;
  return `
    <div class="trk-card">
      <div class="trk-card-header">
        <strong>Route ${escapeHtml(eta.route.route_number)} &bull; ${escapeHtml(nb.bus_number)}</strong>
        <span class="badge badge-partially_verified">Scheduled ETA</span>
      </div>
      <div class="trk-card-grid">
        <div><small>Board (${escapeHtml(eta.boarding_stop.name)})</small><strong>${escapeHtml(nb.boarding_departure_ampm || nb.boarding_departure)}</strong></div>
        <div><small>Wait Time</small><strong>${nb.waiting_time_min} min</strong></div>
        <div><small>Arrive (${escapeHtml(eta.destination_stop.name)})</small><strong>${escapeHtml(nb.destination_arrival_ampm || nb.destination_arrival)}</strong></div>
        <div><small>Journey Duration</small><strong>${nb.journey_duration_min} min</strong></div>
      </div>
      <div class="trk-card-actions" style="margin-top:8px;">
        <button type="button" class="btn btn-sm btn-primary" onclick="openTimetableForRoute(${eta.route.id})">View All Trips</button>
      </div>
    </div>`;
}

function openTimetableForRoute(routeId) {
  if (routeId) appState.timetableRouteId = Number(routeId);
  navigateTo("timetable");
}

function appendChatMessage(sender, text, meta = "", extraHtml = "") {
  const wrap = document.getElementById("assistant-messages");
  const div = document.createElement("div");
  div.className = `chat-msg ${sender}`;
  const listenBtn = sender === "bot"
    ? `<button type="button" class="listen-chip" onclick="speakText(this.closest('.chat-msg').querySelector('.msg-body').textContent)" title="Listen">🔊 Listen</button>`
    : "";
  div.innerHTML =
    (meta || listenBtn
      ? `<div class="msg-meta" style="display:flex;justify-content:space-between;align-items:center;gap:8px;"><span>${escapeHtml(meta)}</span>${listenBtn}</div>`
      : "") +
    `<div class="msg-body">${escapeHtml(text)}</div>` +
    (extraHtml || "");
  wrap.appendChild(div);
  wrap.scrollTop = wrap.scrollHeight;
  if (sender === "bot" && voiceState.autoSpeak) {
    speakText(text);
  }
}

// ---------------------------------------------------------------------------
// Voice Input (Speech-to-Text) & Voice Readout (Text-to-Speech)
// ---------------------------------------------------------------------------
const voiceState = {
  recognition: null,
  listening: false,
  autoSpeak: false,
};

function setVoiceStatus(msg) {
  const el = document.getElementById("assistant-voice-status");
  if (el) el.textContent = msg || "";
}

function toggleVoiceReadout() {
  voiceState.autoSpeak = !voiceState.autoSpeak;
  const btn = document.getElementById("assistant-tts-toggle");
  if (btn) {
    btn.textContent = voiceState.autoSpeak ? "🔊 Voice On" : "🔊 Voice Off";
    btn.classList.toggle("active", voiceState.autoSpeak);
  }
  if (!voiceState.autoSpeak && "speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}

function speakText(rawText) {
  if (!("speechSynthesis" in window) || !rawText) return;
  try {
    window.speechSynthesis.cancel();
    const cleaned = String(rawText)
      .replace(/[•→↔|[\]]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    const utter = new SpeechSynthesisUtterance(cleaned);
    const isKn = /[\u0c80-\u0cff]/.test(cleaned) || getCurrentLanguage() === "kn";
    utter.lang = isKn ? "kn-IN" : "en-IN";
    utter.rate = 1.0;
    const voices = window.speechSynthesis.getVoices() || [];
    const match = voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(isKn ? "kn" : "en-in"))
      || voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(isKn ? "kn" : "en"));
    if (match) utter.voice = match;
    window.speechSynthesis.speak(utter);
  } catch (_e) {}
}

function toggleVoiceInput() {
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  const btn = document.getElementById("assistant-voice-btn");
  if (!SpeechRec) {
    setVoiceStatus("Voice input is not supported in this browser. Please use Chrome or Edge.");
    return;
  }
  if (voiceState.listening && voiceState.recognition) {
    voiceState.recognition.stop();
    return;
  }
  const rec = new SpeechRec();
  rec.lang = getCurrentLanguage() === "kn" ? "kn-IN" : "en-IN";
  rec.interimResults = true;
  rec.maxAlternatives = 1;
  rec.continuous = false;
  voiceState.recognition = rec;

  let finalTranscript = "";
  rec.onstart = () => {
    voiceState.listening = true;
    if (btn) {
      btn.textContent = "⏹ Listening...";
      btn.classList.add("listening");
    }
    setVoiceStatus(getCurrentLanguage() === "kn" ? "ಕೇಳುತ್ತಿದ್ದೇನೆ... ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಹೇಳಿ." : "Listening... speak your bus question now.");
  };
  rec.onresult = (event) => {
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const txt = event.results[i][0].transcript;
      if (event.results[i].isFinal) finalTranscript += txt + " ";
      else interim += txt;
    }
    const input = document.getElementById("assistant-input");
    if (input) input.value = (finalTranscript || interim).trim();
  };
  rec.onerror = (event) => {
    const code = event.error || "error";
    if (code === "not-allowed") setVoiceStatus("Microphone permission denied. Allow microphone access in browser settings.");
    else if (code === "no-speech") setVoiceStatus("No speech detected. Tap Speak and try again.");
    else setVoiceStatus("Voice error: " + code);
  };
  rec.onend = () => {
    voiceState.listening = false;
    if (btn) {
      btn.textContent = "🎤 Speak";
      btn.classList.remove("listening");
    }
    const q = finalTranscript.trim();
    if (q) {
      setVoiceStatus("Heard: \"" + q + "\"");
      sendAssistantQuery(q);
      const input = document.getElementById("assistant-input");
      if (input) input.value = "";
    }
  };
  try {
    rec.start();
  } catch (err) {
    setVoiceStatus("Could not start microphone: " + err.message);
  }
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
    const cardHtml = res.eta_card
      ? renderEtaCardHtml(res.eta_card)
      : (res.timetable_card ? renderTimetableCardHtml(res.timetable_card) : "");
    appendChatMessage("bot", res.reply, meta, cardHtml);

    const mapStops = res.map_stops || [];
    const cap = document.getElementById("assistant-map-caption");
    const mapObj = ensureMap("assistant", "assistant-map");
    if (mapObj && mapStops.length) {
      const pts = [];
      mapStops.forEach((s, idx) => {
        if (s.latitude === null || s.longitude === null) return;
        const pt = [s.latitude, s.longitude];
        pts.push(pt);
        const role = idx === 0 ? "start" : idx === mapStops.length - 1 && mapStops.length > 1 ? "end" : "mid";
        L.marker(pt, { icon: createNumberedStopIcon(s.sequence_no || idx + 1, role) })
          .addTo(mapObj.layerGroup)
          .bindPopup(`<strong>#${idx + 1} ${escapeHtml(s.name)}</strong>${s.facilities ? "<br/>" + escapeHtml(s.facilities) : ""}`);
      });
      if (pts.length >= 2) {
        const rid = res.route && res.route.id ? res.route.id : null;
        await drawRoadPolyline(mapObj, res.intent === "route_info" ? rid : null, pts, "#0b2545");
      } else if (pts.length === 1) {
        mapObj.map.setView(pts[0], 15);
      }
      if (cap) cap.textContent = `Showing ${pts.length} mapped stop(s) along the Mysuru route.`;
    } else if (cap) {
      cap.textContent = "Ask about a route, journey, or stop to display it on the map.";
    }
  } catch (err) {
    appendChatMessage("bot", err.message, "Error");
  }
}

// ---------------------------------------------------------------------------
// View 3: Bus Timetable & Scheduled ETA (Replaces Live GPS Tracking)
// ---------------------------------------------------------------------------

async function initTimetablePage() {
  try {
    const routes = await refreshAllRoutes();
    const sel = document.getElementById("tt-eta-route");
    if (!sel) return;
    sel.innerHTML = routes
      .map(
        (r) => `<option value="${r.id}">Route ${escapeHtml(r.route_number)} (${escapeHtml(r.direction)}) — ${escapeHtml(r.start_point)} → ${escapeHtml(r.destination)}</option>`
      )
      .join("");

    // Default to requested route or Route 303 (which has full sample timetable data)
    let chosenId = appState.timetableRouteId;
    if (!chosenId || !routes.some((r) => Number(r.id) === Number(chosenId))) {
      const r303 = routes.find((r) => r.route_number === "303" && r.direction === "Outbound");
      chosenId = r303 ? r303.id : (routes[0] ? routes[0].id : null);
    }
    if (chosenId) {
      sel.value = String(chosenId);
      await onTimetableRouteChange(chosenId);
    }
  } catch (err) {
    const resEl = document.getElementById("tt-eta-result");
    if (resEl) resEl.innerHTML = `<div class="status-box error">${escapeHtml(err.message)}</div>`;
  }
}

async function onTimetableRouteChange(routeId) {
  appState.timetableRouteId = Number(routeId);
  const fromSel = document.getElementById("tt-eta-from");
  const toSel = document.getElementById("tt-eta-to");
  if (!routeId || !fromSel || !toSel) return;
  try {
    const detail = await apiRequest(`/api/routes/${routeId}`);
    const stops = detail.stops || [];
    const opts = stops
      .map((s) => `<option value="${s.stop_id}">${s.sequence_no}. ${escapeHtml(s.name)}</option>`)
      .join("");
    fromSel.innerHTML = opts;
    toSel.innerHTML = opts;
    if (stops.length >= 2) {
      fromSel.value = String(stops[0].stop_id);
      toSel.value = String(stops[stops.length - 1].stop_id);
    }
    document.getElementById("tt-eta-result").innerHTML = "";
    await loadFullRouteTimetable();
  } catch (err) {
    document.getElementById("tt-full-container").innerHTML = `<div class="status-box error">${escapeHtml(err.message)}</div>`;
  }
}

function resetTimetableTimeNow() {
  const input = document.getElementById("tt-eta-time");
  if (input) input.value = "";
}

async function calculateTimetableEta(event) {
  event.preventDefault();
  const routeId = document.getElementById("tt-eta-route").value;
  const fromId = document.getElementById("tt-eta-from").value;
  const toId = document.getElementById("tt-eta-to").value;
  const timeVal = document.getElementById("tt-eta-time").value;
  const dayVal = document.getElementById("tt-day-filter").value || "All";
  const out = document.getElementById("tt-eta-result");

  out.innerHTML = '<div class="status-box info">Calculating from database timetable...</div>';
  const qs = `route_id=${encodeURIComponent(routeId)}&from=${encodeURIComponent(fromId)}&to=${encodeURIComponent(toId)}&day=${encodeURIComponent(dayVal)}${timeVal ? `&time=${encodeURIComponent(timeVal)}` : ""}`;

  try {
    const data = await apiRequest(`/api/timetable/eta?${qs}`);
    if (!data.has_schedule) {
      out.innerHTML = `<div class="status-box warning"><strong>No published timetable found:</strong> ${escapeHtml(data.message)}</div>`;
      return;
    }
    const nb = data.next_bus;
    const sampleBadge = data.is_sample_schedule
      ? ' <span class="badge badge-needs_verification">Sample Data</span>'
      : '';
    const summaryHtml = nb
      ? `
        <div class="stats-grid" style="margin-bottom:12px;">
          <div class="stat-card"><span class="stat-label">Next Bus (SCHEDULED)</span><span class="stat-value">${escapeHtml(nb.boarding_departure_ampm || nb.boarding_departure)}</span></div>
          <div class="stat-card"><span class="stat-label">Waiting Time</span><span class="stat-value">${nb.waiting_time_min} min</span></div>
          <div class="stat-card"><span class="stat-label">Arrival at Destination</span><span class="stat-value">${escapeHtml(nb.destination_arrival_ampm || nb.destination_arrival)}</span></div>
          <div class="stat-card"><span class="stat-label">Journey Duration</span><span class="stat-value">${nb.journey_duration_min} min</span></div>
          <div class="stat-card"><span class="stat-label">Bus / Trip</span><span class="stat-value" style="font-size:0.95rem;">${escapeHtml(nb.bus_number)}<br/><small class="muted">${escapeHtml(nb.trip_label)}</small></span></div>
          <div class="stat-card"><span class="stat-label">Operating Days</span><span class="stat-value" style="font-size:0.95rem;">${escapeHtml(nb.operating_days)}</span></div>
        </div>`
      : `<div class="status-box warning">${escapeHtml(data.message)}</div>`;

    const timelineRows = (data.stop_timeline || [])
      .map(
        (st) => `
        <tr>
          <td>${st.sequence_no}</td>
          <td><strong>${escapeHtml(st.name)}</strong>${st.role === "boarding" ? ' <span class="badge badge-active">Boarding</span>' : st.role === "destination" ? ' <span class="badge badge-partially_verified">Destination</span>' : ' <span class="muted" style="font-size:0.78rem;">(Intermediate)</span>'}</td>
          <td>${escapeHtml(st.arrival_time_ampm || st.arrival_time)}</td>
          <td><strong>${escapeHtml(st.departure_time_ampm || st.departure_time)}</strong></td>
        </tr>`
      )
      .join("");
    const timelineHtml = timelineRows
      ? `<h4 style="margin:14px 0 6px;color:var(--navy);">Complete Stop-by-Stop Schedule (${nb ? escapeHtml(nb.trip_label) : "First Trip"} — ${data.intermediate_stops_count} intermediate stop(s))</h4><div class="table-scroll" style="margin-bottom:14px;"><table class="data-table"><thead><tr><th>#</th><th>Bus Stop</th><th>Scheduled Arrival</th><th>Scheduled Departure</th></tr></thead><tbody>${timelineRows}</tbody></table></div>`
      : "";

    const tripRows = (data.trips || [])
      .map(
        (t) => `
        <tr class="${t.is_upcoming ? "row-upcoming" : "row-passed"}">
          <td><strong>${escapeHtml(t.trip_label)}</strong><br/><small class="muted">${escapeHtml(t.bus_number)}</small></td>
          <td>${escapeHtml(t.boarding_arrival_ampm || t.boarding_arrival)} / <strong>${escapeHtml(t.boarding_departure_ampm || t.boarding_departure)}</strong></td>
          <td><strong>${escapeHtml(t.destination_arrival_ampm || t.destination_arrival)}</strong></td>
          <td>${t.journey_duration_min} min</td>
          <td>${t.is_upcoming ? `${t.waiting_time_min} min` : '<span class="muted">Departed</span>'}</td>
          <td>${escapeHtml(t.operating_days)}</td>
          <td>${t.is_upcoming ? '<span class="badge badge-active">Upcoming</span>' : '<span class="badge badge-unavailable">Earlier</span>'}</td>
        </tr>`
      )
      .join("");

    out.innerHTML =
      `<div class="status-box success" style="margin-bottom:12px;"><strong>${escapeHtml(data.schedule_type)}</strong>${sampleBadge} &bull; ${escapeHtml(data.boarding_stop.name)} &rarr; ${escapeHtml(data.destination_stop.name)}${data.distance_km !== null ? ` (${data.distance_km.toFixed(2)} km)` : ""} &bull; Checked at ${escapeHtml(data.query_time_ampm || data.query_time)} IST</div>` +
      summaryHtml +
      timelineHtml +
      `<h4 style="margin:10px 0 6px;color:var(--navy);">All Scheduled Trips (${data.trips.length})</h4>` +
      `<div class="table-scroll"><table class="data-table"><thead><tr><th>Trip / Bus</th><th>Board Arr/Dep</th><th>Dest Arr</th><th>Duration</th><th>Wait</th><th>Days</th><th>Status</th></tr></thead><tbody>${tripRows}</tbody></table></div>`;
  } catch (err) {
    out.innerHTML = `<div class="status-box error">${escapeHtml(err.message)}</div>`;
  }
}

async function loadFullRouteTimetable() {
  const routeId = document.getElementById("tt-eta-route").value;
  const dayVal = document.getElementById("tt-day-filter").value || "All";
  const heading = document.getElementById("tt-full-heading");
  const meta = document.getElementById("tt-full-meta");
  const chips = document.getElementById("tt-buses-chips");
  const container = document.getElementById("tt-full-container");
  const clockBadge = document.getElementById("tt-clock-badge");
  if (!routeId || !container) return;

  try {
    const data = await apiRequest(`/api/timetable/${encodeURIComponent(routeId)}?day=${encodeURIComponent(dayVal)}`);
    heading.textContent = `Route ${data.route.route_number} (${data.route.direction}) — Stop Timetable`;
    const sampleNote = data.is_sample_schedule ? " • Sample Schedule Data" : "";
    meta.textContent = `${data.route.start_point} → ${data.route.destination} • First: ${data.first_service_ampm} | Last: ${data.last_service_ampm} | Every ${data.service_interval_min} min | ${data.operating_days} • ${data.trip_count} trip(s)${sampleNote}`;
    if (clockBadge) clockBadge.textContent = `SCHEDULED • ${data.current_day} ${data.current_time_ampm || data.current_time} IST`;

    chips.innerHTML =
      `<div class="stats-grid" style="margin-bottom:10px;">` +
      `<div class="stat-card"><span class="stat-label">First Service</span><span class="stat-value">${escapeHtml(data.first_service_ampm)}</span></div>` +
      `<div class="stat-card"><span class="stat-label">Last Service</span><span class="stat-value">${escapeHtml(data.last_service_ampm)}</span></div>` +
      `<div class="stat-card"><span class="stat-label">Service Interval</span><span class="stat-value">Every ${data.service_interval_min} min</span></div>` +
      `<div class="stat-card"><span class="stat-label">Operating Days</span><span class="stat-value">${escapeHtml(data.operating_days)}</span></div>` +
      `</div>` +
      (data.is_sample_schedule ? '<div class="status-box warning" style="margin-bottom:10px;"><strong>Sample Schedule Data:</strong> Demonstration timetable generated deterministically from stored Mysuru route distances (7:00 AM – 9:00 PM). Administrators can adjust intervals or replace with field-verified timings.</div>' : '') +
      ((data.buses || []).length
        ? `<span class="muted" style="font-size:0.84rem;margin-right:6px;">Assigned Buses:</span>` +
          data.buses.map((b) => `<span class="badge badge-partially_verified" style="margin-right:6px;">${escapeHtml(b.bus_number)} (${escapeHtml(b.vehicle_type || "City Bus")})</span>`).join("")
        : '<span class="muted" style="font-size:0.84rem;">No buses assigned to this route yet.</span>');

    if (!data.has_timetable) {
      container.innerHTML = '<div class="status-box warning" style="margin:0;">No published stop-level timetable entries have been added for this route and day filter yet. Administrators can add and publish schedules in the Bus Admin Dashboard.</div>';
      return;
    }

    container.innerHTML = data.trips
      .map((trip) => {
        const rows = trip.stops
          .map(
            (s) => `
            <tr class="${s.is_upcoming ? "row-upcoming" : "row-passed"}">
              <td>${s.sequence_no ?? "—"}</td>
              <td><strong>${escapeHtml(s.stop_name)}</strong>${s.stop_name_kn ? ` <small class="muted">${escapeHtml(s.stop_name_kn)}</small>` : ""}</td>
              <td>${escapeHtml(s.arrival_time_ampm || s.arrival_time)}</td>
              <td><strong>${escapeHtml(s.departure_time_ampm || s.departure_time)}</strong></td>
              <td>${s.is_upcoming ? '<span class="badge badge-active">Upcoming</span>' : '<span class="badge badge-unavailable">Passed</span>'}</td>
            </tr>`
          )
          .join("");
        return `
          <details class="card" style="margin-bottom:10px;padding:12px 14px;" ${trip.is_upcoming ? "open" : ""}>
            <summary style="cursor:pointer;font-weight:700;color:var(--navy);display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;">
              <span>${escapeHtml(trip.trip_label)} &bull; ${escapeHtml(trip.bus_number)} (${escapeHtml(trip.start_time_ampm || trip.start_time)} &rarr; ${escapeHtml(trip.end_time_ampm || trip.end_time)})</span>
              <span class="muted" style="font-weight:600;font-size:0.82rem;">${trip.duration_min !== null ? `${trip.duration_min} min • ` : ""}${escapeHtml(trip.operating_days)} • SCHEDULED</span>
            </summary>
            <div class="table-scroll" style="margin-top:10px;">
              <table class="data-table">
                <thead><tr><th>#</th><th>Bus Stop</th><th>Arrival</th><th>Departure</th><th>Status</th></tr></thead>
                <tbody>${rows}</tbody>
              </table>
            </div>
          </details>`;
      })
      .join("");
  } catch (err) {
    container.innerHTML = `<div class="status-box error">${escapeHtml(err.message)}</div>`;
  }
}

function openTimetableForActiveRoute() {
  if (appState.activeRouteId) appState.timetableRouteId = Number(appState.activeRouteId);
  navigateTo("timetable");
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

    const distTxt = data.total_distance_km !== null ? `${data.total_distance_km.toFixed(2)} km` : "—";
    const durTxt = data.estimated_duration_minutes !== null ? `~${data.estimated_duration_minutes} min` : "—";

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
    setStatusBox(
      "route-verification-box",
      `<strong>Operating Hours:</strong> ${escapeHtml(route.operating_hours || "Data not yet available")}${route.source_note ? ` &bull; <strong>Route Info:</strong> ${escapeHtml(route.source_note)}` : ""}`,
      "info",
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
    facEl.textContent = `Facilities: ${entry.stop.facilities || "Not listed"}`;
    entry.marker.openPopup();
  }

  try {
    const data = await apiRequest(`/api/timings?stop_id=${stopId}&route_id=${appState.activeRouteId}`);
    clockEl.textContent = `IST: ${data.current_time}`;
    const timings = data.timings || [];
    if (!timings.length) {
      wrapEl.innerHTML = '<div class="status-box info" style="margin:0;">No stop-level schedule timings recorded yet for this stop.</div>';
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

    const distTxt = data.distance_km !== null ? `${data.distance_km.toFixed(2)} km` : "—";
    const durTxt = data.travel_time_minutes !== null ? `~${data.travel_time_minutes} min` : "—";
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
      : '<span class="muted" style="font-size:0.86rem;">Scheduled departures not listed for this route yet.</span>';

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
      </div>
      <p class="muted">${stop.latitude !== null ? `${stop.latitude.toFixed(5)}, ${stop.longitude.toFixed(5)}` : "Coordinates unavailable"}</p>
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
