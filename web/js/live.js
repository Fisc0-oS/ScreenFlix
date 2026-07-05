import { getLive, getLiveStreamConfig, publishLiveStream, requireUser, unpublishLiveStream } from "./api.js";
import { renderNav, formatViews, showToast, toggleFullscreen } from "./ui.js";

const STREAM_KEY = decodeURIComponent(window.location.pathname.split("/").filter(Boolean)[1] || "");
const POLL_MS = 5_000;
const RECONNECT_MS = 3_000;

const videoEl = document.getElementById("video-el");
let hls = null;
let startTime = null;
let uptimeTimer = null;
let reconnectTimer = null;

function showLive(stream) {
  document.getElementById("live-view").classList.remove("hidden");
  document.getElementById("live-view").classList.add("flex", "flex-col");
  document.getElementById("offline-view").classList.add("hidden");
  document.getElementById("offline-view").classList.remove("flex");

  document.title = `${STREAM_KEY} — Live — ScreenFlix`;
  document.getElementById("stream-title").textContent = STREAM_KEY.replace(/[-_]/g, " ");
  document.getElementById("viewer-count").textContent = formatViews(stream.reader_count);

  if (stream.start_time && !startTime) {
    startTime = new Date(stream.start_time);
    startUptimeTimer();
  }
}

function showOffline() {
  document.getElementById("live-view").classList.add("hidden");
  document.getElementById("live-view").classList.remove("flex", "flex-col");
  document.getElementById("offline-view").classList.remove("hidden");
  document.getElementById("offline-view").classList.add("flex");
  stopUptimeTimer();
  stopPlayback();
}

function startUptimeTimer() {
  stopUptimeTimer();
  const el = document.getElementById("uptime");
  uptimeTimer = setInterval(() => {
    const secs = Math.max(0, Math.floor((Date.now() - startTime.getTime()) / 1000));
    const h = Math.floor(secs / 3600);
    const m = Math.floor((secs % 3600) / 60);
    const s = secs % 60;
    const parts = h > 0 ? [h, m, s] : [m, s];
    el.textContent = `LIVE · ${parts.map((p, i) => (i === 0 ? p : String(p).padStart(2, "0"))).join(":")}`;
  }, 1000);
}

function stopUptimeTimer() {
  if (uptimeTimer) clearInterval(uptimeTimer);
  uptimeTimer = null;
}

function stopPlayback() {
  if (hls) {
    hls.destroy();
    hls = null;
  }
  videoEl.removeAttribute("src");
  videoEl.load();
}

function startPlayback(hlsUrl) {
  if (hls) return; // already playing
  if (window.Hls && window.Hls.isSupported()) {
    hls = new window.Hls({ lowLatencyMode: true, liveSyncDurationCount: 3 });
    hls.loadSource(hlsUrl);
    hls.attachMedia(videoEl);
    hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
      videoEl.play().catch(() => {});
    });
    hls.on(window.Hls.Events.ERROR, (_event, data) => {
      if (data.fatal) {
        hls.destroy();
        hls = null;
        scheduleReconnect(hlsUrl);
      }
    });
  } else if (videoEl.canPlayType("application/vnd.apple.mpegurl")) {
    videoEl.src = hlsUrl;
    videoEl.play().catch(() => {});
  }
}

function scheduleReconnect(hlsUrl) {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    startPlayback(hlsUrl);
  }, RECONNECT_MS);
}

async function poll() {
  try {
    const data = await getLive();
    const stream = (data.items || []).find((s) => s.key === STREAM_KEY);
    if (stream) {
      showLive(stream);
      startPlayback(stream.hls_url);
    } else {
      showOffline();
    }
  } catch {
    showOffline();
  }
}

function setupControls() {
  const playBtn = document.getElementById("play-btn");
  const playIcon = document.getElementById("play-icon");
  const muteBtn = document.getElementById("mute-btn");
  const volumeIcon = document.getElementById("volume-icon");
  const volumeSlider = document.getElementById("volume-slider");
  const fullscreenBtn = document.getElementById("fullscreen-btn");

  playBtn.addEventListener("click", () => {
    if (videoEl.paused) videoEl.play();
    else videoEl.pause();
  });
  videoEl.addEventListener("play", () => (playIcon.textContent = "pause"));
  videoEl.addEventListener("pause", () => (playIcon.textContent = "play_arrow"));

  function updateVolumeIcon() {
    if (videoEl.muted || videoEl.volume === 0) volumeIcon.textContent = "volume_off";
    else if (videoEl.volume < 0.5) volumeIcon.textContent = "volume_down";
    else volumeIcon.textContent = "volume_up";
    volumeSlider.value = videoEl.muted ? 0 : videoEl.volume;
  }
  muteBtn.addEventListener("click", () => {
    videoEl.muted = !videoEl.muted;
    updateVolumeIcon();
  });
  volumeSlider.addEventListener("input", () => {
    videoEl.volume = Number(volumeSlider.value);
    videoEl.muted = false;
    updateVolumeIcon();
  });
  updateVolumeIcon();

  fullscreenBtn.addEventListener("click", () => {
    toggleFullscreen(document.getElementById("player-container"), videoEl);
  });
}

let currentVisibility = "private";

function updateVisibilityButton() {
  const btn = document.getElementById("visibility-toggle-btn");
  btn.innerHTML = currentVisibility === "public"
    ? '<span class="material-symbols-outlined text-[20px]">public</span> Public'
    : '<span class="material-symbols-outlined text-[20px]">lock</span> Private';
}

/** Admin-only, and shown regardless of live/offline state - "at any time"
 * per the spec, since an admin might want to pre-approve a key before it
 * ever goes live, not just while watching it. */
async function setupVisibilityToggle() {
  const bar = document.getElementById("admin-visibility-bar");
  bar.classList.remove("hidden");
  bar.classList.add("flex");

  try {
    const cfg = await getLiveStreamConfig(STREAM_KEY);
    currentVisibility = cfg.visibility;
  } catch {
    currentVisibility = "private";
  }
  updateVisibilityButton();

  document.getElementById("visibility-toggle-btn").addEventListener("click", async () => {
    try {
      const result = currentVisibility === "public"
        ? await unpublishLiveStream(STREAM_KEY)
        : await publishLiveStream(STREAM_KEY);
      currentVisibility = result.visibility;
      updateVisibilityButton();
      showToast(currentVisibility === "public" ? "Stream published" : "Stream unpublished");
    } catch (err) {
      showToast(`Failed: ${err.message}`, { variant: "error" });
    }
  });
}

async function init() {
  const user = await requireUser();
  if (!user) return;

  renderNav({ active: "live", user });
  setupControls();
  if (user.role === "admin") await setupVisibilityToggle();
  poll();
  setInterval(poll, POLL_MS);
}

init();
