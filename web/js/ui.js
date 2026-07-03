const API_KEY_STORAGE = "screenflix_api_key";

export function escapeHtml(str) {
  if (str == null) return "";
  return String(str).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

export function formatFileSize(bytes) {
  if (bytes == null) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let n = bytes;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  return `${n < 10 && i > 0 ? n.toFixed(1) : Math.round(n)} ${units[i]}`;
}

export function formatDuration(seconds) {
  if (seconds == null || Number.isNaN(seconds)) return "--:--";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = h > 0 ? String(m).padStart(2, "0") : String(m);
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function formatViews(n) {
  if (n == null) return "0";
  if (n < 1000) return String(n);
  if (n < 1_000_000) return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
}

/** Backend timestamps are naive UTC ISO strings with no trailing Z. */
function parseServerDate(iso) {
  return new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
}

export function formatRelativeDate(iso) {
  if (!iso) return "";
  const date = parseServerDate(iso);
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour}h ago`;
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function qualityBadge(height) {
  if (!height) return null;
  if (height >= 2160) return "4K";
  if (height >= 1440) return "2K";
  if (height >= 1080) return "HD";
  return null;
}

export function debounce(fn, wait) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

export function getApiKey() {
  return localStorage.getItem(API_KEY_STORAGE) || "";
}

export function setApiKey(key) {
  localStorage.setItem(API_KEY_STORAGE, key);
}

/** Prompts only if no key is stored yet; returns '' if the user cancels. */
export function ensureApiKey() {
  let key = getApiKey();
  if (!key) {
    key = (window.prompt("Enter your ScreenFlix API key (required for this action):") || "").trim();
    if (key) setApiKey(key);
  }
  return key;
}

export function showToast(message, { variant = "info" } = {}) {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "fixed bottom-4 left-1/2 -translate-x-1/2 z-[100] flex flex-col gap-2 items-center px-4";
    document.body.appendChild(container);
  }
  const toast = document.createElement("div");
  const tone = variant === "error" ? "border-error text-error" : "border-white/20 text-on-surface";
  toast.className = `glass-panel ${tone} rounded-lg px-4 py-2 font-body-md text-body-md shadow-lg`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 3500);
}

/**
 * Injects the unified nav chrome (desktop top navbar + mobile compact bar +
 * mobile bottom tab bar) into #app-nav. `active` is one of
 * 'library' | 'live' | 'upload' | null (null = detail pages like the player).
 */
export function renderNav({ active = null, showSearch = false, onSearch = null } = {}) {
  const mount = document.getElementById("app-nav");
  if (!mount) return;

  const linkClass = (key) => `nav-link ${active === key ? "nav-link-active" : ""}`;
  const tabClass = (key) => `bottom-tab ${active === key ? "bottom-tab-active" : ""}`;

  const searchPillDesktop = showSearch
    ? `<div class="search-pill flex items-center gap-2 px-4 py-2 w-full max-w-sm">
        <span class="material-symbols-outlined text-on-surface-variant text-[20px]">search</span>
        <input id="nav-search-input" type="text" placeholder="Search recordings..."
          class="bg-transparent outline-none text-on-surface placeholder:text-on-surface-variant/60 font-body-md text-body-md w-full" />
      </div>`
    : "";

  mount.innerHTML = `
    <nav class="hidden md:block fixed top-0 w-full z-50 bg-surface/80 backdrop-blur-xl border-b border-white/10">
      <div class="max-w-container-max mx-auto h-20 px-margin-desktop grid grid-cols-3 items-center gap-4">
        <div class="flex items-center gap-8 min-w-0">
          <a href="/" class="flex items-center gap-2 text-coral font-headline-md text-headline-md font-semibold shrink-0">
            <span class="material-symbols-outlined">videocam</span> ScreenFlix
          </a>
          <div class="flex gap-8">
            <a href="/" class="${linkClass("library")}">Library</a>
            <a href="/#live-now" class="${linkClass("live")}">Live</a>
            <a href="/upload" class="${linkClass("upload")}">Upload</a>
          </div>
        </div>
        <div class="flex justify-center">${searchPillDesktop}</div>
        <div class="flex justify-end">
          <button id="nav-api-key-btn" class="glass-panel rounded-full w-10 h-10 flex items-center justify-center text-on-surface-variant hover:text-on-surface transition-colors shrink-0" title="API key">
            <span class="material-symbols-outlined text-[20px]">vpn_key</span>
          </button>
        </div>
      </div>
    </nav>

    <div class="md:hidden fixed top-0 w-full z-40 glass-panel flex items-center justify-between px-margin-mobile h-16">
      <a href="/" class="flex items-center gap-2 text-coral font-headline-md text-headline-md font-semibold">
        <span class="material-symbols-outlined">videocam</span> ScreenFlix
      </a>
      ${showSearch ? '<button id="mobile-search-toggle" class="text-on-surface"><span class="material-symbols-outlined">search</span></button>' : ""}
    </div>
    ${showSearch ? `
    <div id="mobile-search-bar" class="md:hidden fixed top-16 w-full z-40 glass-panel px-margin-mobile py-3 hidden">
      <div class="flex items-center gap-2 glass-input rounded-full px-4 py-2">
        <span class="material-symbols-outlined text-on-surface-variant text-[20px]">search</span>
        <input id="nav-search-input-mobile" type="text" placeholder="Search recordings..."
          class="bg-transparent outline-none text-on-surface placeholder:text-on-surface-variant/60 font-body-md text-body-md w-full" />
      </div>
    </div>` : ""}

    <nav class="md:hidden fixed bottom-0 w-full z-50 bg-surface-container-low/90 backdrop-blur-lg border-t border-white/5 py-2 px-6 flex justify-between items-center shadow-[0_-10px_40px_rgba(0,0,0,0.5)]">
      <a href="/" class="${tabClass("library")}">
        <span class="material-symbols-outlined">video_library</span>
        <span class="font-label-sm text-[10px]">Library</span>
      </a>
      <a href="/#live-now" class="${tabClass("live")}">
        <span class="material-symbols-outlined">sensors</span>
        <span class="font-label-sm text-[10px]">Live</span>
      </a>
      <a href="/upload" class="${tabClass("upload")}">
        <span class="material-symbols-outlined">add_circle</span>
        <span class="font-label-sm text-[10px]">Upload</span>
      </a>
    </nav>
  `;

  document.getElementById("nav-api-key-btn")?.addEventListener("click", () => {
    const next = window.prompt("ScreenFlix API key (used for upload/delete):", getApiKey());
    if (next !== null) setApiKey(next.trim());
  });

  if (showSearch && onSearch) {
    const debounced = debounce(onSearch, 300);
    document.getElementById("nav-search-input")?.addEventListener("input", (e) => debounced(e.target.value));
    document.getElementById("nav-search-input-mobile")?.addEventListener("input", (e) => debounced(e.target.value));
    const toggle = document.getElementById("mobile-search-toggle");
    const bar = document.getElementById("mobile-search-bar");
    toggle?.addEventListener("click", () => {
      bar?.classList.toggle("hidden");
      if (bar && !bar.classList.contains("hidden")) document.getElementById("nav-search-input-mobile")?.focus();
    });
  }
}
