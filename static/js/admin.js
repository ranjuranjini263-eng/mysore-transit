/* ============================================================================
   MYSURU TRANSIT — Administrator Dashboard (RBAC-Protected CRUD + Fleet/GPS)
   No administrator credentials are stored in frontend code.
   ============================================================================ */

const adminState = {
  stops: [],
  routes: [],
  routeStops: [],
  timings: [],
  buses: [],
};

async function initAdminView() {
  setStatusBox("admin-login-error", "");
  setStatusBox("admin-feedback", "");
  try {
    const status = await apiRequest("/api/admin/me");
    if (status.authenticated) {
      showAdminDashboard(status);
    } else {
      showAdminLogin();
    }
  } catch (err) {
    showAdminLogin();
    setStatusBox("admin-login-error", err.message, "error");
  }
}

function showAdminLogin() {
  document.getElementById("admin-login-card").classList.remove("hidden");
  document.getElementById("admin-dashboard").classList.add("hidden");
  document.getElementById("btn-admin-logout").classList.add("hidden");
  document.getElementById("admin-user-badge").classList.add("hidden");
}

async function showAdminDashboard(user, redirectUrl) {
  document.getElementById("admin-login-card").classList.add("hidden");
  document.getElementById("admin-dashboard").classList.remove("hidden");
  document.getElementById("btn-admin-logout").classList.remove("hidden");
  const badge = document.getElementById("admin-user-badge");
  badge.textContent = `${user.username} (${user.role || "admin"})`;
  badge.classList.remove("hidden");
  if (redirectUrl && window.history && window.history.replaceState) {
    window.history.replaceState(null, "", redirectUrl);
  }
  switchAdminTab("overview");
  await refreshAdminData();
}

async function handleAdminLogin(event) {
  event.preventDefault();
  const username = document.getElementById("admin-username").value.trim();
  const password = document.getElementById("admin-password").value;
  if (!username || !password) {
    setStatusBox("admin-login-error", "Please enter username and password.", "error");
    return;
  }
  try {
    const res = await apiRequest("/api/admin/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    document.getElementById("admin-password").value = "";
    setStatusBox("admin-login-error", "");
    await showAdminDashboard(res, res.redirect_url || "/admin/dashboard");
  } catch (err) {
    setStatusBox("admin-login-error", err.message, "error");
  }
}

async function handleAdminLogout() {
  try {
    await apiRequest("/api/admin/logout", { method: "POST" });
  } catch (_err) {
    // clear UI regardless
  }
  if (window.location.pathname === "/admin/dashboard" && window.history && window.history.replaceState) {
    window.history.replaceState(null, "", "/admin");
  }
  showAdminLogin();
}

function showAdminFeedback(message, type = "info") {
  setStatusBox("admin-feedback", message, type);
}

function switchAdminTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".admin-tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `admin-tab-${tabName}`);
  });
  setStatusBox("admin-feedback", "");
  if (tabName === "overview") loadAdminOverview();
  if (tabName === "submissions") loadAdminSubmissions();
  if (tabName === "gps") {
    populateAdminGpsDropdowns();
    loadAdminGpsMonitor();
  }
  if (tabName === "upload") populateAdminGpsDropdowns();
  if (tabName === "sequence") loadAdminRouteSequence();
}

async function refreshAdminData() {
  try {
    const [stopsData, routesData, busesData] = await Promise.all([
      apiRequest("/api/stops"),
      apiRequest("/api/routes?include_inactive=1"),
      apiRequest("/api/admin/buses"),
    ]);
    adminState.stops = stopsData.stops || [];
    adminState.routes = routesData.routes || [];
    adminState.buses = busesData.buses || [];

    renderAdminRoutes();
    renderAdminStops();
    renderAdminBuses();
    populateAdminDropdowns();
    await Promise.all([loadAdminOverview(), loadAdminRouteSequence(), loadAdminTimings(), loadAdminSubmissions()]);
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

function populateAdminDropdowns() {
  const routeOpts = adminState.routes
    .map((r) => `<option value="${r.id}">Route ${escapeHtml(r.route_number)} (${escapeHtml(r.direction)})</option>`)
    .join("");
  const stopOpts = adminState.stops
    .map((s) => `<option value="${s.id}">${escapeHtml(s.name)}</option>`)
    .join("");

  ["admin-seq-route", "admin-timing-route"].forEach((id) => {
    const el = document.getElementById(id);
    const prev = el.value;
    el.innerHTML = routeOpts;
    if (prev && adminState.routes.some((r) => String(r.id) === prev)) el.value = prev;
  });
  const busRoute = document.getElementById("admin-bus-route");
  const prevBR = busRoute.value;
  busRoute.innerHTML = `<option value="">-- Unassigned --</option>${routeOpts}`;
  if (prevBR) busRoute.value = prevBR;

  ["admin-seq-stop", "admin-timing-stop"].forEach((id) => {
    const el = document.getElementById(id);
    el.innerHTML = stopOpts;
  });
  populateAdminGpsDropdowns();
}

function populateAdminGpsDropdowns() {
  const busOpts = adminState.buses
    .map((b) => `<option value="${b.id}">${escapeHtml(b.bus_number)} (Route ${escapeHtml(b.route_number || "—")})</option>`)
    .join("");
  const routeOpts = '<option value="">-- Use Bus Assigned Route --</option>' +
    adminState.routes
      .map((r) => `<option value="${r.id}">Route ${escapeHtml(r.route_number)} (${escapeHtml(r.direction)})</option>`)
      .join("");

  const upBus = document.getElementById("upload-bus");
  if (upBus) {
    const prev = upBus.value;
    upBus.innerHTML = busOpts || '<option value="">No buses registered</option>';
    if (prev && adminState.buses.some((b) => String(b.id) === prev)) upBus.value = prev;
  }
  const upRoute = document.getElementById("upload-route");
  if (upRoute) upRoute.innerHTML = routeOpts;

  const pbBus = document.getElementById("pb-bus-select");
  if (pbBus) {
    const prev = pbBus.value;
    pbBus.innerHTML = busOpts || '<option value="">No buses registered</option>';
    if (prev && adminState.buses.some((b) => String(b.id) === prev)) pbBus.value = prev;
  }
}

function syncUploadRouteFromBus() {
  const busId = Number(document.getElementById("upload-bus").value);
  const bus = adminState.buses.find((b) => Number(b.id) === busId);
  const routeSel = document.getElementById("upload-route");
  if (routeSel && bus && bus.route_id) routeSel.value = String(bus.route_id);
}

// --- Routes CRUD ---
function renderAdminRoutes() {
  const tbody = document.getElementById("admin-routes-tbody");
  tbody.innerHTML = adminState.routes.length
    ? adminState.routes
      .map(
        (r) => `
      <tr>
        <td><strong>${escapeHtml(r.route_number)}</strong></td>
        <td>${escapeHtml(r.start_point)} &rarr; ${escapeHtml(r.destination)}</td>
        <td>${escapeHtml(r.direction)}</td>
        <td>${verificationBadge(r.verification_status)}</td>
        <td class="table-actions">
          <button type="button" class="btn btn-sm btn-ghost" onclick="editAdminRoute(${r.id})">Edit</button>
          <button type="button" class="btn btn-sm btn-danger" onclick="deleteAdminRoute(${r.id})">Delete</button>
        </td>
      </tr>`
      )
      .join("")
    : '<tr><td colspan="5" class="muted">No routes found.</td></tr>';
}

function editAdminRoute(id) {
  const r = adminState.routes.find((x) => Number(x.id) === Number(id));
  if (!r) return;
  document.getElementById("admin-route-id").value = r.id;
  document.getElementById("admin-route-number").value = r.route_number;
  document.getElementById("admin-route-direction").value = r.direction;
  document.getElementById("admin-route-start").value = r.start_point;
  document.getElementById("admin-route-dest").value = r.destination;
  document.getElementById("admin-route-platform").value = r.platform_info === "Data not yet verified" ? "" : r.platform_info;
  document.getElementById("admin-route-fare").value = r.fare_info === "Data not yet verified" ? "" : r.fare_info;
  document.getElementById("admin-route-hours").value = r.operating_hours === "Data not yet verified" ? "" : r.operating_hours;
  document.getElementById("admin-route-status").value = r.verification_status;
  document.getElementById("admin-route-source").value = r.source_note || "";
  document.getElementById("route-form-title").textContent = `Edit Route ${r.route_number}`;
  document.getElementById("route-submit-btn").textContent = "Update Route";
}

function resetRouteForm() {
  document.getElementById("admin-route-form").reset();
  document.getElementById("admin-route-id").value = "";
  document.getElementById("route-form-title").textContent = "Add Route";
  document.getElementById("route-submit-btn").textContent = "Save Route";
}

async function saveAdminRoute(event) {
  event.preventDefault();
  const id = document.getElementById("admin-route-id").value;
  const payload = {
    route_number: document.getElementById("admin-route-number").value.trim(),
    direction: document.getElementById("admin-route-direction").value,
    start_point: document.getElementById("admin-route-start").value.trim(),
    destination: document.getElementById("admin-route-dest").value.trim(),
    platform_info: document.getElementById("admin-route-platform").value.trim(),
    fare_info: document.getElementById("admin-route-fare").value.trim(),
    operating_hours: document.getElementById("admin-route-hours").value.trim(),
    verification_status: document.getElementById("admin-route-status").value,
    source_note: document.getElementById("admin-route-source").value.trim(),
    is_active: true,
  };
  try {
    const res = await apiRequest(id ? `/api/admin/routes/${id}` : "/api/admin/routes", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    resetRouteForm();
    showAdminFeedback(res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

async function deleteAdminRoute(id) {
  if (!confirm("Delete this route and its sequence/schedule entries?")) return;
  try {
    const res = await apiRequest(`/api/admin/routes/${id}`, { method: "DELETE" });
    showAdminFeedback(res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- Stops CRUD ---
function renderAdminStops() {
  const tbody = document.getElementById("admin-stops-tbody");
  tbody.innerHTML = adminState.stops.length
    ? adminState.stops
      .map(
        (s) => `
      <tr>
        <td><strong>${escapeHtml(s.name)}</strong>${s.name_kn ? `<br/><small class="muted">${escapeHtml(s.name_kn)}</small>` : ""}</td>
        <td>${s.latitude !== null ? `${s.latitude.toFixed(4)}, ${s.longitude.toFixed(4)}` : "Unverified"}</td>
        <td>${verificationBadge(s.verification_status)}</td>
        <td class="table-actions">
          <button type="button" class="btn btn-sm btn-ghost" onclick="editAdminStop(${s.id})">Edit</button>
          <button type="button" class="btn btn-sm btn-danger" onclick="deleteAdminStop(${s.id})">Delete</button>
        </td>
      </tr>`
      )
      .join("")
    : '<tr><td colspan="4" class="muted">No stops found.</td></tr>';
}

function editAdminStop(id) {
  const s = adminState.stops.find((x) => Number(x.id) === Number(id));
  if (!s) return;
  document.getElementById("admin-stop-id").value = s.id;
  document.getElementById("admin-stop-name").value = s.name;
  document.getElementById("admin-stop-name-kn").value = s.name_kn || "";
  document.getElementById("admin-stop-lat").value = s.latitude ?? "";
  document.getElementById("admin-stop-lon").value = s.longitude ?? "";
  document.getElementById("admin-stop-facilities").value = s.facilities === "Data not yet verified" ? "" : s.facilities;
  document.getElementById("admin-stop-status").value = s.verification_status;
  document.getElementById("admin-stop-source").value = s.source_note || "";
  document.getElementById("stop-form-title").textContent = `Edit Stop #${s.id}`;
  document.getElementById("stop-submit-btn").textContent = "Update Stop";
}

function resetStopForm() {
  document.getElementById("admin-stop-form").reset();
  document.getElementById("admin-stop-id").value = "";
  document.getElementById("stop-form-title").textContent = "Add Bus Stop";
  document.getElementById("stop-submit-btn").textContent = "Save Stop";
}

async function saveAdminStop(event) {
  event.preventDefault();
  const id = document.getElementById("admin-stop-id").value;
  const payload = {
    name: document.getElementById("admin-stop-name").value.trim(),
    name_kn: document.getElementById("admin-stop-name-kn").value.trim(),
    latitude: document.getElementById("admin-stop-lat").value || null,
    longitude: document.getElementById("admin-stop-lon").value || null,
    facilities: document.getElementById("admin-stop-facilities").value.trim(),
    verification_status: document.getElementById("admin-stop-status").value,
    source_note: document.getElementById("admin-stop-source").value.trim(),
  };
  try {
    const res = await apiRequest(id ? `/api/admin/stops/${id}` : "/api/admin/stops", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    resetStopForm();
    showAdminFeedback(res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

async function deleteAdminStop(id) {
  if (!confirm("Delete this stop?")) return;
  try {
    const res = await apiRequest(`/api/admin/stops/${id}`, { method: "DELETE" });
    showAdminFeedback(res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- Sequence CRUD ---
async function loadAdminRouteSequence() {
  const routeId = document.getElementById("admin-seq-route").value;
  const tbody = document.getElementById("admin-seq-tbody");
  if (!routeId) {
    tbody.innerHTML = '<tr><td colspan="4" class="muted">Select a route.</td></tr>';
    return;
  }
  const data = await apiRequest(`/api/routes/${routeId}`);
  adminState.routeStops = data.stops || [];
  tbody.innerHTML = adminState.routeStops.length
    ? adminState.routeStops
      .map(
        (rs) => `
      <tr>
        <td><strong>#${rs.sequence_no}</strong></td>
        <td>${escapeHtml(rs.name)}</td>
        <td>${rs.distance_from_prev_km !== null ? rs.distance_from_prev_km.toFixed(2) : "—"}</td>
        <td class="table-actions">
          <button type="button" class="btn btn-sm btn-ghost" onclick="editAdminRouteStop(${rs.route_stop_id})">Edit</button>
          <button type="button" class="btn btn-sm btn-danger" onclick="deleteAdminRouteStop(${rs.route_stop_id})">Remove</button>
        </td>
      </tr>`
      )
      .join("")
    : '<tr><td colspan="4" class="muted">No stops assigned.</td></tr>';

  // Render interactive route preview map for admin verification
  if (typeof ensureMap === "function") {
    const mapObj = ensureMap("adminPreview", "admin-route-preview-map");
    if (mapObj) {
      const pts = [];
      adminState.routeStops.forEach((rs, idx) => {
        if (rs.latitude === null || rs.longitude === null) return;
        pts.push([rs.latitude, rs.longitude]);
        const role = idx === 0 ? "start" : idx === adminState.routeStops.length - 1 && adminState.routeStops.length > 1 ? "end" : "mid";
        const icon = typeof createNumberedStopIcon === "function"
          ? createNumberedStopIcon(rs.sequence_no, role)
          : undefined;
        L.marker([rs.latitude, rs.longitude], icon ? { icon } : undefined)
          .addTo(mapObj.layerGroup)
          .bindPopup(`<strong>#${rs.sequence_no} ${escapeHtml(rs.name)}</strong><br/>${rs.latitude.toFixed(5)}, ${rs.longitude.toFixed(5)}`);
      });
      if (pts.length >= 2 && typeof drawRoadPolyline === "function") {
        await drawRoadPolyline(mapObj, routeId, pts, "#0b2545");
      } else if (pts.length === 1) {
        mapObj.map.setView(pts[0], 15);
      }
    }
  }
}

function editAdminRouteStop(rsId) {
  const rs = adminState.routeStops.find((x) => Number(x.route_stop_id) === Number(rsId));
  if (!rs) return;
  document.getElementById("admin-seq-rs-id").value = rs.route_stop_id;
  document.getElementById("admin-seq-stop").value = rs.stop_id;
  document.getElementById("admin-seq-no").value = rs.sequence_no;
  document.getElementById("admin-seq-dist").value = rs.distance_from_prev_km ?? "";
  document.getElementById("seq-form-title").textContent = `Edit Sequence #${rs.sequence_no}`;
  document.getElementById("seq-submit-btn").textContent = "Update Sequence";
}

function resetSeqForm() {
  document.getElementById("admin-seq-rs-id").value = "";
  document.getElementById("admin-seq-no").value = "";
  document.getElementById("admin-seq-dist").value = "";
  document.getElementById("seq-form-title").textContent = "Assign Stop to Route";
  document.getElementById("seq-submit-btn").textContent = "Save Sequence";
}

async function saveAdminRouteStop(event) {
  event.preventDefault();
  const rsId = document.getElementById("admin-seq-rs-id").value;
  const payload = {
    route_id: Number(document.getElementById("admin-seq-route").value),
    stop_id: Number(document.getElementById("admin-seq-stop").value),
    sequence_no: Number(document.getElementById("admin-seq-no").value),
    distance_from_prev_km: document.getElementById("admin-seq-dist").value || null,
  };
  try {
    const res = await apiRequest(rsId ? `/api/admin/route-stops/${rsId}` : "/api/admin/route-stops", {
      method: rsId ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    resetSeqForm();
    showAdminFeedback(res.message, "success");
    await loadAdminRouteSequence();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

async function deleteAdminRouteStop(rsId) {
  if (!confirm("Remove this stop from the route?")) return;
  try {
    const res = await apiRequest(`/api/admin/route-stops/${rsId}`, { method: "DELETE" });
    showAdminFeedback(res.message, "success");
    await loadAdminRouteSequence();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- Timings CRUD ---
async function loadAdminTimings() {
  const routeId = document.getElementById("admin-timing-route").value;
  const tbody = document.getElementById("admin-timings-tbody");
  if (!routeId) {
    tbody.innerHTML = '<tr><td colspan="5" class="muted">Select a route.</td></tr>';
    return;
  }
  const data = await apiRequest(`/api/timings?route_id=${routeId}`);
  adminState.timings = data.timings || [];
  tbody.innerHTML = adminState.timings.length
    ? adminState.timings
      .map(
        (t) => `
      <tr>
        <td>${escapeHtml(t.stop_name)}</td>
        <td>${escapeHtml(t.arrival_time)}</td>
        <td><strong>${escapeHtml(t.departure_time)}</strong></td>
        <td>${verificationBadge(t.verification_status)}</td>
        <td class="table-actions">
          <button type="button" class="btn btn-sm btn-ghost" onclick="editAdminTiming(${t.id})">Edit</button>
          <button type="button" class="btn btn-sm btn-danger" onclick="deleteAdminTiming(${t.id})">Delete</button>
        </td>
      </tr>`
      )
      .join("")
    : '<tr><td colspan="5" class="muted">No scheduled timings recorded yet.</td></tr>';
}

function editAdminTiming(id) {
  const t = adminState.timings.find((x) => Number(x.id) === Number(id));
  if (!t) return;
  document.getElementById("admin-timing-id").value = t.id;
  document.getElementById("admin-timing-stop").value = t.stop_id;
  document.getElementById("admin-timing-arr").value = t.arrival_time;
  document.getElementById("admin-timing-dep").value = t.departure_time;
  document.getElementById("admin-timing-trip").value = t.trip_label || "";
  document.getElementById("admin-timing-status").value = t.verification_status || "verified";
  document.getElementById("timing-form-title").textContent = `Edit Timing #${t.id}`;
  document.getElementById("timing-submit-btn").textContent = "Update Timing";
}

function resetTimingForm() {
  document.getElementById("admin-timing-id").value = "";
  document.getElementById("admin-timing-arr").value = "";
  document.getElementById("admin-timing-dep").value = "";
  document.getElementById("admin-timing-trip").value = "";
  document.getElementById("timing-form-title").textContent = "Add Schedule Timing";
  document.getElementById("timing-submit-btn").textContent = "Save Timing";
}

async function saveAdminTiming(event) {
  event.preventDefault();
  const id = document.getElementById("admin-timing-id").value;
  const payload = {
    route_id: Number(document.getElementById("admin-timing-route").value),
    stop_id: Number(document.getElementById("admin-timing-stop").value),
    arrival_time: document.getElementById("admin-timing-arr").value,
    departure_time: document.getElementById("admin-timing-dep").value,
    trip_label: document.getElementById("admin-timing-trip").value.trim(),
    verification_status: document.getElementById("admin-timing-status").value,
  };
  try {
    const res = await apiRequest(id ? `/api/admin/timings/${id}` : "/api/admin/timings", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    resetTimingForm();
    showAdminFeedback(res.message, "success");
    await loadAdminTimings();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

async function deleteAdminTiming(id) {
  if (!confirm("Delete this scheduled timing?")) return;
  try {
    const res = await apiRequest(`/api/admin/timings/${id}`, { method: "DELETE" });
    showAdminFeedback(res.message, "success");
    await loadAdminTimings();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- Buses / Fleet CRUD ---
function renderAdminBuses() {
  const tbody = document.getElementById("admin-buses-tbody");
  tbody.innerHTML = adminState.buses.length
    ? adminState.buses
      .map(
        (b) => `
      <tr>
        <td><strong>${escapeHtml(b.bus_number)}</strong><br/><small class="muted">${escapeHtml(b.vehicle_type)}</small></td>
        <td>${b.route_number ? `Route ${escapeHtml(b.route_number)} (${escapeHtml(b.direction || "")})` : "Unassigned"}</td>
        <td>${escapeHtml(b.gps_device_id || "None")}<br/><small class="muted">${b.has_device_token ? "Token active" : "No token"}</small></td>
        <td><span class="badge badge-${escapeHtml(b.signal_status || "unavailable")}">${escapeHtml(b.signal_status || "unavailable")}</span></td>
        <td class="table-actions">
          <button type="button" class="btn btn-sm btn-secondary" onclick="generateDeviceToken(${b.id}, '${escapeHtml(b.bus_number)}')">Token</button>
          <button type="button" class="btn btn-sm btn-ghost" onclick="editAdminBus(${b.id})">Edit</button>
          <button type="button" class="btn btn-sm btn-danger" onclick="deleteAdminBus(${b.id})">Delete</button>
        </td>
      </tr>`
      )
      .join("")
    : '<tr><td colspan="5" class="muted">No buses registered.</td></tr>';
}

async function generateDeviceToken(busId, busNumber) {
  if (!confirm(`Generate a new device token for ${busNumber}? Any previous token for this bus will stop working.`)) return;
  try {
    const res = await apiRequest(`/api/admin/buses/${busId}/device-token`, { method: "POST" });
    showAdminFeedback(
      `New Device Token for ${busNumber} (copy now — shown once only): ${res.device_token}`,
      "success"
    );
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- GPS Data Upload (CSV / JSON / GPX -> Historical) ---
async function handleAdminGpsUpload(event) {
  event.preventDefault();
  const busId = document.getElementById("upload-bus").value;
  const routeId = document.getElementById("upload-route").value;
  const fileInput = document.getElementById("upload-file");
  const resultBox = document.getElementById("upload-result-box");

  if (!fileInput.files || !fileInput.files.length) {
    setStatusBox("upload-result-box", "Please choose a CSV, JSON, or GPX file.", "error");
    return;
  }

  const formData = new FormData();
  formData.append("file", fileInput.files[0]);
  if (busId) formData.append("bus_id", busId);
  if (routeId) formData.append("route_id", routeId);

  try {
    const res = await fetch("/api/admin/gps/upload", {
      method: "POST",
      credentials: "same-origin",
      body: formData,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setStatusBox("upload-result-box", data.error || `Upload failed (${res.status}).`, "error");
      return;
    }
    const errList = (data.errors || []).length
      ? `<br/><strong>Rejected details:</strong><ul style="margin:6px 0 0;padding-left:18px;">${data.errors.slice(0, 10).map((e) => `<li>${escapeHtml(e)}</li>`).join("")}</ul>`
      : "";
    setStatusBox(
      "upload-result-box",
      `<strong>${escapeHtml(data.data_classification)}</strong><br/>` +
      `File: ${escapeHtml(data.filename)} (${escapeHtml(data.format)}) &bull; ` +
      `Accepted: <strong>${data.accepted_count}</strong> / ${data.total_records} &bull; Rejected: <strong>${data.rejected_count}</strong>${errList}`,
      data.accepted_count > 0 ? "success" : "warning",
      true
    );
    fileInput.value = "";
    resultBox.classList.remove("hidden");
  } catch (err) {
    setStatusBox("upload-result-box", err.message, "error");
  }
}

// --- Historical GPS Playback ---
const playbackState = {
  points: [],
  idx: 0,
  timer: null,
  marker: null,
  mapObj: null,
};

function stopPlaybackTimer() {
  if (playbackState.timer) {
    clearInterval(playbackState.timer);
    playbackState.timer = null;
  }
  const btn = document.getElementById("pb-play-btn");
  if (btn) btn.textContent = "Play";
}

async function loadPlaybackData() {
  stopPlaybackTimer();
  const busId = document.getElementById("pb-bus-select").value;
  const dateVal = document.getElementById("pb-date-input").value;
  const statusEl = document.getElementById("pb-status");
  if (!busId) return;

  const qs = `bus_id=${encodeURIComponent(busId)}${dateVal ? `&date=${encodeURIComponent(dateVal)}` : ""}`;
  try {
    const data = await apiRequest(`/api/admin/gps-playback?${qs}`);
    playbackState.points = data.points || [];
    playbackState.idx = 0;

    const mapObj = ensureMap("adminPlayback", "admin-playback-map");
    playbackState.mapObj = mapObj;
    playbackState.marker = null;

    if (!playbackState.points.length) {
      document.getElementById("pb-play-btn").disabled = true;
      document.getElementById("pb-reset-btn").disabled = true;
      const hint = (data.available_dates || []).length ? ` Available dates: ${data.available_dates.slice(0, 5).join(", ")}` : "";
      statusEl.textContent = `No historical GPS points found.${hint}`;
      return;
    }

    const latlngs = playbackState.points.map((p) => [p.latitude, p.longitude]);
    if (latlngs.length >= 2) {
      const poly = L.polyline(latlngs, { color: "#1d4ed8", weight: 4, opacity: 0.85, dashArray: "6 6" }).addTo(mapObj.layerGroup);
      mapObj.map.fitBounds(poly.getBounds(), { padding: [26, 26] });
    } else {
      mapObj.map.setView(latlngs[0], 14);
    }

    const icon = L.divIcon({
      className: "bus-pin-sim",
      html: "HIS",
      iconSize: [34, 34],
      iconAnchor: [17, 17],
    });
    playbackState.marker = L.marker(latlngs[0], { icon }).addTo(mapObj.layerGroup);
    updatePlaybackFrame(0);
    document.getElementById("pb-play-btn").disabled = false;
    document.getElementById("pb-reset-btn").disabled = false;
  } catch (err) {
    statusEl.textContent = err.message;
  }
}

function updatePlaybackFrame(i) {
  const p = playbackState.points[i];
  if (!p || !playbackState.marker) return;
  playbackState.marker.setLatLng([p.latitude, p.longitude]);
  const spd = p.speed_kmh !== null ? `${p.speed_kmh.toFixed(1)} km/h` : "—";
  playbackState.marker.bindPopup(
    `<strong>Historical Playback (${i + 1}/${playbackState.points.length})</strong><br/>` +
    `Time: ${escapeHtml(p.recorded_at)}<br/>Speed: ${spd}<br/><em>NOT live GPS</em>`
  );
  document.getElementById("pb-status").textContent =
    `Historical [${i + 1}/${playbackState.points.length}] • ${p.recorded_at} • ${p.latitude.toFixed(5)}, ${p.longitude.toFixed(5)} • ${spd}`;
}

function togglePlayback() {
  if (playbackState.timer) {
    stopPlaybackTimer();
    return;
  }
  if (!playbackState.points.length) return;
  const stepMs = Number(document.getElementById("pb-speed-select").value) || 500;
  document.getElementById("pb-play-btn").textContent = "Pause";
  playbackState.timer = setInterval(() => {
    if (playbackState.idx >= playbackState.points.length - 1) {
      stopPlaybackTimer();
      return;
    }
    playbackState.idx += 1;
    updatePlaybackFrame(playbackState.idx);
  }, stepMs);
}

function resetPlayback() {
  stopPlaybackTimer();
  playbackState.idx = 0;
  updatePlaybackFrame(0);
}

function editAdminBus(id) {
  const b = adminState.buses.find((x) => Number(x.id) === Number(id));
  if (!b) return;
  document.getElementById("admin-bus-id").value = b.id;
  document.getElementById("admin-bus-number").value = b.bus_number;
  document.getElementById("admin-bus-route").value = b.route_id || "";
  document.getElementById("admin-bus-type").value = b.vehicle_type || "City Ordinary";
  document.getElementById("admin-bus-device").value = b.gps_device_id || "";
  document.getElementById("admin-bus-notes").value = b.notes || "";
  document.getElementById("bus-form-title").textContent = `Edit Bus ${b.bus_number}`;
  document.getElementById("bus-submit-btn").textContent = "Update Bus";
}

function resetBusForm() {
  document.getElementById("admin-bus-form").reset();
  document.getElementById("admin-bus-id").value = "";
  document.getElementById("bus-form-title").textContent = "Register Bus";
  document.getElementById("bus-submit-btn").textContent = "Save Bus";
}

async function saveAdminBus(event) {
  event.preventDefault();
  const id = document.getElementById("admin-bus-id").value;
  const payload = {
    bus_number: document.getElementById("admin-bus-number").value.trim(),
    route_id: document.getElementById("admin-bus-route").value || null,
    vehicle_type: document.getElementById("admin-bus-type").value.trim(),
    gps_device_id: document.getElementById("admin-bus-device").value.trim() || null,
    notes: document.getElementById("admin-bus-notes").value.trim(),
  };
  try {
    const res = await apiRequest(id ? `/api/admin/buses/${id}` : "/api/admin/buses", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    resetBusForm();
    showAdminFeedback(res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

async function deleteAdminBus(id) {
  if (!confirm("Delete this registered bus?")) return;
  try {
    const res = await apiRequest(`/api/admin/buses/${id}`, { method: "DELETE" });
    showAdminFeedback(res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- Bus Admin Overview & Statistics ---
async function loadAdminOverview() {
  const statsEl = document.getElementById("admin-overview-stats");
  const tbody = document.getElementById("admin-overview-routes-tbody");
  if (!statsEl || !tbody) return;
  try {
    const d = await apiRequest("/api/admin/overview");
    statsEl.innerHTML = `
      <div class="stat-card"><span class="stat-label">Active Routes</span><span class="stat-value">${d.routes_active} / ${d.routes_total}</span></div>
      <div class="stat-card"><span class="stat-label">Verified Routes</span><span class="stat-value">${d.routes_verified}</span></div>
      <div class="stat-card"><span class="stat-label">Partially Verified</span><span class="stat-value">${d.routes_partially_verified}</span></div>
      <div class="stat-card"><span class="stat-label">Bus Stops (Verified)</span><span class="stat-value">${d.stops_total} (${d.stops_verified})</span></div>
      <div class="stat-card"><span class="stat-label">Scheduled Timings</span><span class="stat-value">${d.schedules_total}</span></div>
      <div class="stat-card"><span class="stat-label">Registered Buses</span><span class="stat-value">${d.buses_active} / ${d.buses_total}</span></div>
      <div class="stat-card"><span class="stat-label">Registered Users</span><span class="stat-value">${d.users_total ?? 0}</span></div>
      <div class="stat-card"><span class="stat-label">Live GPS Status</span><span class="stat-value"><span class="badge badge-${escapeHtml(d.gps_overall_status)}">${escapeHtml(d.gps_overall_status)}</span></span></div>
      <div class="stat-card"><span class="stat-label">Pending Submissions</span><span class="stat-value">${d.submissions_pending}</span></div>
    `;

    const subBadge = document.getElementById("admin-sub-badge");
    if (subBadge) {
      subBadge.textContent = String(d.submissions_pending);
      subBadge.classList.toggle("hidden", !d.submissions_pending);
    }

    const rows = d.route_breakdown || [];
    tbody.innerHTML = rows.length
      ? rows
        .map(
          (r) => `
          <tr>
            <td><strong>${escapeHtml(r.route_number)}</strong> <span class="muted">(${escapeHtml(r.direction)})</span></td>
            <td>${escapeHtml(r.start_point)} &rarr; ${escapeHtml(r.destination)}</td>
            <td>${r.stop_count}</td>
            <td>${r.schedule_count}</td>
            <td>${r.bus_count}</td>
            <td>${verificationBadge(r.verification_status)}</td>
            <td><button type="button" class="btn btn-sm btn-ghost" onclick="switchAdminTab('routes'); editAdminRoute(${r.id});">Manage</button></td>
          </tr>`
        )
        .join("")
      : '<tr><td colspan="7" class="muted">No routes found in database.</td></tr>';
  } catch (err) {
    statsEl.innerHTML = `<div class="stat-card"><span class="stat-label">Error</span><span class="stat-value">${escapeHtml(err.message)}</span></div>`;
  }
}

// --- User-Submitted Route Information ---
async function loadAdminSubmissions() {
  const tbody = document.getElementById("admin-submissions-tbody");
  if (!tbody) return;
  const filter = (document.getElementById("admin-sub-filter") || {}).value || "";
  const qs = filter ? `?status=${encodeURIComponent(filter)}` : "";
  try {
    const data = await apiRequest(`/api/admin/submissions${qs}`);
    const rows = data.submissions || [];
    tbody.innerHTML = rows.length
      ? rows
        .map((s) => {
          const badgeCls = s.status === "approved" ? "badge-verified" : s.status === "rejected" ? "badge-unverified" : "badge-needs_verification";
          return `
            <tr>
              <td><strong>Route ${escapeHtml(s.route_number)}</strong></td>
              <td>${escapeHtml(s.submission_type.replace("_", " "))}${s.stop_name ? `<br/><span class="muted">${escapeHtml(s.stop_name)}</span>` : ""}</td>
              <td>
                <div>${escapeHtml(s.details)}</div>
                <small class="muted">${escapeHtml(s.submitter_name)}${s.submitter_contact ? ` • ${escapeHtml(s.submitter_contact)}` : ""} • ${escapeHtml(s.created_at)}</small>
                ${s.admin_note ? `<div style="font-size:0.8rem;color:var(--navy);margin-top:3px;"><strong>Admin Note:</strong> ${escapeHtml(s.admin_note)}</div>` : ""}
              </td>
              <td><span class="badge ${badgeCls}">${escapeHtml(s.status)}</span></td>
              <td class="cell-actions">
                <button type="button" class="btn btn-sm btn-primary" onclick="reviewAdminSubmission(${s.id}, 'approved')">Approve</button>
                <button type="button" class="btn btn-sm btn-ghost" onclick="reviewAdminSubmission(${s.id}, 'rejected')">Reject</button>
                <button type="button" class="btn btn-sm btn-danger" onclick="deleteAdminSubmission(${s.id})">Delete</button>
              </td>
            </tr>`;
        })
        .join("")
      : '<tr><td colspan="5" class="muted">No user-submitted route reports match this filter.</td></tr>';
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">${escapeHtml(err.message)}</td></tr>`;
  }
}

async function reviewAdminSubmission(id, status) {
  const note = window.prompt(`Optional admin review note for marking submission #${id} as "${status}":`, "");
  if (note === null) return;
  try {
    const res = await apiRequest(`/api/admin/submissions/${id}`, {
      method: "PUT",
      body: JSON.stringify({ status, admin_note: note.trim() }),
    });
    showAdminFeedback(res.message, "success");
    await Promise.all([loadAdminSubmissions(), loadAdminOverview()]);
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

async function deleteAdminSubmission(id) {
  if (!confirm("Delete this user submission?")) return;
  try {
    const res = await apiRequest(`/api/admin/submissions/${id}`, { method: "DELETE" });
    showAdminFeedback(res.message, "success");
    await Promise.all([loadAdminSubmissions(), loadAdminOverview()]);
  } catch (err) {
    showAdminFeedback(err.message, "error");
  }
}

// --- GPS Monitor ---
async function loadAdminGpsMonitor() {
  const tbody = document.getElementById("admin-gps-history-tbody");
  try {
    const data = await apiRequest("/api/admin/gps-history?limit=40");
    const rows = data.history || [];
    tbody.innerHTML = rows.length
      ? rows
        .map(
          (g) => `
        <tr>
          <td><strong>${escapeHtml(g.bus_number)}</strong></td>
          <td>${escapeHtml(g.route_number || "—")}</td>
          <td>${Number(g.latitude).toFixed(5)}, ${Number(g.longitude).toFixed(5)}</td>
          <td>${g.speed_kmh !== null ? `${Number(g.speed_kmh).toFixed(1)} km/h` : "—"}</td>
          <td><span class="badge ${g.source_type === "real_gps" ? "badge-active" : "badge-sim"}">${escapeHtml(g.source_type)}</span></td>
          <td>${escapeHtml(g.recorded_at)}</td>
        </tr>`
        )
        .join("")
      : '<tr><td colspan="6" class="muted">No GPS fixes received yet. Connect an authorised GPS feed to POST /api/gps/update.</td></tr>';
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">${escapeHtml(err.message)}</td></tr>`;
  }
}
