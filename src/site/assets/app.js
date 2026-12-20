const state = {
  meta: null,
  cache: new Map(),
  route: "changes",
  reportCadence: "daily",
  reportPeriod: "latest",
  historyMonth: "",
  historyDate: "",
  historySearch: "",
  historyLikedOnly: false,
  historyDiscoveryOnly: false,
  radarTab: "home",
  radarSlug: "",
  radarNewOnly: false,
  radarShowAllShelves: false,
  tasteWindow: "30d",
  artistSearch: "",
  artistGenre: "",
  artistEra: "",
  artistSort: "plays",
};

const appEl = document.getElementById("app");
const metaEl = document.getElementById("masthead-meta");
const footerStatsEl = document.getElementById("footer-stats");

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString();
}

function fmtCount(n, singular, plural = `${singular}s`) {
  return `${fmtNum(n)} ${Number(n) === 1 ? singular : plural}`;
}

function byline(text) {
  const val = String(text ?? "").trim();
  return val ? ` <span class="muted">— ${esc(val)}</span>` : "";
}

function fmtHours(seconds) {
  const hrs = (Number(seconds) || 0) / 3600;
  return hrs >= 10 ? `${Math.round(hrs)}h` : `${hrs.toFixed(1)}h`;
}

function ytmUrl(id, type = "Song") {
  if (!id) return "";
  if (id.startsWith("MPRE") || id.startsWith("UC") || id.startsWith("FEmusic") || type === "Album" || type === "Artist") {
    return `https://music.youtube.com/browse/${encodeURIComponent(id)}`;
  }
  if (id.startsWith("VL") || id.startsWith("PL") || id.startsWith("RD") || type === "Playlist") {
    const listId = id.startsWith("VL") ? id.slice(2) : id;
    return `https://music.youtube.com/playlist?list=${encodeURIComponent(listId)}`;
  }
  return `https://music.youtube.com/watch?v=${encodeURIComponent(id)}`;
}

function linkedTitle(title, id, type = "Song") {
  const label = esc(title || "Untitled");
  const url = ytmUrl(id, type);
  if (!url) return `<span class="ledger-title">${label}</span>`;
  return `<a class="ledger-title" href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
}

function formatDayHeading(isoDate) {
  if (!isoDate) return "";
  const dt = new Date(`${isoDate}T12:00:00Z`);
  if (Number.isNaN(dt.getTime())) return esc(isoDate);
  return dt.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

async function fetchJson(path) {
  if (state.cache.has(path)) return state.cache.get(path);
  const res = await fetch(path);
  if (!res.ok) throw new Error(`Failed to load ${path} (${res.status})`);
  const data = await res.json();
  state.cache.set(path, data);
  return data;
}

async function fetchText(path) {
  if (state.cache.has(path)) return state.cache.get(path);
  const res = await fetch(path);
  if (!res.ok) throw new Error(`Failed to load ${path} (${res.status})`);
  const text = await res.text();
  state.cache.set(path, text);
  return text;
}

function updateNav() {
  for (const link of document.querySelectorAll(".primary-nav a")) {
    const active = link.dataset.route === state.route;
    if (active) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }
}

function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [segment = "", query = ""] = raw.split("?");
  const params = new URLSearchParams(query);
  const valid = new Set(["changes", "reports", "history", "radar", "taste", "artists"]);
  state.route = valid.has(segment) ? segment : "changes";
  if (state.route === "history") {
    state.historySearch = params.get("artist") ?? "";
    const dateParam = params.get("date") || "";
    state.historyDate = dateParam;
    if (dateParam) {
      state.historyMonth = dateParam.slice(0, 7);
    }
  }
}

function renderMasthead() {
  const { meta } = state;
  if (!meta) return;
  const updated = meta.generated_at ? meta.generated_at.slice(0, 10) : "";
  const c = meta.counts || {};
  metaEl.textContent = `Updated ${updated} · ${fmtNum(c.total_plays)} plays · ${fmtNum(c.total_likes)} likes`;
  footerStatsEl.textContent = `${fmtNum(c.total_artists)} artists · ${fmtNum(c.total_milestones)} milestones · ${fmtNum(c.total_radar_hits)} radar hits`;
}

function renderRecShelves(shelves) {
  return shelves
    .map(
      (shelf) => `<div class="rec-shelf-group">
        <p class="rec-shelf-heading">${esc(shelf.label)} · ${fmtNum(shelf.total)}</p>
        <ul class="ledger-list">
          ${(shelf.items || [])
            .map(
              (r) => `<li class="ledger-item">
                <span class="ledger-main">${linkedTitle(r.title, r.id, r.type)}${byline(r.artists)}${r.new_artist ? `<span class="tag-inline">New artist</span>` : ""}${r.extra_shelves ? `<span class="tag-subtle">+${fmtCount(r.extra_shelves, "shelf", "shelves")}</span>` : ""}</span>
              </li>`,
            )
            .join("")}
        </ul>
      </div>`,
    )
    .join("");
}

async function renderChanges() {
  const data = await fetchJson("data/changes.json");
  const days = data.days || [];
  if (!days.length) {
    appEl.innerHTML = `<div class="page-header"><h1>Changes</h1></div><p class="status-msg">No recent activity found.</p>`;
    return;
  }

  const blocks = days
    .map((day, idx) => {
      const coreCount = day.core_rec_count || 0;
      const otherCount = day.other_rec_count || 0;
      const totalRecs = coreCount + otherCount;
      const summaryParts = [];
      if (day.play_count) summaryParts.push(fmtCount(day.play_count, "play"));
      if (day.likes?.length) summaryParts.push(`${fmtNum(day.likes.length)} liked`);
      if (totalRecs) summaryParts.push(fmtCount(totalRecs, "new rec"));
      if (day.milestones?.length) summaryParts.push(fmtCount(day.milestones.length, "milestone"));
      if (day.badges?.length) summaryParts.push(fmtCount(day.badges.length, "badge"));

      const likesHtml = day.likes?.length
        ? `<div class="day-group">
            <p class="section-label">Liked</p>
            <ul class="ledger-list">
              ${day.likes
                .map(
                  (t) => `<li class="ledger-item">
                    <span class="ledger-main">${linkedTitle(t.title, t.videoId)}${byline(t.artists)}</span>
                    <span class="ledger-meta">${esc(t.duration || "")}</span>
                  </li>`,
                )
                .join("")}
            </ul>
          </div>`
        : "";

      const badgesHtml = day.badges?.length
        ? `<div class="day-group">
            <p class="section-label">Badges</p>
            <ul class="ledger-list">
              ${day.badges
                .map(
                  (b) => `<li class="ledger-item">
                    <span class="ledger-main"><strong>${esc(b.badge)}</strong>${byline(b.detail)}</span>
                  </li>`,
                )
                .join("")}
            </ul>
          </div>`
        : "";

      const milestonesHtml = day.milestones?.length
        ? `<div class="day-group">
            <p class="section-label">Milestones</p>
            <ul class="ledger-list">
              ${day.milestones
                .slice(0, 12)
                .map(
                  (m) => `<li class="ledger-item">
                    <span class="ledger-main">${esc(m.entity)} <span class="tag-subtle">${esc(String(m.category).replaceAll("_", " "))}</span></span>
                    <span class="ledger-meta">${typeof m.threshold === "number" ? fmtNum(m.threshold) : esc(m.threshold ?? "")}</span>
                  </li>`,
                )
                .join("")}
            </ul>
          </div>`
        : "";

      const coreRecsHtml = day.core_rec_shelves?.length
        ? `<div class="day-group">
            <details class="day-details"${idx === 0 ? " open" : ""}>
              <summary>Core discovery (${fmtNum(coreCount)} across ${fmtCount(day.core_rec_shelves.length, "shelf", "shelves")})</summary>
              ${renderRecShelves(day.core_rec_shelves)}
            </details>
          </div>`
        : "";

      const otherRecsHtml = day.other_rec_shelves?.length
        ? `<div class="day-group">
            <details class="day-details">
              <summary>Other home shelves (${fmtNum(otherCount)} across ${fmtCount(day.other_rec_shelves.length, "shelf", "shelves")})</summary>
              ${renderRecShelves(day.other_rec_shelves)}
            </details>
          </div>`
        : "";

      const recsHtml = coreRecsHtml + otherRecsHtml;

      const playsHtml = day.plays?.length
        ? `<div class="day-group">
            <details class="day-details"${idx === 0 ? " open" : ""}>
              <summary>Plays (${fmtNum(day.play_count)} total · ${fmtNum(day.plays.length)} unique shown)</summary>
              <ul class="ledger-list">
                ${day.plays
                  .slice(0, 40)
                  .map(
                    (p) => `<li class="ledger-item">
                      <span class="ledger-main">${linkedTitle(p.title, p.videoId)}${byline(p.artists)}${p.liked ? `<span class="tag-inline">Liked</span>` : ""}</span>
                      <span class="ledger-meta">${p.count > 1 ? `${p.count}× · ` : ""}${esc(p.duration || "")}</span>
                    </li>`,
                  )
                  .join("")}
              </ul>
            </details>
          </div>`
        : "";

      return `<section class="day-block${idx > 2 ? " deferred" : ""}">
        <div class="day-header">
          <h2>${formatDayHeading(day.date)}</h2>
          <span class="day-summary">${summaryParts.join(" · ")}</span>
        </div>
        ${playsHtml}${likesHtml}${badgesHtml}${milestonesHtml}${recsHtml}
      </section>`;
    })
    .join("");

  appEl.innerHTML = `
    <div class="page-header">
      <h1>Changes</h1>
      <p class="page-subtitle">Daily listening ledger — plays, likes, new recommendations, and milestones collapsed by calendar day.</p>
    </div>
    ${blocks}
  `;
}

async function renderReports() {
  const issues = state.meta.issues || {};
  const cadenceList = issues[state.reportCadence] || [];
  if (!cadenceList.some((e) => e.period === state.reportPeriod)) {
    state.reportPeriod = cadenceList[0]?.period || "";
  }
  const activeEntry = cadenceList.find((e) => e.period === state.reportPeriod);
  const bodyHtml = activeEntry
    ? await fetchText(activeEntry.path)
    : `<p class="status-msg">No ${esc(state.reportCadence)} reports available yet.</p>`;

  const playlist = state.meta.playlist || {};
  const playlistHtml = playlist.url
    ? `<div class="playlist-note">
        <p class="section-label">Daily Radar Playlist</p>
        <a href="${esc(playlist.url)}" target="_blank" rel="noopener noreferrer">Open on YouTube Music</a>
        <div class="mono muted" style="font-size:0.74rem;margin-top:0.25rem;">${fmtNum(playlist.track_count)} tracks</div>
      </div>`
    : "";

  appEl.innerHTML = `
    <div class="page-header">
      <h1>Reports</h1>
      <p class="page-subtitle">Daily, weekly, and monthly listening notes in plain editorial type.</p>
    </div>
    <div class="report-layout">
      <aside class="report-sidebar">
        <p class="section-label">Cadence</p>
        <div class="chip-group" style="margin-bottom:1rem;">
          ${["daily", "weekly", "monthly"]
            .map(
              (c) =>
                `<button type="button" class="chip" data-cadence="${c}" aria-pressed="${state.reportCadence === c}">${c[0].toUpperCase() + c.slice(1)}</button>`,
            )
            .join("")}
        </div>
        <p class="section-label">Issue</p>
        <select class="select" id="report-period-select" style="inline-size:100%;" aria-label="Select report issue">
          ${cadenceList
            .map(
              (e) =>
                `<option value="${esc(e.period)}"${e.period === state.reportPeriod ? " selected" : ""}>${esc(e.label)}</option>`,
            )
            .join("")}
        </select>
        ${playlistHtml}
      </aside>
      <article class="prose">${bodyHtml}</article>
    </div>
  `;

  for (const btn of appEl.querySelectorAll("[data-cadence]")) {
    btn.addEventListener("click", () => {
      state.reportCadence = btn.dataset.cadence;
      state.reportPeriod = "latest";
      renderReports();
    });
  }
  const sel = document.getElementById("report-period-select");
  if (sel) {
    sel.addEventListener("change", () => {
      state.reportPeriod = sel.value;
      renderReports();
    });
  }
}

function renderHeatmapSvg(series, selectedDate) {
  if (!series.length) return "";
  const cell = 11;
  const gap = 3;
  const step = cell + gap;
  const maxCount = Math.max(1, ...series.map((d) => d.count));

  const firstDt = new Date(`${series[0].date}T12:00:00Z`);
  const startDow = firstDt.getUTCDay();
  const weeks = Math.ceil((series.length + startDow) / 7);
  const width = weeks * step + 4;
  const height = 7 * step + 4;

  const colorFor = (count) => {
    if (!count) return "var(--heat-0)";
    const ratio = count / maxCount;
    if (ratio < 0.25) return "var(--heat-1)";
    if (ratio < 0.5) return "var(--heat-2)";
    if (ratio < 0.75) return "var(--heat-3)";
    return "var(--heat-4)";
  };

  const rects = series
    .map((item, idx) => {
      const slot = idx + startDow;
      const col = Math.floor(slot / 7);
      const row = slot % 7;
      const x = col * step + 2;
      const y = row * step + 2;
      const sel = item.date === selectedDate ? " is-selected" : "";
      return `<rect class="heatmap-cell${sel}" data-date="${esc(item.date)}" x="${x}" y="${y}" width="${cell}" height="${cell}" rx="2" fill="${colorFor(item.count)}"><title>${esc(item.date)}: ${item.count} plays</title></rect>`;
    })
    .join("");

  return `
    <div class="heatmap-scroll">
      <svg class="heatmap-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="Activity heatmap for the past year">
        ${rects}
      </svg>
    </div>
    <div class="heatmap-legend">
      <span>Click any square to filter History to that day</span>
      <span class="legend-swatches">
        Less
        <span class="legend-swatch" style="background:var(--heat-0)"></span>
        <span class="legend-swatch" style="background:var(--heat-1)"></span>
        <span class="legend-swatch" style="background:var(--heat-2)"></span>
        <span class="legend-swatch" style="background:var(--heat-3)"></span>
        <span class="legend-swatch" style="background:var(--heat-4)"></span>
        More
      </span>
    </div>
  `;
}

async function renderHistory() {
  const months = state.meta.history_months || [];
  if (!months.length) {
    appEl.innerHTML = `<div class="page-header"><h1>History</h1></div><p class="status-msg">No monthly history archives found.</p>`;
    return;
  }
  if (!state.historyMonth || !months.includes(state.historyMonth)) {
    state.historyMonth = months[0];
  }

  const shard = await fetchJson(`data/history/${state.historyMonth}.json`);

  appEl.innerHTML = `
    <div class="page-header">
      <h1>History</h1>
      <p class="page-subtitle mono">${esc(shard.month)} · ${fmtNum(shard.count)} plays · ${fmtHours(shard.total_seconds)} · ${fmtNum(shard.unique_artists)} artists</p>
    </div>
    <section class="heatmap-section">
      <p class="section-label">Past 12 Months</p>
      ${renderHeatmapSvg(state.meta.heatmap || [], state.historyDate)}
    </section>
    <div class="controls-row">
      <select class="select mono" id="history-month" aria-label="Select month">
        ${months.map((m) => `<option value="${esc(m)}"${m === state.historyMonth ? " selected" : ""}>${esc(m)}</option>`).join("")}
      </select>
      <input class="input input-search" id="history-search" type="search" placeholder="Filter song, artist, or album…" value="${esc(state.historySearch)}" aria-label="Search history">
      <div class="chip-group">
        <button type="button" class="chip" id="toggle-liked" aria-pressed="${state.historyLikedOnly}">Liked</button>
        <button type="button" class="chip" id="toggle-discovery" aria-pressed="${state.historyDiscoveryOnly}">Discovery</button>
      </div>
      <span id="history-date-chip">${state.historyDate ? `<button type="button" class="clear-btn" id="clear-date">${esc(state.historyDate)} ×</button>` : ""}</span>
    </div>
    <div id="history-results"></div>
  `;

  const resultsEl = document.getElementById("history-results");
  const updateHistoryResults = () => {
    const q = state.historySearch.trim().toLowerCase();
    const filtered = (shard.plays || []).filter((p) => {
      if (state.historyDate && p.date !== state.historyDate) return false;
      if (state.historyLikedOnly && !p.liked) return false;
      if (state.historyDiscoveryOnly && !p.discovery_tier) return false;
      if (q) {
        const hay = `${p.title} ${p.artists} ${p.album}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const shown = filtered.slice(0, 300);
    const rowsHtml = shown
      .map(
        (p, idx) => `<tr class="${idx > 25 ? "row-deferred" : ""}">
          <td class="mono muted nowrap" data-label="Date">${esc(p.date)}</td>
          <td data-label="Track">
            ${linkedTitle(p.title, p.videoId)}
            ${p.liked ? `<span class="tag-inline">Liked</span>` : ""}
            ${p.discovery_tier ? `<span class="tag-subtle">${p.discovery_tier === 2 ? "Radar" : "Shelf"}</span>` : ""}
          </td>
          <td data-label="Artist"><a href="#/history?artist=${encodeURIComponent(p.artists)}">${esc(p.artists)}</a></td>
          <td class="muted" data-label="Album">${esc(p.album)}</td>
          <td class="num muted" data-label="Len">${esc(p.duration)}</td>
        </tr>`,
      )
      .join("");

    resultsEl.innerHTML = `
      <p class="mono muted" style="font-size:0.76rem;margin:0 0 0.75rem;">Showing ${fmtNum(shown.length)} of ${fmtNum(filtered.length)} matching plays</p>
      <div class="table-wrapper" tabindex="0" role="region" aria-label="Play history table">
        <table class="responsive-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Track</th>
              <th>Artist</th>
              <th>Album</th>
              <th class="num">Len</th>
            </tr>
          </thead>
          <tbody>${rowsHtml || `<tr><td colspan="5" class="muted">No matching plays.</td></tr>`}</tbody>
        </table>
      </div>
    `;
  };

  updateHistoryResults();

  for (const rect of appEl.querySelectorAll(".heatmap-cell")) {
    rect.addEventListener("click", () => {
      const picked = rect.dataset.date;
      if (state.historyDate === picked) {
        state.historyDate = "";
      } else {
        state.historyDate = picked;
        const m = picked.slice(0, 7);
        if (months.includes(m)) state.historyMonth = m;
      }
      renderHistory();
    });
  }
  document.getElementById("history-month").addEventListener("change", (e) => {
    state.historyMonth = e.target.value;
    state.historyDate = "";
    renderHistory();
  });
  const searchEl = document.getElementById("history-search");
  searchEl.addEventListener("input", () => {
    state.historySearch = searchEl.value;
    updateHistoryResults();
  });
  const likedBtn = document.getElementById("toggle-liked");
  likedBtn.addEventListener("click", () => {
    state.historyLikedOnly = !state.historyLikedOnly;
    likedBtn.setAttribute("aria-pressed", String(state.historyLikedOnly));
    updateHistoryResults();
  });
  const discBtn = document.getElementById("toggle-discovery");
  discBtn.addEventListener("click", () => {
    state.historyDiscoveryOnly = !state.historyDiscoveryOnly;
    discBtn.setAttribute("aria-pressed", String(state.historyDiscoveryOnly));
    updateHistoryResults();
  });
  const clearBtn = document.getElementById("clear-date");
  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      state.historyDate = "";
      renderHistory();
    });
  }
}

async function renderRadar() {
  const data = await fetchJson("data/radar.json");
  const allKindShelves = (data.shelves || []).filter((s) => s.kind === state.radarTab);
  const recentHomeShelves =
    state.radarTab === "home" ? allKindShelves.filter((s) => s.is_recent) : allKindShelves;
  const hiddenStaleCount =
    state.radarTab === "home" && recentHomeShelves.length
      ? allKindShelves.length - recentHomeShelves.length
      : 0;
  const shelves =
    state.radarTab === "home" && !state.radarShowAllShelves && recentHomeShelves.length
      ? recentHomeShelves
      : allKindShelves;

  let contentHtml = "";
  if (state.radarTab === "hits") {
    const hits = data.hits || [];
    contentHtml = `
      <div class="table-wrapper" tabindex="0" role="region" aria-label="Discovery hits">
        <table class="responsive-table">
          <thead>
            <tr><th>Played</th><th>Track</th><th>Artist</th><th>Source</th><th>Pitched</th></tr>
          </thead>
          <tbody>
            ${hits
              .map(
                (h, idx) => `<tr class="${idx > 25 ? "row-deferred" : ""}">
                  <td class="mono muted nowrap" data-label="Played">${esc(h.first_played_date)}</td>
                  <td data-label="Track">${linkedTitle(h.title, h.id)}${h.liked_date ? `<span class="tag-inline">Liked</span>` : ""}</td>
                  <td data-label="Artist">${esc(h.artist)}</td>
                  <td class="mono muted" data-label="Source">${esc(String(h.source).replaceAll("_", " "))}</td>
                  <td class="mono muted nowrap" data-label="Pitched">${esc(h.pitched_date)}</td>
                </tr>`,
              )
              .join("") || `<tr><td colspan="5" class="muted">No discovery hits recorded.</td></tr>`}
          </tbody>
        </table>
      </div>`;
  } else {
    if (!shelves.some((s) => s.slug === state.radarSlug)) {
      state.radarSlug = shelves[0]?.slug || "";
    }
    const active = shelves.find((s) => s.slug === state.radarSlug);
    const items = (active?.items || []).filter((it) => {
      if (state.radarNewOnly && !it.is_new) return false;
      return true;
    });
    contentHtml = `
      <div class="controls-row" style="margin-top:-0.5rem;">
        <select class="select" id="radar-shelf-select" aria-label="Select shelf or mix">
          ${shelves
            .map((s) => {
              const suffix = s.new_count ? ` · ${s.new_count} new` : "";
              return `<option value="${esc(s.slug)}"${s.slug === state.radarSlug ? " selected" : ""}>${esc(s.label)} (${s.count}${suffix})</option>`;
            })
            .join("")}
        </select>
        ${active ? `<span class="mono muted" style="font-size:0.76rem;">Showing ${fmtNum(Math.min(200, items.length))} of ${fmtNum(items.length)} items</span>` : ""}
      </div>
      <div class="table-wrapper" tabindex="0" role="region" aria-label="Recommendation shelf">
        <table class="responsive-table">
          <thead>
            <tr><th>Title</th><th>Artist</th><th>First Seen</th><th class="num">Seen</th></tr>
          </thead>
          <tbody>
            ${items
              .slice(0, 200)
              .map(
                (it, idx) => `<tr class="${idx > 25 ? "row-deferred" : ""}">
                  <td data-label="Title">
                    ${linkedTitle(it.title, it.id, it.type)}
                    ${it.is_new ? `<span class="tag-inline">New</span>` : ""}
                    ${it.discovery_tier ? `<span class="tag-subtle">${it.discovery_tier === 2 ? "Radar hit" : "Hit"}</span>` : ""}
                  </td>
                  <td data-label="Artist">${esc(it.artists)}</td>
                  <td class="mono muted nowrap" data-label="First seen">${esc(it.first_seen)}</td>
                  <td class="num muted" data-label="Seen">${fmtNum(it.times_recommended)}×</td>
                </tr>`,
              )
              .join("") || `<tr><td colspan="4" class="muted">No matching items.</td></tr>`}
          </tbody>
        </table>
      </div>`;
  }

  appEl.innerHTML = `
    <div class="page-header">
      <h1>Radar</h1>
      <p class="page-subtitle">Home feed shelves, mood mixes, and recommendations that turned into plays.</p>
    </div>
    <div class="controls-row">
      <div class="chip-group">
        <button type="button" class="chip" data-rtab="home" aria-pressed="${state.radarTab === "home"}">Home Shelves</button>
        <button type="button" class="chip" data-rtab="mix" aria-pressed="${state.radarTab === "mix"}">Mood Mixes</button>
        <button type="button" class="chip" data-rtab="hits" aria-pressed="${state.radarTab === "hits"}">Discovery Hits (${fmtNum((data.hits || []).length)})</button>
      </div>
      ${state.radarTab !== "hits" ? `<button type="button" class="chip" id="radar-new" aria-pressed="${state.radarNewOnly}">New ≤7d</button>` : ""}
      ${state.radarTab === "home" && hiddenStaleCount > 0 ? `<button type="button" class="chip" id="radar-all-shelves" aria-pressed="${state.radarShowAllShelves}">All shelves (+${hiddenStaleCount})</button>` : ""}
    </div>
    ${contentHtml}
  `;

  for (const btn of appEl.querySelectorAll("[data-rtab]")) {
    btn.addEventListener("click", () => {
      state.radarTab = btn.dataset.rtab;
      state.radarSlug = "";
      renderRadar();
    });
  }
  const shelfSelect = document.getElementById("radar-shelf-select");
  if (shelfSelect) {
    shelfSelect.addEventListener("change", () => {
      state.radarSlug = shelfSelect.value;
      renderRadar();
    });
  }
  const newBtn = document.getElementById("radar-new");
  if (newBtn) {
    newBtn.addEventListener("click", () => {
      state.radarNewOnly = !state.radarNewOnly;
      renderRadar();
    });
  }
  const allShelvesBtn = document.getElementById("radar-all-shelves");
  if (allShelvesBtn) {
    allShelvesBtn.addEventListener("click", () => {
      state.radarShowAllShelves = !state.radarShowAllShelves;
      renderRadar();
    });
  }
}

function renderBarSection(title, dimObj) {
  const items = (dimObj?.items || []).slice(0, 12);
  if (!items.length) return "";
  const maxPlays = Math.max(1, ...items.map((x) => x.plays || 0));
  return `<section>
    <p class="section-label">${esc(title)}</p>
    <ul class="bar-list">
      ${items
        .map((item) => {
          const pct = Math.max(3, Math.round(((item.plays || 0) / maxPlays) * 100));
          return `<li class="bar-item">
            <div class="bar-top">
              <span>${esc(item.label)}</span>
              <span class="bar-stat">${fmtNum(item.plays)} · ${Number(item.share_pct || 0).toFixed(1)}%</span>
            </div>
            <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
          </li>`;
        })
        .join("")}
    </ul>
  </section>`;
}

async function renderTaste() {
  const data = await fetchJson("data/taste.json");
  const windows = data.windows || [];
  const active = windows.find((w) => w.key === state.tasteWindow) || windows[0];
  const badges = data.badges || [];
  const recent = data.milestones?.recent || [];

  appEl.innerHTML = `
    <div class="page-header">
      <h1>Taste</h1>
      <p class="page-subtitle">Rolling listening profile, discovery badges, and recent milestones.</p>
    </div>
    <div class="controls-row">
      <div class="chip-group">
        ${windows
          .map(
            (w) =>
              `<button type="button" class="chip" data-win="${esc(w.key)}" aria-pressed="${active && w.key === active.key}">${esc(w.key)}</button>`,
          )
          .join("")}
      </div>
      ${active ? `<span class="mono muted" style="font-size:0.78rem;">${esc(active.start_date)} → ${esc(active.end_date)} · ${fmtNum(active.total_plays)} plays</span>` : ""}
    </div>
    ${
      active
        ? `<div class="taste-grid">
            ${renderBarSection("Artists", active.dimensions?.artists)}
            ${renderBarSection("Genres", active.dimensions?.genres)}
            ${renderBarSection("Subgenres", active.dimensions?.subgenres)}
            ${renderBarSection("Moods", active.dimensions?.moods)}
          </div>`
        : ""
    }
    ${
      badges.length
        ? `<section>
            <p class="section-label">Discovery Badges</p>
            <div class="badge-grid">
              ${badges
                .map(
                  (b) => `<div class="badge-item">
                    <div class="badge-head"><span>${esc(b.title)}</span><span class="badge-count">×${fmtNum(b.count)}</span></div>
                    <div class="badge-detail">${esc(b.latest_detail || b.latest_date)}</div>
                  </div>`,
                )
                .join("")}
            </div>
          </section>`
        : ""
    }
    ${
      recent.length
        ? `<section>
            <p class="section-label">Recent Milestones</p>
            <ul class="ledger-list">
              ${recent
                .slice(0, 20)
                .map(
                  (m) => `<li class="ledger-item">
                    <span class="ledger-main">${esc(m.entity)} <span class="tag-subtle">${esc(String(m.category).replaceAll("_", " "))}</span></span>
                    <span class="ledger-meta">${typeof m.threshold === "number" ? fmtNum(m.threshold) : esc(m.threshold ?? "")} · ${esc(m.date)}</span>
                  </li>`,
                )
                .join("")}
            </ul>
          </section>`
        : ""
    }
  `;

  for (const btn of appEl.querySelectorAll("[data-win]")) {
    btn.addEventListener("click", () => {
      state.tasteWindow = btn.dataset.win;
      renderTaste();
    });
  }
}

async function renderArtists() {
  const data = await fetchJson("data/artists.json");
  const all = data.artists || [];
  const genres = [...new Set(all.map((a) => a.genre).filter(Boolean))].sort();
  const eras = [...new Set(all.map((a) => a.era).filter(Boolean))].sort();

  appEl.innerHTML = `
    <div class="page-header">
      <h1>Artists</h1>
      <p class="page-subtitle">${fmtNum(all.length)} artists across history, likes, tags, and home shelves.</p>
    </div>
    <div class="controls-row">
      <input class="input input-search" id="artist-search" type="search" placeholder="Search artist, mood, or country…" value="${esc(state.artistSearch)}" aria-label="Search artists">
      <select class="select" id="artist-genre" aria-label="Filter by genre">
        <option value="">All genres</option>
        ${genres.map((g) => `<option value="${esc(g)}"${g === state.artistGenre ? " selected" : ""}>${esc(g)}</option>`).join("")}
      </select>
      <select class="select" id="artist-era" aria-label="Filter by era">
        <option value="">All eras</option>
        ${eras.map((e) => `<option value="${esc(e)}"${e === state.artistEra ? " selected" : ""}>${esc(e)}</option>`).join("")}
      </select>
    </div>
    <div id="artists-results"></div>
  `;

  const resultsEl = document.getElementById("artists-results");
  const updateArtistResults = () => {
    const q = state.artistSearch.trim().toLowerCase();
    const filtered = all.filter((a) => {
      if (state.artistGenre && a.genre !== state.artistGenre) return false;
      if (state.artistEra && a.era !== state.artistEra) return false;
      if (q) {
        const hay = `${a.name} ${a.genre} ${(a.moods || []).join(" ")} ${a.country}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (state.artistSort === "likes") return b.likes - a.likes || b.plays - a.plays;
      if (state.artistSort === "recent") return String(b.last_played).localeCompare(String(a.last_played));
      if (state.artistSort === "name") return a.name.localeCompare(b.name);
      return b.plays - a.plays || b.likes - a.likes;
    });

    const shown = filtered.slice(0, 200);
    resultsEl.innerHTML = `
      <p class="mono muted" style="font-size:0.76rem;margin:0 0 0.75rem;">Showing ${fmtNum(shown.length)} of ${fmtNum(filtered.length)} artists</p>
      <div class="table-wrapper" tabindex="0" role="region" aria-label="Artist directory">
        <table class="responsive-table">
          <thead>
            <tr>
              <th><button type="button" class="sort-btn" data-sort="name">Artist</button></th>
              <th>Genre</th>
              <th>Era</th>
              <th class="num"><button type="button" class="sort-btn" data-sort="plays">Plays</button></th>
              <th class="num"><button type="button" class="sort-btn" data-sort="likes">Likes</button></th>
              <th class="num"><button type="button" class="sort-btn" data-sort="recent">Last Played</button></th>
            </tr>
          </thead>
          <tbody>
            ${shown
              .map(
                (a, idx) => `<tr class="${idx > 25 ? "row-deferred" : ""}">
                  <td data-label="Artist">
                    <a href="#/history?artist=${encodeURIComponent(a.name)}">${esc(a.name)}</a>
                    ${a.country ? `<span class="mono muted" style="font-size:0.72rem;margin-left:0.35rem;">${esc(a.country)}</span>` : ""}
                  </td>
                  <td class="muted" data-label="Genre">${esc(a.genre)}</td>
                  <td class="mono muted" data-label="Era">${esc(a.era)}</td>
                  <td class="num" data-label="Plays">${fmtNum(a.plays)}</td>
                  <td class="num muted" data-label="Likes">${fmtNum(a.likes)}</td>
                  <td class="num muted" data-label="Last">${esc(a.last_played)}</td>
                </tr>`,
              )
              .join("") || `<tr><td colspan="6" class="muted">No matching artists.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;

    for (const btn of resultsEl.querySelectorAll("[data-sort]")) {
      btn.addEventListener("click", () => {
        state.artistSort = btn.dataset.sort;
        updateArtistResults();
      });
    }
  };

  updateArtistResults();

  const searchEl = document.getElementById("artist-search");
  searchEl.addEventListener("input", () => {
    state.artistSearch = searchEl.value;
    updateArtistResults();
  });
  document.getElementById("artist-genre").addEventListener("change", (e) => {
    state.artistGenre = e.target.value;
    updateArtistResults();
  });
  document.getElementById("artist-era").addEventListener("change", (e) => {
    state.artistEra = e.target.value;
    updateArtistResults();
  });
}

async function renderCurrentRoute() {
  parseRoute();
  updateNav();
  window.scrollTo(0, 0);
  try {
    if (state.route === "reports") await renderReports();
    else if (state.route === "history") await renderHistory();
    else if (state.route === "radar") await renderRadar();
    else if (state.route === "taste") await renderTaste();
    else if (state.route === "artists") await renderArtists();
    else await renderChanges();
  } catch (err) {
    appEl.innerHTML = `<p class="status-msg">Could not render view: ${esc(err.message)}</p>`;
  }
}

async function init() {
  try {
    state.meta = await fetchJson("data/meta.json");
    renderMasthead();
    await renderCurrentRoute();
    window.addEventListener("hashchange", renderCurrentRoute);
  } catch (err) {
    appEl.innerHTML = `<p class="status-msg">Could not load archive metadata: ${esc(err.message)}</p>`;
  }
}

init();
