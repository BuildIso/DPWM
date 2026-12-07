const map = L.map("map", {worldCopyJump:true}).setView([20,0],2);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom:8,
  attribution:"&copy; OpenStreetMap contributors"
}).addTo(map);

let dataset = {claims:[],articles:[]};
let filter = "all";

const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
})[c]);

function render() {
  const query = document.getElementById("search").value.toLowerCase();
  const claims = dataset.claims.filter(claim =>
    (filter === "all" || claim.decision === filter) &&
    (claim.text + " " + claim.source + " " + claim.domain).toLowerCase().includes(query)
  );

  document.getElementById("claim-list").innerHTML = claims.length
    ? claims.map(claim => `
      <article class="claim">
        <span class="status ${escapeHTML(claim.decision)}">${escapeHTML((claim.decision || "").replaceAll("_"," "))}</span>
        <p>${escapeHTML(claim.text)}</p>
        <div class="meta">
          <span>${escapeHTML(claim.source)}</span>
          <span>${escapeHTML(claim.date || "Date unavailable")}</span>
          <span>Score: ${Math.round((claim.confidence || 0)*100)}%</span>
          <span>${escapeHTML(claim.reason)}</span>
          <a href="${escapeHTML(claim.url)}" target="_blank" rel="noopener noreferrer">Original source</a>
        </div>
      </article>`).join("")
    : "<p>No matching claims.</p>";
}

async function load() {
  try {
    const response = await fetch("data/public/intelligence.json",{cache:"no-store"});
    if (!response.ok) throw new Error("Data unavailable");
    dataset = await response.json();

    document.getElementById("articles").textContent = dataset.articles_analyzed ?? 0;
    document.getElementById("claims").textContent = dataset.claims_extracted ?? 0;
    document.getElementById("comparisons").textContent = dataset.comparisons ?? 0;
    document.getElementById("conflicts").textContent = dataset.potential_contradictions ?? 0;
    document.getElementById("updated").textContent = "Last update: " + (dataset.generated_at || "unknown");

    const locations = new Map();

    for (const claim of dataset.claims || []) {
      if (claim.location && claim.location.lat != null && claim.location.lon != null) {
        const name = claim.location.name;
        if (!locations.has(name)) locations.set(name,[]);
        locations.get(name).push(claim);
      }
    }

    for (const [name, claims] of locations) {
      L.marker([claims[0].location.lat,claims[0].location.lon])
        .addTo(map)
        .bindPopup(`<strong>${escapeHTML(name)}</strong><br>${claims.length} related claims`);
    }

    render();
  } catch (error) {
    document.getElementById("claim-list").textContent =
      "Intelligence data is not available yet. Run the workflow first.";
  }
}

document.querySelectorAll("[data-filter]").forEach(button => {
  button.addEventListener("click",() => {
    document.querySelectorAll("[data-filter]").forEach(item => item.classList.remove("active"));
    button.classList.add("active");
    filter = button.dataset.filter;
    render();
  });
});

document.getElementById("search").addEventListener("input",render);
load();
