
const DATA_URL = "data/public/intelligence.json";
const PAGE_SIZE = 50;
const SEARCH_DELAY = 180;

const map = L.map("map", {
  worldCopyJump: true,
  preferCanvas: true,
  zoomControl: true
}).setView([20, 0], 2);

L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 8,
  updateWhenIdle: true,
  keepBuffer: 2,
  attribution: "&copy; OpenStreetMap contributors"
}).addTo(map);

const elements = {
  articles: document.getElementById("articles"),
  claims: document.getElementById("claims"),
  comparisons: document.getElementById("comparisons"),
  conflicts: document.getElementById("conflicts"),
  updated: document.getElementById("updated"),
  search: document.getElementById("search"),
  list: document.getElementById("claim-list")
};

let dataset = {
  claims: [],
  articles: []
};

let filteredClaims = [];
let filter = "all";
let currentPage = 1;
let searchTimer = null;
let markerLayer = L.layerGroup().addTo(map);

const numberFormat = new Intl.NumberFormat("en");

const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;"
})[character]);

function safeURL(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:"
      ? url.href
      : "";
  } catch {
    return "";
  }
}

function updateStats() {
  elements.articles.textContent = numberFormat.format(dataset.articles_analyzed ?? dataset.articles.length);
  elements.claims.textContent = numberFormat.format(dataset.claims_extracted ?? dataset.claims.length);
  elements.comparisons.textContent = numberFormat.format(dataset.comparisons ?? 0);
  elements.conflicts.textContent = numberFormat.format(dataset.potential_contradictions ?? 0);

  const date = dataset.generated_at
    ? new Date(dataset.generated_at)
    : null;

  elements.updated.textContent = "Last update: " +
    (date && !Number.isNaN(date.getTime())
      ? date.toLocaleString()
      : "unknown");
}

function updateMap() {
  markerLayer.clearLayers();

  const locations = new Map();

  for (const claim of dataset.claims) {
    const location = claim.location;

    if (
      !location ||
      !Number.isFinite(Number(location.lat)) ||
      !Number.isFinite(Number(location.lon))
    ) continue;

    const name = String(location.name || "Unknown");
    const key = name.toLowerCase();

    if (!locations.has(key)) {
      locations.set(key, {
        name,
        lat: Number(location.lat),
        lon: Number(location.lon),
        count: 0
      });
    }

    locations.get(key).count++;
  }

  const markers = [];

  for (const location of locations.values()) {
    const marker = L.marker([location.lat, location.lon]);

    marker.bindPopup(
      `<strong>${escapeHTML(location.name)}</strong><br>${numberFormat.format(location.count)} related claims`
    );

    markers.push(marker);
  }

  markerLayer.addLayer(L.featureGroup(markers));
}

function getFilteredClaims() {
  const query = elements.search.value.trim().toLowerCase();

  filteredClaims = dataset.claims.filter(claim => {
    if (filter !== "all" && claim.decision !== filter) {
      return false;
    }

    if (!query) return true;

    const searchable = [
      claim.text,
      claim.source,
      claim.domain,
      claim.reason,
      claim.date
    ].join(" ").toLowerCase();

    return searchable.includes(query);
  });

  currentPage = 1;
  render();
}

function createClaimHTML(claim) {
  const decision = String(claim.decision || "review_required");
  const sourceURL = safeURL(claim.url);
  const confidence = Math.round(
    Math.max(0, Math.min(1, Number(claim.confidence) || 0)) * 100
  );

  return `
    <article class="claim">
      <span class="status ${escapeHTML(decision)}">${escapeHTML(decision.replaceAll("_", " "))}</span>
      <p>${escapeHTML(claim.text)}</p>
      <div class="meta">
        <span>${escapeHTML(claim.source || "Unknown source")}</span>
        <span>${escapeHTML(claim.date || "Date unavailable")}</span>
        <span>Score: ${confidence}%</span>
        <span>${escapeHTML(claim.reason || "No additional information")}</span>
        ${sourceURL ? `<a href="${escapeHTML(sourceURL)}" target="_blank" rel="noopener noreferrer">Original source</a>` : ""}
      </div>
    </article>
  `;
}

function renderPagination(totalPages) {
  if (totalPages <= 1) return "";

  const start = Math.max(1, currentPage - 2);
  const end = Math.min(totalPages, currentPage + 2);

  let html = `<nav class="pagination" aria-label="Claims pagination">`;

  html += `<button type="button" data-page="${currentPage - 1}" ${currentPage === 1 ? "disabled" : ""}>Previous</button>`;

  for (let page = start; page <= end; page++) {
    html += `
      <button
        type="button"
        data-page="${page}"
        class="${page === currentPage ? "active" : ""}"
        ${page === currentPage ? 'aria-current="page"' : ""}
      >${page}</button>
    `;
  }

  html += `<button type="button" data-page="${currentPage + 1}" ${currentPage === totalPages ? "disabled" : ""}>Next</button>`;
  html += `</nav>`;

  return html;
}

function render() {
  const total = filteredClaims.length;
  const totalPages = Math.ceil(total / PAGE_SIZE);

  if (total === 0) {
    elements.list.innerHTML = "<p>No matching claims.</p>";
    return;
  }

  currentPage = Math.min(Math.max(1, currentPage), totalPages);

  const start = (currentPage - 1) * PAGE_SIZE;
  const visible = filteredClaims.slice(start, start + PAGE_SIZE);

  elements.list.innerHTML =
    `<div class="results-count">${numberFormat.format(total)} matching claims</div>` +
    visible.map(createClaimHTML).join("") +
    renderPagination(totalPages);
}

function showError(message) {
  elements.list.textContent = message;
}

async function load() {
  try {
    const response = await fetch(DATA_URL);

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const data = await response.json();

    if (!data || !Array.isArray(data.claims)) {
      throw new Error("Invalid intelligence dataset");
    }

    dataset = {
      ...data,
      claims: data.claims,
      articles: Array.isArray(data.articles) ? data.articles : []
    };

    updateStats();
    updateMap();
    getFilteredClaims();

  } catch (error) {
    console.error("DPWM data loading failed:", error);
    showError("Intelligence data is unavailable. Please try again later.");
  }
}

document.querySelectorAll("[data-filter]").forEach(button => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-filter]").forEach(item => {
      item.classList.toggle("active", item === button);
    });

    filter = button.dataset.filter;
    getFilteredClaims();
  });
});

elements.search.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(getFilteredClaims, SEARCH_DELAY);
});

elements.list.addEventListener("click", event => {
  const button = event.target.closest("[data-page]");

  if (!button || button.disabled) return;

  const page = Number(button.dataset.page);

  if (!Number.isInteger(page)) return;

  currentPage = page;
  render();

  elements.list.scrollIntoView({
    behavior: "smooth",
    block: "start"
  });
});

load();
