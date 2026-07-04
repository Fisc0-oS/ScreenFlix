import { changePassword, logout } from "./api.js";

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

/**
 * Toggles fullscreen on `container`, falling back to the iOS-only
 * `video.webkitEnterFullscreen()` API. iOS Safari/WebKit (and WebKit-based
 * Chrome on iOS) never implemented the standard Fullscreen API on arbitrary
 * elements - only <video> itself can go fullscreen there, via this
 * webkit-prefixed method. Must be called synchronously from a user gesture
 * (the click/tap handler itself, no awaits before it) or iOS silently
 * ignores it.
 */
export function toggleFullscreen(container, video) {
  const fsElement = document.fullscreenElement || document.webkitFullscreenElement;
  if (fsElement) {
    if (document.exitFullscreen) document.exitFullscreen();
    else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
    return;
  }
  if (container.requestFullscreen) {
    container.requestFullscreen();
  } else if (video.webkitEnterFullscreen) {
    video.webkitEnterFullscreen();
  } else if (video.requestFullscreen) {
    video.requestFullscreen();
  }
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

function accountMenuHtml(user, idSuffix) {
  return `
    <div id="nav-account-menu${idSuffix}" class="hidden absolute right-0 top-full mt-2 w-56 glass-panel rounded-lg p-2 z-[60]">
      <div class="px-3 py-2 border-b border-white/10 mb-1">
        <p class="font-body-md text-body-md font-medium truncate">${escapeHtml(user.username)}</p>
        <p class="font-label-sm text-label-sm uppercase text-on-surface-variant">${escapeHtml(user.role)}</p>
      </div>
      ${user.role === "admin" ? `<a href="/users" class="block px-3 py-2 rounded-md hover:bg-white/5 font-body-md text-body-md">Manage users</a>` : ""}
      <button type="button" class="nav-change-password-btn w-full text-left px-3 py-2 rounded-md hover:bg-white/5 font-body-md text-body-md">Change password</button>
      <button type="button" class="nav-logout-btn w-full text-left px-3 py-2 rounded-md hover:bg-white/5 font-body-md text-body-md text-error">Log out</button>
    </div>`;
}

function changePasswordModalHtml() {
  return `
    <div id="change-password-backdrop" class="fixed inset-0 bg-black/60 z-[90] hidden"></div>
    <div id="change-password-modal" class="hidden fixed inset-0 z-[91] items-center justify-center p-4">
      <div class="glass-panel rounded-xl p-stack-md w-full max-w-[420px]">
        <div class="flex items-center justify-between mb-stack-md">
          <h3 class="font-headline-md text-headline-md">Change password</h3>
          <button id="change-password-close" type="button"><span class="material-symbols-outlined">close</span></button>
        </div>
        <p id="change-password-forced-notice" class="hidden font-body-md text-body-md text-error mb-stack-sm">
          You must change your password before you can perform admin actions.
        </p>
        <div class="flex flex-col gap-stack-sm">
          <div>
            <label class="font-label-sm text-label-sm uppercase text-on-surface-variant">Current password</label>
            <input id="change-password-current" type="password" class="glass-input w-full px-3 py-2 mt-1" autocomplete="current-password" />
          </div>
          <div>
            <label class="font-label-sm text-label-sm uppercase text-on-surface-variant">New password</label>
            <input id="change-password-new" type="password" class="glass-input w-full px-3 py-2 mt-1" autocomplete="new-password" />
            <p class="font-body-md text-sm text-on-surface-variant/60 mt-1">At least 12 characters, not a common password.</p>
          </div>
        </div>
        <div class="flex gap-3 mt-stack-md">
          <button id="change-password-cancel" type="button" class="btn-secondary flex-1 py-3">Cancel</button>
          <button id="change-password-save" type="button" class="btn-primary flex-1 py-3">Save</button>
        </div>
      </div>
    </div>`;
}

function setupChangePasswordModal(user) {
  const backdrop = document.getElementById("change-password-backdrop");
  const modal = document.getElementById("change-password-modal");
  const forcedNotice = document.getElementById("change-password-forced-notice");
  const closeBtn = document.getElementById("change-password-close");
  const cancelBtn = document.getElementById("change-password-cancel");
  const saveBtn = document.getElementById("change-password-save");
  const currentInput = document.getElementById("change-password-current");
  const newInput = document.getElementById("change-password-new");
  const forced = Boolean(user?.must_change_password);

  function open() {
    forcedNotice.classList.toggle("hidden", !forced);
    closeBtn.classList.toggle("hidden", forced);
    cancelBtn.classList.toggle("hidden", forced);
    currentInput.value = "";
    newInput.value = "";
    backdrop.classList.remove("hidden");
    modal.classList.remove("hidden");
    modal.classList.add("flex");
  }
  function close() {
    if (forced) return; // can't dismiss a forced password change
    backdrop.classList.add("hidden");
    modal.classList.add("hidden");
    modal.classList.remove("flex");
  }

  closeBtn.addEventListener("click", close);
  cancelBtn.addEventListener("click", close);
  backdrop.addEventListener("click", () => {
    if (!forced) close();
  });
  saveBtn.addEventListener("click", async () => {
    try {
      await changePassword(currentInput.value, newInput.value);
      showToast("Password changed");
      backdrop.classList.add("hidden");
      modal.classList.add("hidden");
      modal.classList.remove("flex");
      if (forced) window.location.reload(); // clears the forced-change state everywhere
    } catch (err) {
      showToast(err.message, { variant: "error" });
    }
  });

  document.querySelectorAll(".nav-change-password-btn").forEach((btn) => btn.addEventListener("click", open));
  document.querySelectorAll(".nav-logout-btn").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await logout();
      } finally {
        window.location.href = "/login";
      }
    })
  );

  if (forced) open();
}

/**
 * Injects the unified nav chrome (desktop top navbar + mobile compact bar +
 * mobile bottom tab bar) into #app-nav, plus the change-password modal.
 * `active` is one of 'library' | 'live' | 'upload' | null (null = detail
 * pages like the player). `user` is the object from api.js's getMe() -
 * every page must resolve that (and redirect on null) before calling this.
 */
export function renderNav({ active = null, showSearch = false, onSearch = null, user } = {}) {
  const mount = document.getElementById("app-nav");
  if (!mount || !user) return;

  const isAdmin = user.role === "admin";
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
            ${isAdmin ? `<a href="/upload" class="${linkClass("upload")}">Upload</a>` : ""}
          </div>
        </div>
        <div class="flex justify-center">${searchPillDesktop}</div>
        <div class="flex justify-end relative">
          <button id="nav-account-btn" class="glass-panel rounded-full w-10 h-10 flex items-center justify-center text-on-surface-variant hover:text-on-surface transition-colors shrink-0" title="Account">
            <span class="material-symbols-outlined text-[20px]">account_circle</span>
          </button>
          ${accountMenuHtml(user, "-desktop")}
        </div>
      </div>
    </nav>

    <div class="md:hidden fixed top-0 w-full z-40 glass-panel flex items-center justify-between px-margin-mobile h-16">
      <a href="/" class="flex items-center gap-2 text-coral font-headline-md text-headline-md font-semibold">
        <span class="material-symbols-outlined">videocam</span> ScreenFlix
      </a>
      <div class="flex items-center gap-3">
        ${showSearch ? '<button id="mobile-search-toggle" class="text-on-surface"><span class="material-symbols-outlined">search</span></button>' : ""}
        <div class="relative">
          <button id="nav-account-btn-mobile" class="text-on-surface"><span class="material-symbols-outlined">account_circle</span></button>
          ${accountMenuHtml(user, "-mobile")}
        </div>
      </div>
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
      ${isAdmin ? `
      <a href="/upload" class="${tabClass("upload")}">
        <span class="material-symbols-outlined">add_circle</span>
        <span class="font-label-sm text-[10px]">Upload</span>
      </a>` : ""}
    </nav>

    ${changePasswordModalHtml()}
  `;

  function bindAccountMenu(btnId, menuId) {
    const btn = document.getElementById(btnId);
    const menu = document.getElementById(menuId);
    btn?.addEventListener("click", (e) => {
      e.stopPropagation();
      menu?.classList.toggle("hidden");
    });
  }
  bindAccountMenu("nav-account-btn", "nav-account-menu-desktop");
  bindAccountMenu("nav-account-btn-mobile", "nav-account-menu-mobile");
  document.addEventListener("click", () => {
    document.getElementById("nav-account-menu-desktop")?.classList.add("hidden");
    document.getElementById("nav-account-menu-mobile")?.classList.add("hidden");
  });

  setupChangePasswordModal(user);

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
