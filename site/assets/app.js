const state = {
  claims: [],
  map: null,
  markers: [],
  filtered: []
};

const elements = {
  search: document.getElementById("search"),
  category: document.getElementById("category"),
  list: document.getElementById("claims-list"),
  resultCount: document.getElementById("result-count"),
  status: document.getElementById("data-status"),
  modal: document.getElementById("detail-modal"),
  detail: document.getElementById("detail-content")
};

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

function initializeMap() {
  state.map = L.map("map", {
    zoomControl: true,
    worldCopyJump: true
  }).setView([25, 0], 2);

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
  }).addTo(state.map);
}

function updateStatistics() {
  const sources = new Set(state.claims.flatMap(claim =>
    (claim.sources || []).map(source => source.id || source.url)
  ));

  const topics = new Set(state.claims.map(claim => claim.topic).filter(Boolean));
  const regions = new Set(state.claims.map(claim => claim.region).filter(Boolean));

  document.getElementById("claim-count").textContent = state.claims.length;
  document.getElementById("source-count").textContent = sources.size;
  document.getElementById("topic-count").textContent = topics.size;
  document.getElementById("region-count").textContent = regions.size;
}

function renderClaims() {
  const query = elements.search.value.toLowerCase().trim();
  const category = elements.category.value;

  state.filtered = state.claims.filter(claim => {
    const searchable = [
      claim.title,
      claim.description,
      claim.topic,
      claim.region,
      ...(claim.positions || []).map(position => position.text)
    ].join(" ").toLowerCase();

    return searchable.includes(query) &&
      (!category || claim.category === category);
  });

  elements.resultCount.textContent = state.filtered.length;

  elements.list.innerHTML = state.filtered.length
    ? state.filtered.map(claim => `
      <article class="claim-item" data-id="${escapeHTML(claim.id)}">
        <div class="claim-meta">
          <span class="tag">${escapeHTML(claim.category)}</span>
          <span>${escapeHTML(claim.date || "Undated")}</span>
        </div>
        <h4>${escapeHTML(claim.title)}</h4>
        <p>${escapeHTML(claim.region || "Global")} · ${escapeHTML(claim.topic || "Unclassified")}</p>
      </article>
    `).join("")
    : '<div class="empty-state">No matching records. New documented claims will appear here when available.</div>';

  document.querySelectorAll(".claim-item").forEach(item => {
    item.addEventListener("click", () => openClaim(item.dataset.id));
  });

  renderMarkers();
}

function renderMarkers() {
  state.markers.forEach(marker => marker.remove());
  state.markers = [];

  state.filtered.forEach(claim => {
    const lat = Number(claim.location?.latitude);
    const lng = Number(claim.location?.longitude);

    if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;
    if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return;

    const marker = L.circleMarker([lat, lng], {
      radius: 7,
      color: "#b9d1f6",
      fillColor: "#82a9e8",
      fillOpacity: 0.8,
      weight: 1
    }).addTo(state.map);

    marker.bindTooltip(escapeHTML(claim.title));
    marker.on("click", () => openClaim(claim.id));
    state.markers.push(marker);
  });
}

function openClaim(id) {
  const claim = state.claims.find(item => item.id === id);
  if (!claim) return;

  const positions = (claim.positions || []).map(position => `
    <div class="detail-source">
      <span class="tag">${escapeHTML(position.label || "Claim")}</span>
      <p>${escapeHTML(position.text)}</p>
      <p>${escapeHTML(position.evidence_summary || "No evidence summary provided.")}</p>
    </div>
  `).join("");

  const sources = (claim.sources || []).map(source => `
    <div class="detail-source">
      <strong>${escapeHTML(source.name)}</strong>
      <p>${escapeHTML(source.description || "Referenced information source.")}</p>
      <a href="${escapeHTML(source.url)}" target="_blank" rel="noopener noreferrer">Open original source ↗</a>
    </div>
  `).join("");

  elements.detail.innerHTML = `
    <div class="eyebrow">${escapeHTML(claim.category)}</div>
    <h2>${escapeHTML(claim.title)}</h2>
    <p>${escapeHTML(claim.description)}</p>
    <p class="claim-meta">${escapeHTML(claim.region)} · ${escapeHTML(claim.date)}</p>
    <h3>Documented positions</h3>
    ${positions || "<p>No positions documented.</p>"}
    <h3>Original references</h3>
    ${sources || "<p>No references available.</p>"}
    <p class="claim-meta">Record ID: ${escapeHTML(claim.id)}</p>
  `;

  elements.modal.hidden = false;
}

async function loadData() {
  try {
    const response = await fetch("data/claims.json");
    if (!response.ok) throw new Error("Unable to load claims");

    const data = await response.json();
    if (!Array.isArray(data.claims)) throw new Error("Invalid claims format");

    state.claims = data.claims;
    updateStatistics();
    renderClaims();
    elements.status.textContent = "Data loaded";
  } catch (error) {
    elements.status.textContent = "Data unavailable";
    elements.list.innerHTML = '<div class="empty-state">The data collection could not be loaded. Please try again later.</div>';
    console.error(error);
  }
}

elements.search.addEventListener("input", renderClaims);
elements.category.addEventListener("change", renderClaims);

document.getElementById("close-modal").addEventListener("click", () => {
  elements.modal.hidden = true;
});

elements.modal.addEventListener("click", event => {
  if (event.target === elements.modal) elements.modal.hidden = true;
});

initializeMap();
loadData();
