import { getVideos, getLive, requireUser, thumbnailUrl } from "./api.js";
import {
  renderNav,
  escapeHtml,
  formatFileSize,
  formatDuration,
  formatViews,
  formatRelativeDate,
  qualityBadge,
  showToast,
} from "./ui.js";

const FILTER_TAGS = ["All", "Meetings", "Tutorials", "Gameplay", "Presentations"];
const LIVE_POLL_MS = 10_000;

const state = { search: "", tag: "All" };

/** Only ever true in an admin's own response - the server never sends a
 * private video to a viewer at all, so no role check is needed here. */
function privateBadgeHtml(video) {
  return video.visibility === "private"
    ? `<span class="glass-panel px-2 py-0.5 rounded font-label-sm text-label-sm text-error border-error/40">Private</span>`
    : "";
}

function heroCardHtml(video) {
  const badge = qualityBadge(video.height);
  return `
    <a href="/player/${encodeURIComponent(video.id)}" class="group block relative glass-panel rounded-lg overflow-hidden glow-hover aspect-[16/9] md:aspect-[3/1]">
      <div class="absolute inset-0 bg-cover bg-center opacity-80 group-hover:opacity-100 transition-opacity duration-300"
        style="background-image:url('${thumbnailUrl(video.id)}')"></div>
      <div class="absolute inset-0 flex items-center justify-center">
        <span class="material-symbols-outlined text-white/90 group-hover:scale-110 transition-transform" style="font-size:64px;">play_circle</span>
      </div>
      <div class="absolute inset-0 flex flex-col justify-end p-stack-md md:p-stack-lg bg-gradient-to-t from-background/95 via-background/20 to-transparent">
        <div class="flex items-center gap-2 mb-2">
          ${badge ? `<span class="glass-panel px-2 py-0.5 rounded font-label-sm text-label-sm text-white">${badge}</span>` : ""}
          ${privateBadgeHtml(video)}
          <span class="font-label-sm text-label-sm text-on-surface-variant uppercase">Featured</span>
        </div>
        <h2 class="font-headline-lg-mobile md:font-headline-lg text-headline-lg-mobile md:text-headline-lg text-white drop-shadow-md">${escapeHtml(video.title)}</h2>
        <p class="font-body-md text-body-md text-on-surface-variant mt-1">${formatRelativeDate(video.created_at)}</p>
      </div>
    </a>`;
}

function videoCardHtml(video) {
  const badge = qualityBadge(video.height);
  return `
    <a href="/player/${encodeURIComponent(video.id)}" class="group block">
      <div class="glass-panel rounded-lg aspect-video mb-3 relative overflow-hidden glow-hover transition-all duration-300">
        <div class="absolute inset-0 bg-cover bg-center opacity-80 group-hover:opacity-100 group-hover:scale-105 transition-all duration-300"
          style="background-image:url('${thumbnailUrl(video.id)}')"></div>
        ${badge ? `<div class="quality-badge">${badge}</div>` : ""}
        ${video.visibility === "private" ? `<div class="absolute top-2 right-2 glass-panel px-2 py-0.5 rounded font-label-sm text-label-sm text-error border-error/40">Private</div>` : ""}
        <div class="duration-badge">${formatDuration(video.duration)}</div>
      </div>
      <h3 class="font-body-md text-body-md font-medium truncate">${escapeHtml(video.title)}</h3>
      <p class="font-body-md text-body-md text-on-surface-variant/60 text-sm">
        ${formatRelativeDate(video.created_at)} &middot; ${formatViews(video.view_count)} views &middot; ${formatFileSize(video.file_size)}
      </p>
    </a>`;
}

function liveCardHtml(stream) {
  const title = (stream.key || "live").replace(/[-_]/g, " ");
  return `
    <a href="/live/${encodeURIComponent(stream.key)}" class="group relative block glass-panel rounded-lg overflow-hidden aspect-video glow-hover">
      <div class="absolute inset-0 bg-surface-container-high flex items-center justify-center">
        <span class="material-symbols-outlined text-on-surface-variant" style="font-size:40px;">sensors</span>
      </div>
      <div class="absolute inset-0 p-stack-md flex flex-col justify-between bg-gradient-to-t from-background/90 via-transparent to-transparent">
        <div class="flex justify-between items-start">
          <div class="flex items-center gap-1">
            <div class="live-pulse bg-violet text-white font-label-sm text-label-sm px-2 py-1 rounded flex items-center gap-1 uppercase">
              <span class="w-2 h-2 rounded-full bg-white block"></span> Live
            </div>
            ${stream.visibility === "private" ? `<span class="glass-panel px-2 py-1 rounded font-label-sm text-label-sm text-error border-error/40">Private</span>` : ""}
          </div>
          <div class="glass-panel font-label-sm text-label-sm px-2 py-1 rounded flex items-center gap-1">
            <span class="material-symbols-outlined text-[14px]">visibility</span> ${formatViews(stream.reader_count)}
          </div>
        </div>
        <h3 class="font-headline-md text-headline-md text-white drop-shadow-md capitalize">${escapeHtml(title)}</h3>
      </div>
    </a>`;
}

async function refreshLiveNow() {
  const section = document.getElementById("live-now-section");
  const grid = document.getElementById("live-now-grid");
  try {
    const data = await getLive();
    const items = data.items || [];
    if (items.length === 0) {
      section.classList.add("hidden");
      return;
    }
    grid.innerHTML = items.map(liveCardHtml).join("");
    section.classList.remove("hidden");
  } catch {
    section.classList.add("hidden");
  }
}

async function refreshHero() {
  const section = document.getElementById("hero-section");
  const card = document.getElementById("hero-card");
  try {
    const data = await getVideos({ page: 1, limit: 1 });
    const items = data.items || [];
    if (items.length === 0) {
      section.classList.add("hidden");
      return;
    }
    card.innerHTML = heroCardHtml(items[0]);
    section.classList.remove("hidden");
  } catch {
    section.classList.add("hidden");
  }
}

function renderFilterChips() {
  const mount = document.getElementById("filter-chips");
  mount.innerHTML = FILTER_TAGS.map(
    (tag) => `<button type="button" data-tag="${tag}" class="chip ${tag === state.tag ? "active" : ""}">${tag}</button>`
  ).join("");
  mount.querySelectorAll("[data-tag]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tag = btn.dataset.tag;
      renderFilterChips();
      refreshGrid();
    });
  });
}

async function refreshGrid() {
  const grid = document.getElementById("video-grid");
  const empty = document.getElementById("empty-state");
  try {
    const data = await getVideos({ page: 1, limit: 24, search: state.search, tag: state.tag });
    const items = data.items || [];
    if (items.length === 0) {
      grid.innerHTML = "";
      empty.classList.remove("hidden");
      empty.classList.add("flex");
      return;
    }
    empty.classList.add("hidden");
    empty.classList.remove("flex");
    grid.innerHTML = items.map(videoCardHtml).join("");
  } catch (err) {
    showToast(`Couldn't load recordings: ${err.message}`, { variant: "error" });
  }
}

function handleSearch(value) {
  state.search = value.trim();
  refreshGrid();
}

/** Lets other pages (the 404 page's "Search Instead" button) link to
 * `/?search=1` and land with the search box already open and focused. */
function focusSearchIfRequested() {
  if (!new URLSearchParams(window.location.search).has("search")) return;
  const isMobile = window.matchMedia("(max-width: 767px)").matches;
  if (isMobile) {
    document.getElementById("mobile-search-toggle")?.click();
    document.getElementById("nav-search-input-mobile")?.focus();
  } else {
    document.getElementById("nav-search-input")?.focus();
  }
}

async function init() {
  const user = await requireUser();
  if (!user) return;

  renderNav({ active: "library", showSearch: true, onSearch: handleSearch, user });
  renderFilterChips();
  refreshHero();
  refreshGrid();
  refreshLiveNow();
  setInterval(refreshLiveNow, LIVE_POLL_MS);
  focusSearchIfRequested();
}

init();
