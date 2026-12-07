const PAGE_SIZE = 30;
const DATA_URL = "data/public/intelligence.json";

const map = L.map("map", {
  worldCopyJump: true,
  preferCanvas: true,
  zoomControl: true
}).setView([20, 0], 2);

L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 8,
  attribution: "&copy; OpenStreetMap contributors"
}).addTo(map);

const state = {
  dataset: {claims: [], articles: []},
  filter: "all",
  query: "",
  page: 1,
  markers: []
};

const elements = {
  articles: document.getElementById("articles"),
  claims: document.getElementById("claims"),
  comparisons: document.getElementById("comparisons"),
  conflicts: document.getElementById("conflicts"),
  updated: document.getElementById("updated"),
  list: document.getElementById("claim-list"),
  search: document.getElementById("search"),
  resultCount: document.getElementById("result-count"),
  pageInfo: document.getElementById("page-info"),
  previous: document.getElementById("previous"),
  next: document.getElementById("next")
};

const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;"
})[character]);

const formatNumber = value => Number(value || 0).toLocaleString("en-US");

function safeSourceUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch {
    return "";
  }
}

function getFilteredClaims() {
  const query = state.query.trim().toLowerCase();

  return state.dataset.claims.filter(claim => {
    const decision = claim.decision || "review_required";

    if (state.filter !== "all" && decision !== state.filter) {
      return false;
    }

    if (!query) {
      return true;
    }

    const searchable = [
      claim.text,
      claim.source,
      claim.domain,
      claim.reason,
      ...(claim.entities || [])
    ].join(" ").toLowerCase();

    return searchable.includes(query);
  });
}

function renderClaims() {
  const claims = getFilteredClaims();
  const totalPages = Math.max(1, Math.ceil(claims.length / PAGE_SIZE));

  state.page = Math.min(state.page, totalPages);

  const start = (state.page - 1) * PAGE_SIZE;
  const visible = claims.slice(start, start + PAGE_SIZE);

  elements.resultCount.textContent = `${formatNumber(claims.length)} matching claims`;

  if (!visible.length) {
    elements.list.innerHTML = "<p>No matching claims.</p>";
  } else {
    elements.list.innerHTML = visible.map(claim => {
      const decision = ["flagged", "corroborated", "review_required"].includes(claim.decision)
        ? claim.decision
        : "review_required";

      const url = safeSourceUrl(claim.url);
      const score = Math.round(Math.max(0, Math.min(1, Number(claim.confidence) || 0)) * 100);

      return `
        <article class="claim">
          <span class="status ${decision}">${escapeHTML(decision.replaceAll("_", " "))}</span>
          <p>${escapeHTML(claim.text)}</p>
          <div class="meta">
            <span>${escapeHTML(claim.source || "Unknown source")}</span>
            <span>${escapeHTML(claim.date || "Date unavailable")}</span>
            <span>Quality score: ${score}%</span>
            <span>${escapeHTML(claim.reason || "No comparison details")}</span>
            ${url ? `<a href="${escapeHTML(url)}" target="_blank" rel="noopener noreferrer">Original source</a>` : ""}
          </div>
        </article>
      `;
    }).join("");
  }

  elements.pageInfo.textContent = `Page ${state.page} of ${totalPages}`;
  elements.previous.disabled = state.page <= 1;
  elements.next.disabled = state.page >= totalPages;
}

function renderStats() {
  const data = state.dataset;

  elements.articles.textContent = formatNumber(data.articles_analyzed);
  elements.claims.textContent = formatNumber(data.claims_extracted);
  elements.comparisons.textContent = formatNumber(data.comparisons);
  elements.conflicts.textContent = formatNumber(data.potential_contradictions);

  const generated = data.generated_at
    ? new Date(data.generated_at)
    : null;

  elements.updated.textContent = generated && !Number.isNaN(generated.getTime())
    ? `Last update: ${generated.toLocaleString()}`
    : "Last update: unavailable";
}

function renderMap() {
  for (const marker of state.markers) {
    map.removeLayer(marker);
  }

  state.markers = [];

  const locations = new Map();

  for (const claim of state.dataset.claims) {
    const location = claim.location;

    if (!location || !Number.isFinite(Number(location.lat)) || !Number.isFinite(Number(location.lon))) {
      continue;
    }

    const key = String(location.name || "Unknown");
    const entry = locations.get(key) || {
      name: key,
      lat: Number(location.lat),
      lon: Number(location.lon),
      total: 0,
      flagged: 0,
      corroborated: 0
    };

    entry.total += 1;

    if (claim.decision === "flagged") {
      entry.flagged += 1;
    }

    if (claim.decision === "corroborated") {
      entry.corroborated += 1;
    }

    locations.set(key, entry);
  }

  for (const location of locations.values()) {
    const marker = L.circleMarker([location.lat, location.lon], {
      radius: Math.min(18, 6 + Math.sqrt(location.total)),
      color: "#91b8e8",
      fillColor: location.flagged ? "#d97770" : "#6b9fce",
      fillOpacity: 0.75,
      weight: 1
    });

    marker.bindPopup(`
      <strong>${escapeHTML(location.name)}</strong><br>
      ${formatNumber(location.total)} related claims<br>
      ${formatNumber(location.corroborated)} cross-source matches<br>
      ${formatNumber(location.flagged)} potential conflicts
    `);

    marker.addTo(map);
    state.markers.push(marker);
  }
}

async function load() {
  elements.list.textContent = "Loading intelligence data...";

  try {
    const response = await fetch(`${DATA_URL}?v=${Date.now()}`, {
      cache: "no-store"
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const data = await response.json();

    if (!data || !Array.isArray(data.claims)) {
      throw new Error("Invalid intelligence dataset");
    }

    state.dataset = {
      ...data,
      claims: data.claims,
      articles: Array.isArray(data.articles) ? data.articles : []
    };

    renderStats();
    renderMap();
    renderClaims();
  } catch (error) {
    elements.list.textContent = "Intelligence data is currently unavailable. Check the latest workflow run.";
    elements.resultCount.textContent = "Data unavailable";
    console.error("DPWM loading error:", error);
  }
}

document.querySelectorAll("[data-filter]").forEach(button => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-filter]").forEach(item => item.classList.remove("active"));
    button.classList.add("active");
    state.filter = button.dataset.filter;
    state.page = 1;
    renderClaims();
  });
});

elements.search.addEventListener("input", () => {
  state.query = elements.search.value;
  state.page = 1;
  renderClaims();
});

elements.previous.addEventListener("click", () => {
  state.page = Math.max(1, state.page - 1);
  renderClaims();
});

elements.next.addEventListener("click", () => {
  state.page += 1;
  renderClaims();
});

load();
