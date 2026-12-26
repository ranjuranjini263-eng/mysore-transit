/* ============================================================================
   MYSURU TRANSIT — Google Maps Platform Adapter (with Safe Fallback Notice)
   ----------------------------------------------------------------------------
   - Uses ONLY the HTTP-referrer-restricted `GOOGLE_MAPS_BROWSER_KEY` injected
     via server config (`window.MT_MAPS_CONFIG`). Server keys are NEVER exposed.
   - Displays a helpful configuration status banner when the Google Maps API key
     is missing or fails authentication (`gm_authFailure`), keeping OpenStreetMap
     / Leaflet operational instead of rendering a blank broken map.
   - Provides smooth Google Maps rendering & marker transitions when configured.
   ============================================================================ */

const mtGoogleMaps = {
  loaded: false,
  failed: false,
  loadingPromise: null,
  instances: {}, // elementId -> { map, overlays: [], busMarkers: {} }
};

window.gm_authFailure = function gmAuthFailure() {
  mtGoogleMaps.failed = true;
  mtGoogleMaps.loaded = false;
  showMapsConfigNotice(
    "Google Maps API key authentication failed (check HTTP referrer restrictions, enabled APIs, and billing in Google Cloud Console). Falling back to OpenStreetMap."
  );
};

function showMapsConfigNotice(message) {
  const el = document.getElementById("maps-config-notice");
  if (!el) return;
  el.textContent = message;
  el.classList.remove("hidden");
}

function hideMapsConfigNotice() {
  const el = document.getElementById("maps-config-notice");
  if (el) el.classList.add("hidden");
}

function isGoogleMapsConfigured() {
  const cfg = window.MT_MAPS_CONFIG || {};
  return Boolean(cfg.browserKey && cfg.browserKey.trim().length > 0 && !mtGoogleMaps.failed);
}

function loadGoogleMapsSdk() {
  if (mtGoogleMaps.loaded && window.google && window.google.maps) {
    return Promise.resolve(true);
  }
  if (!isGoogleMapsConfigured()) {
    showMapsConfigNotice(
      "Google Maps API key not configured (set GOOGLE_MAPS_BROWSER_KEY in environment). Displaying OpenStreetMap / Leaflet fallback so routes remain usable."
    );
    return Promise.resolve(false);
  }
  if (mtGoogleMaps.loadingPromise) return mtGoogleMaps.loadingPromise;

  const cfg = window.MT_MAPS_CONFIG;
  mtGoogleMaps.loadingPromise = new Promise((resolve) => {
    const script = document.createElement("script");
    const params = new URLSearchParams({
      key: cfg.browserKey,
      libraries: "places,geometry",
      v: "weekly",
    });
    script.src = `https://maps.googleapis.com/maps/api/js?${params.toString()}`;
    script.async = true;
    script.defer = true;
    script.onload = () => {
      if (window.google && window.google.maps && !mtGoogleMaps.failed) {
        mtGoogleMaps.loaded = true;
        hideMapsConfigNotice();
        resolve(true);
      } else {
        mtGoogleMaps.failed = true;
        showMapsConfigNotice("Google Maps SDK loaded but authentication failed. Displaying OpenStreetMap fallback.");
        resolve(false);
      }
    };
    script.onerror = () => {
      mtGoogleMaps.failed = true;
      showMapsConfigNotice("Unable to load Google Maps JavaScript API. Displaying OpenStreetMap fallback.");
      resolve(false);
    };
    document.head.appendChild(script);
  });
  return mtGoogleMaps.loadingPromise;
}

/**
 * Create/get a Google Map bound to `elementId` when Google Maps is active.
 */
function ensureGoogleMap(elementId, center = [12.318, 76.635], zoom = 12) {
  if (!mtGoogleMaps.loaded || !window.google || !window.google.maps) return null;
  const el = document.getElementById(elementId);
  if (!el) return null;
  if (!mtGoogleMaps.instances[elementId]) {
    const map = new google.maps.Map(el, {
      center: { lat: center[0], lng: center[1] },
      zoom,
      mapTypeControl: true,
      streetViewControl: false,
      fullscreenControl: true,
      zoomControl: true,
    });
    mtGoogleMaps.instances[elementId] = {
      map,
      overlays: [],
      busMarkers: {},
      infoWindow: new google.maps.InfoWindow(),
    };
  }
  return mtGoogleMaps.instances[elementId];
}

function clearGoogleOverlays(instance) {
  if (!instance) return;
  instance.overlays.forEach((o) => o.setMap(null));
  instance.overlays = [];
}

/**
 * Smoothly animate a Google Maps Marker between old and new LatLng positions.
 */
function smoothMoveGoogleMarker(marker, targetLat, targetLng, durationMs = 700) {
  const start = marker.getPosition();
  if (!start) {
    marker.setPosition({ lat: targetLat, lng: targetLng });
    return;
  }
  const sLat = start.lat();
  const sLng = start.lng();
  const dLat = targetLat - sLat;
  const dLng = targetLng - sLng;
  if (Math.abs(dLat) < 1e-6 && Math.abs(dLng) < 1e-6) return;

  const t0 = performance.now();
  function step(now) {
    const frac = Math.min(1, (now - t0) / durationMs);
    marker.setPosition({ lat: sLat + dLat * frac, lng: sLng + dLng * frac });
    if (frac < 1) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
}
