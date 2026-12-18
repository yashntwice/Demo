/**
 * FogSafe Frontend Application
 * - Location fog & 24h forecast (`GET /weather`, `GET /forecast`)
 * - Smart route fog map, checkpoint town names, & comparison (`POST /routes/compare`)
 * - Active journey tracking, route simulator, live GPS watchPosition,
 *   practical safety recommendations, browser notifications, & voice alerts
 */

const RISK_META = {
  LOW: { label: "Low Risk", color: "#22c55e" },
  MODERATE: { label: "Moderate Risk", color: "#eab308" },
  HIGH: { label: "High Risk", color: "#f97316" },
  VERY_HIGH: { label: "Very High Risk", color: "#ef4444" },
  INSUFFICIENT_DATA: { label: "Insufficient Data", color: "#94a3b8" },
};

const SAFETY_TIPS = {
  VERY_HIGH:
    "Visibility below 200 m: Delay non-essential travel if possible. Use low-beam headlights and fog lights (never high beams), keep wide following distance, follow lane edge lines, and pull safely off the road with hazard lights on if visibility drops further.",
  HIGH:
    "Visibility 200–499 m: Reduce speed well below limits, switch on low-beam headlights, avoid overtaking, and watch carefully for slow vehicles or pedestrians.",
  MODERATE:
    "Visibility 500–1,000 m: Drive cautiously with low-beam headlights, leave extra braking distance, and monitor upcoming route checkpoints.",
  LOW:
    "Visibility above 1,000 m: Current fog risk is low, though pockets of mist can still form near bridges, fields, and water bodies.",
  INSUFFICIENT_DATA:
    "Visibility data is incomplete along part of this route. Treat unmeasured road sections cautiously and check local updates before driving.",
};

const PRESET_PLACES = {
  delhi: { name: "Delhi, India", latitude: 28.6139, longitude: 77.209 },
  "greater noida": { name: "Greater Noida, India", latitude: 28.4744, longitude: 77.504 },
  agra: { name: "Agra, India", latitude: 27.1767, longitude: 78.0081 },
  faridabad: { name: "Faridabad, India", latitude: 28.4089, longitude: 77.3178 },
  palwal: { name: "Palwal, India", latitude: 28.1487, longitude: 77.332 },
  mathura: { name: "Mathura, India", latitude: 27.4924, longitude: 77.6737 },
};

const KNOWN_CORRIDOR_CITIES = [
  { name: "Delhi", latitude: 28.6139, longitude: 77.209 },
  { name: "Noida", latitude: 28.5355, longitude: 77.391 },
  { name: "Greater Noida", latitude: 28.4744, longitude: 77.504 },
  { name: "Gurugram", latitude: 28.4595, longitude: 77.0266 },
  { name: "Ghaziabad", latitude: 28.6692, longitude: 77.4538 },
  { name: "Faridabad", latitude: 28.4089, longitude: 77.3178 },
  { name: "Ballabhgarh", latitude: 28.3418, longitude: 77.326 },
  { name: "Palwal", latitude: 28.1487, longitude: 77.332 },
  { name: "Hodal", latitude: 27.892, longitude: 77.372 },
  { name: "Kosi Kalan", latitude: 27.7955, longitude: 77.4368 },
  { name: "Vrindavan", latitude: 27.5706, longitude: 77.6946 },
  { name: "Mathura", latitude: 27.4924, longitude: 77.6737 },
  { name: "Agra", latitude: 27.1767, longitude: 78.0081 },
  { name: "Aligarh", latitude: 27.8974, longitude: 78.088 },
  { name: "Meerut", latitude: 28.9845, longitude: 77.7064 },
  { name: "Jaipur", latitude: 26.9124, longitude: 75.7873 },
  { name: "Ambala", latitude: 30.3782, longitude: 76.7767 },
  { name: "Chandigarh", latitude: 30.7333, longitude: 76.7794 },
  { name: "Lucknow", latitude: 26.8467, longitude: 80.9462 },
  { name: "Kanpur", latitude: 26.4499, longitude: 80.3319 },
];

const reverseGeoCache = new Map();

const state = {
  map: null,
  weatherLayer: null,
  routeLayer: null,
  journeyLayer: null,
  sampleMarkers: [],
  vehicleMarker: null,
  routeAnalysis: null,
  selectedRouteIndex: 0,
  activeJourney: null,
  drivePercent: 0,
  alertHistory: [],
  gpsWatchId: null,
  lastGpsSentAt: 0,
  lastGpsCoords: null,
  notificationsEnabled: false,
};

function riskInfo(riskState) {
  return RISK_META[riskState] || RISK_META.INSUFFICIENT_DATA;
}

function haversineKm(lat1, lon1, lat2, lon2) {
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}

function formatVisibility(metres) {
  if (typeof metres !== "number" || !Number.isFinite(metres)) return "Unavailable";
  if (metres >= 1000) return `${(metres / 1000).toFixed(1)} km (${Math.round(metres)} m)`;
  return `${Math.round(metres)} m`;
}

function formatDuration(minutes) {
  if (typeof minutes !== "number" || !Number.isFinite(minutes)) return "—";
  const total = Math.round(minutes);
  const hours = Math.floor(total / 60);
  const mins = total % 60;
  return hours > 0 ? `${hours}h ${mins}m` : `${mins}m`;
}

function formatLocalTime(isoString) {
  if (!isoString) return "Unavailable";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function createElement(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function createRiskBadge(riskState, customText) {
  const meta = riskInfo(riskState);
  const badge = createElement("span", "risk-badge", customText || meta.label);
  badge.style.backgroundColor = meta.color;
  return badge;
}

function createSafetyBox(riskState) {
  const box = createElement("div", "safety-box");
  box.appendChild(createElement("strong", "", "Fog Driving Safety Guidance"));
  box.appendChild(document.createTextNode(SAFETY_TIPS[riskState] || SAFETY_TIPS.INSUFFICIENT_DATA));
  return box;
}

function speakAlert(text) {
  const toggle = document.getElementById("voice-toggle");
  if (!toggle || !toggle.checked || !("speechSynthesis" in window) || !text) return;
  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.0;
    window.speechSynthesis.speak(utterance);
  } catch (_err) {
    // Ignore browser speech errors silently so UI stays responsive.
  }
}

function showBrowserNotification(title, message) {
  if (!state.notificationsEnabled || !("Notification" in window) || Notification.permission !== "granted") {
    return;
  }
  try {
    new Notification(title, { body: message });
  } catch (_err) {
    // Ignore notification restrictions in unsupported contexts.
  }
}

function syncNotificationButton() {
  const button = document.getElementById("notify-btn");
  if (!button) return;
  if (!("Notification" in window)) {
    button.textContent = "Alerts Unsupported";
    button.disabled = true;
    return;
  }
  if (Notification.permission === "granted" && state.notificationsEnabled) {
    button.textContent = "Alerts On";
    button.style.borderColor = "#22c55e";
  } else if (Notification.permission === "denied") {
    button.textContent = "Alerts Blocked";
    button.style.borderColor = "";
  } else {
    button.textContent = "Alerts Off";
    button.style.borderColor = "";
  }
}

async function toggleNotifications() {
  if (!("Notification" in window)) return;
  if (Notification.permission === "default") {
    const result = await Notification.requestPermission();
    state.notificationsEnabled = result === "granted";
  } else if (Notification.permission === "granted") {
    state.notificationsEnabled = !state.notificationsEnabled;
  } else {
    state.notificationsEnabled = false;
  }
  syncNotificationButton();
}

async function apiJson(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

async function geocodePlace(query) {
  const normalized = query.trim().toLowerCase();
  if (!normalized) throw new Error("Please enter a city or place name.");
  if (PRESET_PLACES[normalized]) return PRESET_PLACES[normalized];

  const url = `https://geocoding-api.open-meteo.com/v1/search?${new URLSearchParams({
    name: query.trim(),
    count: "1",
    language: "en",
    format: "json",
  })}`;
  const data = await apiJson(url);
  const match = data.results && data.results[0];
  if (!match) {
    throw new Error(`Could not find coordinates for "${query}". Try Delhi, Greater Noida, or Agra.`);
  }
  const labelParts = [match.name, match.admin1, match.country].filter(Boolean);
  return {
    name: labelParts.join(", "),
    latitude: match.latitude,
    longitude: match.longitude,
  };
}

function nearestKnownTown(latitude, longitude) {
  let closest = null;
  let bestKm = Infinity;
  KNOWN_CORRIDOR_CITIES.forEach((city) => {
    const dist = haversineKm(latitude, longitude, city.latitude, city.longitude);
    if (dist < bestKm) {
      bestKm = dist;
      closest = city.name;
    }
  });
  if (closest && bestKm <= 10) return closest;
  if (closest && bestKm <= 25) return `Near ${closest}`;
  return null;
}

function immediateCheckpointLabel(sample, index, total, originLabel, destLabel) {
  if (sample.placeName) return sample.placeName;
  if (index === 0 && originLabel) return originLabel.split(",")[0];
  if (index === total - 1 && destLabel) return destLabel.split(",")[0];
  const cacheKey = `${sample.latitude.toFixed(2)},${sample.longitude.toFixed(2)}`;
  if (reverseGeoCache.has(cacheKey)) return reverseGeoCache.get(cacheKey);
  return nearestKnownTown(sample.latitude, sample.longitude) || `Checkpoint ${index + 1}`;
}

async function resolveRemotePlaceName(latitude, longitude) {
  const cacheKey = `${latitude.toFixed(2)},${longitude.toFixed(2)}`;
  if (reverseGeoCache.has(cacheKey)) return reverseGeoCache.get(cacheKey);

  const localMatch = nearestKnownTown(latitude, longitude);
  if (localMatch) {
    reverseGeoCache.set(cacheKey, localMatch);
    return localMatch;
  }

  try {
    const url = `https://api.bigdatacloud.net/data/reverse-geocode-client?${new URLSearchParams({
      latitude: latitude.toFixed(4),
      longitude: longitude.toFixed(4),
      localityLanguage: "en",
    })}`;
    const data = await apiJson(url);
    const resolved = data.city || data.locality || data.principalSubdivision || null;
    if (resolved) {
      reverseGeoCache.set(cacheKey, resolved);
    }
    return resolved;
  } catch (_err) {
    return null;
  }
}

async function enrichRouteCheckpointNames(analysis, routeIndex) {
  const route = analysis?.routes?.[routeIndex];
  if (!route || !route.samples) return;

  const total = route.samples.length;
  route.samples.forEach((sample, idx) => {
    sample.placeName = immediateCheckpointLabel(
      sample,
      idx,
      total,
      analysis.originLabel,
      analysis.destinationLabel
    );
  });

  // Lazily resolve any generic "Checkpoint N" labels without blocking UI rendering.
  let updated = false;
  await Promise.all(
    route.samples.map(async (sample, idx) => {
      if (!sample.placeName.startsWith("Checkpoint ")) return;
      const remoteName = await resolveRemotePlaceName(sample.latitude, sample.longitude);
      if (remoteName) {
        sample.placeName = remoteName;
        updated = true;
      }
    })
  );

  if (updated && state.routeAnalysis === analysis && state.selectedRouteIndex === routeIndex) {
    drawRouteComparisonOnMap(analysis, routeIndex);
    renderRouteComparisonCards(analysis, routeIndex);
  }
}

function initMap() {
  state.map = L.map("map", { zoomControl: true }).setView([27.9, 77.6], 8);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: "&copy; OpenStreetMap contributors",
  }).addTo(state.map);

  state.weatherLayer = L.layerGroup().addTo(state.map);
  state.routeLayer = L.layerGroup().addTo(state.map);
  state.journeyLayer = L.layerGroup().addTo(state.map);
}

function activateTab(targetId) {
  const buttons = document.querySelectorAll(".tab");
  const panels = document.querySelectorAll(".panel");
  buttons.forEach((btn) => {
    const active = btn.dataset.tab === targetId;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  panels.forEach((panel) => {
    const match = panel.id === targetId;
    panel.classList.toggle("active", match);
    panel.hidden = !match;
  });
  if (state.map) {
    state.map.invalidateSize();
  }
}

function initTabs() {
  document.querySelectorAll(".tab").forEach((button) => {
    button.addEventListener("click", () => activateTab(button.dataset.tab));
  });
}

function setDefaultDepartureTime() {
  const input = document.getElementById("departure-input");
  if (!input) return;
  const now = new Date();
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
  input.value = now.toISOString().slice(0, 16);
}

async function checkServerHealth() {
  const pill = document.getElementById("server-status");
  try {
    const data = await apiJson("/health");
    if (data.mode === "aws-proxy") {
      pill.textContent = "AWS Proxy Ready";
    } else {
      pill.textContent = data.mode === "local" ? "Local API Ready" : "API Ready";
    }
    pill.className = "status-pill status-ok";
  } catch (_err) {
    pill.textContent = "API Offline";
    pill.className = "status-pill status-error";
  }
}

function renderLocationWeatherAndForecast(place, weatherPayload, forecastPayload) {
  const container = document.getElementById("weather-result");
  const current = weatherPayload.weather || {};
  const meta = riskInfo(current.risk_state);

  state.weatherLayer.clearLayers();
  const marker = L.circleMarker([place.latitude, place.longitude], {
    radius: 11,
    color: "#0f172a",
    weight: 2,
    fillColor: meta.color,
    fillOpacity: 0.92,
  }).addTo(state.weatherLayer);

  const popupNode = createElement("div");
  popupNode.appendChild(createElement("strong", "", place.name));
  popupNode.appendChild(document.createElement("br"));
  popupNode.appendChild(document.createTextNode(`${meta.label} · Visibility: ${formatVisibility(current.visibility)}`));
  marker.bindPopup(popupNode).openPopup();
  state.map.setView([place.latitude, place.longitude], 10);

  const card = createElement("div", "card");
  const header = createElement("div", "card-header");
  const titleWrap = createElement("div");
  titleWrap.appendChild(createElement("h3", "card-title", place.name));
  titleWrap.appendChild(
    createElement(
      "p",
      "card-subtitle",
      `${current.data_kind === "MODEL_FORECAST" ? "Open-Meteo model estimate" : "Visibility status"} · ${formatLocalTime(current.timestamp_iso)}`
    )
  );
  header.appendChild(titleWrap);
  header.appendChild(createRiskBadge(current.risk_state));
  card.appendChild(header);

  const metrics = createElement("div", "metrics-grid");
  const items = [
    ["Visibility", formatVisibility(current.visibility)],
    ["Temperature", typeof current.temperature_2m === "number" ? `${current.temperature_2m.toFixed(1)} °C` : "—"],
    ["Humidity", typeof current.relative_humidity_2m === "number" ? `${Math.round(current.relative_humidity_2m)}%` : "—"],
    ["Wind Speed", typeof current.wind_speed_10m === "number" ? `${current.wind_speed_10m.toFixed(1)} m/s` : "—"],
    ["Dew Point", typeof current.dew_point_2m === "number" ? `${current.dew_point_2m.toFixed(1)} °C` : "—"],
    ["Coordinates", `${place.latitude.toFixed(3)}, ${place.longitude.toFixed(3)}`],
  ];
  items.forEach(([label, value]) => {
    const tile = createElement("div", "metric-tile");
    tile.appendChild(createElement("span", "metric-label", label));
    tile.appendChild(createElement("span", "metric-value", value));
    metrics.appendChild(tile);
  });
  card.appendChild(metrics);

  if (forecastPayload.deterioration_next_hour) {
    card.appendChild(
      createElement("div", "notice notice-warn", "Visibility is forecast to deteriorate during the next hour.")
    );
  }
  if (forecastPayload.potential_improvement_iso) {
    card.appendChild(
      createElement(
        "div",
        "notice notice-good",
        `Conditions may improve around ${formatLocalTime(forecastPayload.potential_improvement_iso)}. Consider delaying departure if possible.`
      )
    );
  }

  card.appendChild(createSafetyBox(current.risk_state));

  const forecastHeading = createElement("p", "card-subtitle", "Next 24 Hours (Hourly Fog Outlook)");
  forecastHeading.style.marginTop = "0.75rem";
  card.appendChild(forecastHeading);

  const list = createElement("div", "forecast-list");
  (forecastPayload.forecast || []).forEach((hour) => {
    const row = createElement("div", "forecast-row");
    const rowRisk = riskInfo(hour.risk_state);
    row.appendChild(createElement("span", "", formatLocalTime(hour.timestamp_iso)));
    row.appendChild(createElement("span", "", formatVisibility(hour.visibility)));

    const riskCell = createElement("span", "forecast-risk");
    const dot = createElement("span", "dot");
    dot.style.backgroundColor = rowRisk.color;
    riskCell.appendChild(dot);
    riskCell.appendChild(document.createTextNode(rowRisk.label));
    row.appendChild(riskCell);
    list.appendChild(row);
  });
  card.appendChild(list);

  container.className = "";
  container.replaceChildren(card);
}

async function loadLocationFog(place) {
  const container = document.getElementById("weather-result");
  container.className = "card empty-state";
  container.textContent = `Fetching visibility & 24h forecast for ${place.name}...`;

  try {
    const query = new URLSearchParams({
      latitude: String(place.latitude),
      longitude: String(place.longitude),
    });
    const [weatherPayload, forecastPayload] = await Promise.all([
      apiJson(`/weather?${query}`),
      apiJson(`/forecast?${query}`),
    ]);
    renderLocationWeatherAndForecast(place, weatherPayload, forecastPayload);
  } catch (error) {
    const errCard = createElement("div", "card error-card", `Unable to load fog data: ${error.message}`);
    container.className = "";
    container.replaceChildren(errCard);
  }
}

function drawSampleMarkers(layer, samples, labelPrefix = "Checkpoint") {
  const markers = [];
  (samples || []).forEach((sample, idx) => {
    const sampleWeather = sample.weather || {};
    const sampleRisk = riskInfo(sampleWeather.risk_state);
    const placeTitle = sample.placeName || `${labelPrefix} ${idx + 1}`;
    const marker = L.circleMarker([sample.latitude, sample.longitude], {
      radius: 8,
      color: "#0f172a",
      weight: 2,
      fillColor: sampleRisk.color,
      fillOpacity: 0.95,
    }).addTo(layer);

    const popup = createElement("div");
    popup.appendChild(createElement("strong", "", `${placeTitle} (${sample.distance_km.toFixed(1)} km)`));
    popup.appendChild(document.createElement("br"));
    popup.appendChild(document.createTextNode(`${sampleRisk.label} · ${formatVisibility(sampleWeather.visibility)}`));
    if (sample.expected_arrival_iso) {
      popup.appendChild(document.createElement("br"));
      popup.appendChild(document.createTextNode(`ETA: ${formatLocalTime(sample.expected_arrival_iso)}`));
    }
    marker.bindPopup(popup);
    markers.push(marker);
  });
  return markers;
}

function drawRouteComparisonOnMap(analysis, selectedIndex) {
  state.routeLayer.clearLayers();
  state.sampleMarkers = [];
  const routes = analysis.routes || [];
  let selectedBounds = null;

  routes.forEach((route, index) => {
    const latLngs = (route.geometry?.coordinates || []).map(([lon, lat]) => [lat, lon]);
    if (!latLngs.length) return;

    const isSelected = index === selectedIndex;
    const worstMeta = riskInfo(route.known_worst_risk || route.risk_state);
    const polyline = L.polyline(latLngs, {
      color: isSelected ? "#38bdf8" : worstMeta.color,
      weight: isSelected ? 6 : 4,
      opacity: isSelected ? 0.95 : 0.45,
      dashArray: isSelected ? null : "6 6",
    }).addTo(state.routeLayer);

    polyline.on("click", () => selectAnalyzedRoute(index));
    if (isSelected) {
      selectedBounds = polyline.getBounds();
    }
  });

  const chosen = routes[selectedIndex];
  if (chosen) {
    state.sampleMarkers = drawSampleMarkers(state.routeLayer, chosen.samples);
  }

  if (selectedBounds && selectedBounds.isValid()) {
    state.map.fitBounds(selectedBounds, { padding: [36, 36] });
  }
}

function selectAnalyzedRoute(index) {
  if (!state.routeAnalysis) return;
  state.selectedRouteIndex = index;
  enrichRouteCheckpointNames(state.routeAnalysis, index);
  drawRouteComparisonOnMap(state.routeAnalysis, index);
  renderRouteComparisonCards(state.routeAnalysis, index);
}

function renderRouteComparisonCards(analysis, selectedIndex) {
  const container = document.getElementById("routes-result");
  const nodes = [];

  if (analysis.advisory) {
    nodes.push(createElement("div", "notice", analysis.advisory));
  }

  (analysis.routes || []).forEach((route, index) => {
    const isSelected = index === selectedIndex;
    const card = createElement("div", `card route-card${isSelected ? " selected" : ""}`);
    card.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      selectAnalyzedRoute(index);
    });

    const header = createElement("div", "card-header");
    const titleWrap = createElement("div");
    titleWrap.appendChild(createElement("h3", "card-title", `Route ${index + 1}${isSelected ? " (Selected)" : ""}`));
    titleWrap.appendChild(
      createElement("p", "card-subtitle", `${route.distance_km.toFixed(1)} km · ${formatDuration(route.duration_mins)}`)
    );
    header.appendChild(titleWrap);

    const badgeRisk = route.risk_state;
    const badgeText =
      route.risk_state === "INSUFFICIENT_DATA" && route.known_worst_risk && route.known_worst_risk !== "INSUFFICIENT_DATA"
        ? `Incomplete (${riskInfo(route.known_worst_risk).label})`
        : riskInfo(badgeRisk).label;
    header.appendChild(createRiskBadge(badgeRisk, badgeText));
    card.appendChild(header);

    const metrics = createElement("div", "metrics-grid");
    const coveragePct = Math.round((route.coverage_fraction || 0) * 100);
    const highRiskPct = Math.round((route.high_risk_sample_fraction || 0) * 100);
    [
      ["Known Worst Risk", riskInfo(route.known_worst_risk).label],
      ["Data Coverage", `${coveragePct}% (${(route.samples || []).length} pts)`],
      ["High/Very High Exposure", `${highRiskPct}% of route`],
      ["Departure", formatLocalTime(analysis.departure_iso)],
    ].forEach(([label, value]) => {
      const tile = createElement("div", "metric-tile");
      tile.appendChild(createElement("span", "metric-label", label));
      tile.appendChild(createElement("span", "metric-value", value));
      metrics.appendChild(tile);
    });
    card.appendChild(metrics);

    if (isSelected) {
      const sectionHeading = createElement("p", "card-subtitle", "Route Sections (Click a checkpoint to inspect)");
      sectionHeading.style.marginTop = "0.7rem";
      card.appendChild(sectionHeading);

      const sectionsList = createElement("div", "sections-list");
      (route.samples || []).forEach((sample, idx) => {
        const sampleWeather = sample.weather || {};
        const sampleRisk = riskInfo(sampleWeather.risk_state);
        const row = createElement("button", "section-row");
        row.type = "button";

        const label = sample.placeName || `Checkpoint ${idx + 1}`;
        const nameCol = createElement("span");
        nameCol.appendChild(createElement("strong", "", label));
        nameCol.appendChild(document.createTextNode(` · ${sample.distance_km.toFixed(0)} km`));

        const visCol = createElement("span", "section-meta", formatVisibility(sampleWeather.visibility));

        const riskCol = createElement("span", "forecast-risk");
        const dot = createElement("span", "dot");
        dot.style.backgroundColor = sampleRisk.color;
        riskCol.appendChild(dot);
        riskCol.appendChild(document.createTextNode(sampleRisk.label));

        row.appendChild(nameCol);
        row.appendChild(visCol);
        row.appendChild(riskCol);

        row.addEventListener("click", (event) => {
          event.stopPropagation();
          const marker = state.sampleMarkers[idx];
          state.map.setView([sample.latitude, sample.longitude], 11);
          if (marker) marker.openPopup();
        });
        sectionsList.appendChild(row);
      });
      card.appendChild(sectionsList);
      card.appendChild(createSafetyBox(route.known_worst_risk || route.risk_state));
    }

    const actions = createElement("div", "route-actions");
    const inspectBtn = createElement("button", "btn-secondary", "View Checkpoints");
    inspectBtn.type = "button";
    inspectBtn.addEventListener("click", () => selectAnalyzedRoute(index));

    const startBtn = createElement("button", "btn-primary", "Start Journey");
    startBtn.type = "button";
    startBtn.addEventListener("click", () => startJourneyFromRoute(index));

    actions.appendChild(inspectBtn);
    actions.appendChild(startBtn);
    card.appendChild(actions);
    nodes.push(card);
  });

  container.replaceChildren(...nodes);
}

function recordAlerts(alerts) {
  const newMessages = [];
  (alerts || []).forEach((item) => {
    if (!item || !item.message || item.status !== "PUBLISHED") return;
    const kind = (item.alert_id || "").split("-")[1] || "ADVISORY";
    state.alertHistory.unshift({
      kind,
      message: item.message,
      time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
    });
    newMessages.push({ kind, message: item.message });
  });
  renderAlertsFeed();
  if (newMessages.length) {
    speakAlert(newMessages[0].message);
    showBrowserNotification(`FogSafe | ${newMessages[0].kind.replace(/_/g, " ")}`, newMessages[0].message);
  }
}

function renderAlertsFeed() {
  const feed = document.getElementById("alerts-feed");
  if (!state.alertHistory.length) {
    feed.replaceChildren(
      createElement("div", "card empty-state", "No alerts triggered yet. Step along the route or enable GPS tracking to check upcoming fog zones.")
    );
    return;
  }

  const cards = state.alertHistory.map((alert) => {
    const isInfo = alert.kind === "DEPARTURE_TIME";
    const card = createElement("div", `card alert-card${isInfo ? " alert-info" : ""}`);
    const meta = createElement("div", "alert-meta");
    meta.appendChild(createElement("span", "", alert.kind.replace(/_/g, " ")));
    meta.appendChild(createElement("span", "", alert.time));
    card.appendChild(meta);
    card.appendChild(createElement("div", "", alert.message));
    return card;
  });
  feed.replaceChildren(...cards);
}

function updateVehicleMarker(lat, lon) {
  if (!state.journeyLayer) return;
  if (!state.vehicleMarker) {
    state.vehicleMarker = L.circleMarker([lat, lon], {
      radius: 10,
      color: "#ffffff",
      weight: 3,
      fillColor: "#38bdf8",
      fillOpacity: 1,
    }).addTo(state.journeyLayer);
  } else {
    state.vehicleMarker.setLatLng([lat, lon]);
  }
  state.vehicleMarker.bindPopup(`<strong>Active Vehicle</strong><br>Progress: ${(state.activeJourney?.progressKm || 0).toFixed(1)} km`);
}

function worstRiskRank(samples) {
  const order = { LOW: 0, MODERATE: 1, HIGH: 2, VERY_HIGH: 3 };
  let worst = "INSUFFICIENT_DATA";
  let bestScore = -1;
  (samples || []).forEach((sample) => {
    const risk = sample?.weather?.risk_state;
    if (risk in order && order[risk] > bestScore) {
      bestScore = order[risk];
      worst = risk;
    }
  });
  return worst;
}

function stopLiveGpsTracking() {
  if (state.gpsWatchId !== null && "geolocation" in navigator) {
    navigator.geolocation.clearWatch(state.gpsWatchId);
  }
  state.gpsWatchId = null;
}

function toggleLiveGpsTracking() {
  if (state.gpsWatchId !== null) {
    stopLiveGpsTracking();
    renderActiveJourneyPanel();
    return;
  }
  if (!("geolocation" in navigator)) {
    renderActiveJourneyPanel("Browser geolocation is unavailable; use the route simulator slider instead.");
    return;
  }

  state.lastGpsSentAt = 0;
  state.lastGpsCoords = null;
  state.gpsWatchId = navigator.geolocation.watchPosition(
    (pos) => {
      const now = Date.now();
      const lat = pos.coords.latitude;
      const lon = pos.coords.longitude;
      const movedKm = state.lastGpsCoords
        ? haversineKm(state.lastGpsCoords.lat, state.lastGpsCoords.lon, lat, lon)
        : Infinity;
      if (now - state.lastGpsSentAt < 15000 && movedKm < 0.1) return;
      state.lastGpsSentAt = now;
      state.lastGpsCoords = { lat, lon };
      postJourneyPosition(lat, lon);
    },
    (err) => {
      stopLiveGpsTracking();
      renderActiveJourneyPanel(`Live GPS stopped (${err.message}). Use the route simulator slider instead.`);
    },
    { enableHighAccuracy: true, maximumAge: 10000, timeout: 10000 }
  );
  renderActiveJourneyPanel();
}

function renderActiveJourneyPanel(errorText) {
  const statusEl = document.getElementById("journey-status");
  const journey = state.activeJourney;
  if (!journey) {
    statusEl.className = "card empty-state";
    statusEl.textContent = "No active journey yet. Compare routes and click Start Journey on one.";
    return;
  }

  const totalKm = journey.route.distance_km || 0;
  const progressKm = journey.progressKm || 0;
  const pct = totalKm > 0 ? Math.min(100, Math.round((progressKm / totalKm) * 100)) : state.drivePercent;
  const currentSamples = journey.aheadSamples || journey.route.samples || [];
  const activeRisk = worstRiskRank(currentSamples);

  const card = createElement("div", "card");
  const header = createElement("div", "card-header");
  const titleWrap = createElement("div");
  titleWrap.appendChild(createElement("h3", "card-title", journey.label || "Active Journey"));
  titleWrap.appendChild(
    createElement("p", "card-subtitle", `ID: ${journey.journey_id.slice(0, 10)}… · ${progressKm.toFixed(1)} / ${totalKm.toFixed(1)} km`)
  );
  header.appendChild(titleWrap);
  header.appendChild(createRiskBadge(activeRisk));
  card.appendChild(header);

  const track = createElement("div", "progress-track");
  const fill = createElement("div", "progress-fill");
  fill.style.width = `${pct}%`;
  track.appendChild(fill);
  card.appendChild(track);

  const sliderRow = createElement("div", "slider-row");
  const sliderLabel = createElement("label", "metric-label", `Simulate Drive Position (${state.drivePercent}% along route)`);
  const slider = createElement("input");
  slider.type = "range";
  slider.min = "0";
  slider.max = "100";
  slider.step = "10";
  slider.value = String(state.drivePercent);
  slider.addEventListener("input", () => {
    state.drivePercent = Number(slider.value);
    sliderLabel.textContent = `Simulate Drive Position (${state.drivePercent}% along route)`;
  });
  slider.addEventListener("change", () => sendSimulatedPosition(state.drivePercent));
  sliderRow.appendChild(sliderLabel);
  sliderRow.appendChild(slider);
  card.appendChild(sliderRow);

  const actions = createElement("div", "route-actions");
  const nextBtn = createElement("button", "btn-primary", "Next Checkpoint (+10%)");
  nextBtn.type = "button";
  nextBtn.disabled = state.drivePercent >= 100;
  nextBtn.addEventListener("click", () => {
    const nextPct = Math.min(100, state.drivePercent + 10);
    sendSimulatedPosition(nextPct);
  });

  const gpsBtn = createElement("button", "btn-secondary", "Check GPS Once");
  gpsBtn.type = "button";
  gpsBtn.addEventListener("click", sendBrowserGpsPosition);

  const watchActive = state.gpsWatchId !== null;
  const watchBtn = createElement(
    "button",
    `btn-secondary${watchActive ? " active-toggle" : ""}`,
    watchActive ? "Stop Live GPS" : "Auto-Track GPS"
  );
  watchBtn.type = "button";
  watchBtn.addEventListener("click", toggleLiveGpsTracking);

  actions.appendChild(nextBtn);
  actions.appendChild(gpsBtn);
  actions.appendChild(watchBtn);
  card.appendChild(actions);

  card.appendChild(createSafetyBox(activeRisk));

  if (errorText) {
    card.appendChild(createElement("div", "notice notice-warn", errorText));
  }

  statusEl.className = "";
  statusEl.replaceChildren(card);
}

async function startJourneyFromRoute(routeIndex) {
  if (!state.routeAnalysis) return;
  stopLiveGpsTracking();
  selectAnalyzedRoute(routeIndex);
  activateTab("journey-panel");

  const statusEl = document.getElementById("journey-status");
  statusEl.className = "card empty-state";
  statusEl.textContent = `Starting journey on Route ${routeIndex + 1}...`;

  try {
    const analysisDeparture = new Date(state.routeAnalysis.departure_iso);
    const now = new Date();
    const safeDeparture = analysisDeparture < now ? now : analysisDeparture;

    const journey = await apiJson("/journeys", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        origin: state.routeAnalysis.origin,
        destination: state.routeAnalysis.destination,
        departure_iso: safeDeparture.toISOString(),
        route_index: routeIndex,
      }),
    });

    const analyzedSamples = state.routeAnalysis.routes?.[routeIndex]?.samples || [];
    if (journey.route?.samples) {
      journey.route.samples.forEach((sample, idx) => {
        if (analyzedSamples[idx]?.placeName) {
          sample.placeName = analyzedSamples[idx].placeName;
        }
      });
    }

    state.activeJourney = {
      ...journey,
      progressKm: 0,
      aheadSamples: journey.route?.samples || [],
      label: `${state.routeAnalysis.originLabel} → ${state.routeAnalysis.destinationLabel}`,
    };
    state.drivePercent = 0;
    state.alertHistory = [];
    state.journeyLayer.clearLayers();
    state.vehicleMarker = null;

    const startCoord = journey.route?.geometry?.coordinates?.[0];
    if (startCoord) {
      updateVehicleMarker(startCoord[1], startCoord[0]);
    }

    if (journey.alert) {
      recordAlerts([journey.alert]);
    } else {
      renderAlertsFeed();
    }
    renderActiveJourneyPanel();
  } catch (error) {
    statusEl.className = "";
    statusEl.replaceChildren(createElement("div", "card error-card", `Could not start journey: ${error.message}`));
  }
}

async function postJourneyPosition(latitude, longitude) {
  const journey = state.activeJourney;
  if (!journey) return;

  try {
    const result = await apiJson(`/journeys/${encodeURIComponent(journey.journey_id)}/position`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        latitude,
        longitude,
        timestamp_iso: new Date().toISOString(),
      }),
    });

    const originalSamples = journey.route?.samples || [];
    const refreshed = (result.samples || []).map((sample) => {
      const match = originalSamples.find((orig) => Math.abs(orig.distance_km - sample.distance_km) < 0.05);
      return match?.placeName ? { ...sample, placeName: match.placeName } : sample;
    });

    journey.progressKm = result.progress_km || 0;
    journey.aheadSamples = refreshed;
    state.journeyLayer.clearLayers();
    state.vehicleMarker = null;
    drawSampleMarkers(state.journeyLayer, refreshed, "Ahead");
    updateVehicleMarker(latitude, longitude);
    state.map.panTo([latitude, longitude]);

    recordAlerts(result.alerts);
    renderActiveJourneyPanel();
  } catch (error) {
    renderActiveJourneyPanel(`Position check failed: ${error.message}`);
  }
}

async function sendSimulatedPosition(percent) {
  const journey = state.activeJourney;
  const coords = journey?.route?.geometry?.coordinates || [];
  if (!coords.length) return;

  state.drivePercent = percent;
  const index = Math.min(coords.length - 1, Math.round(((coords.length - 1) * percent) / 100));
  const [lon, lat] = coords[index];
  await postJourneyPosition(lat, lon);
}

function sendBrowserGpsPosition() {
  if (!("geolocation" in navigator)) {
    renderActiveJourneyPanel("Browser geolocation is unavailable; use the route simulator slider instead.");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (pos) => postJourneyPosition(pos.coords.latitude, pos.coords.longitude),
    (err) => renderActiveJourneyPanel(`GPS unavailable (${err.message}). Use the route simulator slider instead.`),
    { enableHighAccuracy: true, timeout: 5000 }
  );
}

async function handleRouteSubmit(event) {
  event.preventDefault();
  const originText = document.getElementById("origin-query").value.trim();
  const destText = document.getElementById("destination-query").value.trim();
  const departureRaw = document.getElementById("departure-input").value;
  const container = document.getElementById("routes-result");

  container.replaceChildren(createElement("div", "card empty-state", "Geocoding places and analyzing road routes..."));

  try {
    const [originPlace, destPlace] = await Promise.all([geocodePlace(originText), geocodePlace(destText)]);
    const departureDate = departureRaw ? new Date(departureRaw) : new Date();
    if (Number.isNaN(departureDate.getTime())) {
      throw new Error("Please select a valid departure date and time.");
    }

    const analysis = await apiJson("/routes/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        origin: { latitude: originPlace.latitude, longitude: originPlace.longitude },
        destination: { latitude: destPlace.latitude, longitude: destPlace.longitude },
        departure_iso: departureDate.toISOString(),
      }),
    });

    state.routeAnalysis = {
      ...analysis,
      originLabel: originPlace.name,
      destinationLabel: destPlace.name,
    };
    state.selectedRouteIndex = 0;

    enrichRouteCheckpointNames(state.routeAnalysis, 0);
    drawRouteComparisonOnMap(state.routeAnalysis, 0);
    renderRouteComparisonCards(state.routeAnalysis, 0);
  } catch (error) {
    container.replaceChildren(createElement("div", "card error-card", `Route analysis failed: ${error.message}`));
  }
}

function wireForms() {
  document.getElementById("notify-btn")?.addEventListener("click", toggleNotifications);

  document.getElementById("location-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const query = document.getElementById("location-query").value.trim();
    const container = document.getElementById("weather-result");
    try {
      container.className = "card empty-state";
      container.textContent = `Searching for "${query}"...`;
      const place = await geocodePlace(query);
      await loadLocationFog(place);
    } catch (error) {
      const errCard = createElement("div", "card error-card", error.message);
      container.className = "";
      container.replaceChildren(errCard);
    }
  });

  document.querySelectorAll(".btn-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.getElementById("location-query").value = chip.dataset.name;
      loadLocationFog({
        name: chip.dataset.name,
        latitude: Number(chip.dataset.lat),
        longitude: Number(chip.dataset.lon),
      });
    });
  });

  document.getElementById("route-form")?.addEventListener("submit", handleRouteSubmit);
}

document.addEventListener("DOMContentLoaded", () => {
  initMap();
  initTabs();
  setDefaultDepartureTime();
  syncNotificationButton();
  wireForms();
  checkServerHealth();
});
