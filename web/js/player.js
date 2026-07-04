import {
  getVideo,
  getVideos,
  getVideoStatus,
  deleteVideo,
  updateVideo,
  editVideo,
  publishVideo,
  unpublishVideo,
  registerView,
  requireUser,
  directUrl,
  masterPlaylistUrl,
  thumbnailUrl,
} from "./api.js";
import {
  renderNav,
  escapeHtml,
  formatDuration,
  formatViews,
  formatRelativeDate,
  qualityBadge,
  toggleFullscreen,
  showToast,
} from "./ui.js";

const videoId = window.location.pathname.split("/").filter(Boolean)[1];
const videoEl = document.getElementById("video-el");

let hls = null;
let videoData = null;
let viewCounted = false;
let usingDirect = false;
let currentUser = null;

async function loadVideo() {
  try {
    videoData = await getVideo(videoId);
  } catch {
    document.getElementById("player-view").classList.add("hidden");
    document.getElementById("not-found-view").classList.remove("hidden");
    document.getElementById("not-found-view").classList.add("flex");
    return;
  }
  renderMeta(videoData);
  setupAdminControls();
  setupPlayback(videoData);
  loadMoreRecordings(videoData.id);
}

function renderMeta(v) {
  document.title = `${v.title} — ScreenFlix`;
  document.getElementById("video-title").textContent = v.title;

  const badge = qualityBadge(v.height);
  const metaParts = [
    formatRelativeDate(v.created_at),
    formatDuration(v.duration),
    v.width && v.height ? `${v.width}x${v.height}` : null,
    `${formatViews(v.view_count)} views`,
  ].filter(Boolean);
  document.getElementById("video-meta").innerHTML = [
    badge ? `<span class="glass-panel px-2 py-0.5 rounded font-label-sm text-label-sm">${badge}</span>` : "",
    ...metaParts.map((p) => `<span>${escapeHtml(p)}</span>`),
  ]
    .filter(Boolean)
    .join('<span class="opacity-50">&middot;</span>');

  document.getElementById("video-tags").innerHTML = (v.tags || [])
    .map((t) => `<span class="chip">${escapeHtml(t)}</span>`)
    .join("");

  const descEl = document.getElementById("video-description");
  descEl.textContent = v.description || "No description.";
  setupDescriptionToggle();

  const downloadBtn = document.getElementById("download-btn");
  downloadBtn.href = directUrl(v.id);
  downloadBtn.setAttribute("download", `${v.title}.mp4`);
}

/** Edit/trim/delete/publish are all admin-only server-side already - this
 * just keeps a viewer (who could never reach a private video's player page
 * in the first place, and would 403 on every one of these regardless) from
 * seeing controls that would never work for them. */
function setupAdminControls() {
  const isAdmin = currentUser?.role === "admin";
  ["edit-video-btn", "edit-btn", "delete-btn", "publish-toggle-btn"].forEach((id) => {
    document.getElementById(id).classList.toggle("hidden", !isAdmin);
  });
  if (isAdmin) updatePublishButton();
}

function updatePublishButton() {
  const isPrivate = videoData.visibility === "private";
  document.getElementById("private-badge").classList.toggle("hidden", !isPrivate);
  document.getElementById("publish-toggle-btn").innerHTML = isPrivate
    ? '<span class="material-symbols-outlined text-[20px]">public</span> Publish'
    : '<span class="material-symbols-outlined text-[20px]">lock</span> Unpublish';
}

function setupDescriptionToggle() {
  const descEl = document.getElementById("video-description");
  const toggle = document.getElementById("desc-toggle");
  if (descEl.textContent.length < 140) return;
  descEl.classList.add("line-clamp-2", "md:line-clamp-none");
  toggle.classList.remove("hidden");
  toggle.classList.add("block");
  toggle.addEventListener("click", () => {
    const collapsed = descEl.classList.toggle("line-clamp-2");
    toggle.textContent = collapsed ? "Show more" : "Show less";
  });
}

function setupPlayback(v) {
  if (v.hls_ready) {
    startHls(v);
  } else {
    useDirect(false);
  }
}

function startHls() {
  usingDirect = false;
  const manifestUrl = masterPlaylistUrl(videoData.id);

  if (window.Hls && window.Hls.isSupported()) {
    hls = new window.Hls({ lowLatencyMode: false });
    hls.loadSource(manifestUrl);
    hls.attachMedia(videoEl);
    hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
      buildQualityOptions(hls.levels);
      videoEl.play().catch(() => {});
    });
    hls.on(window.Hls.Events.ERROR, (_event, data) => {
      if (data.fatal) {
        console.error("hls.js fatal error, falling back to /direct", data);
        useDirect(true);
      }
    });
  } else if (videoEl.canPlayType("application/vnd.apple.mpegurl")) {
    // Safari's native HLS manages its own ABR; only expose Original as a choice.
    videoEl.src = manifestUrl;
    buildQualityOptions([]);
    videoEl.play().catch(() => {});
  } else {
    useDirect(false);
  }
}

function useDirect(preserveTime) {
  const currentTime = preserveTime ? videoEl.currentTime : 0;
  if (hls) {
    hls.destroy();
    hls = null;
  }
  usingDirect = true;
  videoEl.src = directUrl(videoData.id);
  setActiveQualityLabel("Original 4K");
  videoEl.addEventListener(
    "loadedmetadata",
    () => {
      if (preserveTime) videoEl.currentTime = currentTime;
      videoEl.play().catch(() => {});
    },
    { once: true }
  );
  if (qualityOptions.length === 0) {
    buildQualityOptions([]);
  }
}

let qualityOptions = [];

function buildQualityOptions(levels) {
  const options = [];
  if (levels.length > 0) {
    options.push({ id: "auto", label: "Auto" });
    const seen = new Set();
    levels.forEach((level, idx) => {
      const label = level.height >= 1080 ? "1080p" : level.height >= 480 ? "480p Data Saver" : `${level.height}p`;
      if (!seen.has(label)) {
        seen.add(label);
        options.push({ id: String(idx), label });
      }
    });
  }
  options.push({ id: "original", label: "Original 4K" });
  qualityOptions = options;
  renderQualityMenus(options);
}

function renderQualityMenus(options) {
  const optionHtml = (o) => `
    <button type="button" data-quality="${o.id}" data-label="${escapeHtml(o.label)}"
      class="w-full text-left px-3 py-2 rounded-md hover:bg-white/5 font-body-md text-body-md text-on-surface">
      ${escapeHtml(o.label)}
    </button>`;
  const sheetOptionHtml = (o) => `
    <button type="button" data-quality="${o.id}" data-label="${escapeHtml(o.label)}"
      class="w-full flex items-center justify-between p-4 rounded-xl border border-transparent hover:bg-white/5">
      <span class="font-body-md text-body-md">${escapeHtml(o.label)}</span>
    </button>`;

  const dropdown = document.getElementById("quality-dropdown");
  const sheetList = document.getElementById("quality-sheet-options");
  dropdown.innerHTML = options.map(optionHtml).join("");
  sheetList.innerHTML = options.map(sheetOptionHtml).join("");

  [...dropdown.querySelectorAll("[data-quality]"), ...sheetList.querySelectorAll("[data-quality]")].forEach((btn) => {
    btn.addEventListener("click", () => {
      selectQuality(btn.dataset.quality, btn.dataset.label);
      dropdown.classList.add("hidden");
      closeQualitySheet();
    });
  });

  if (!usingDirect) {
    setActiveQualityLabel(options[0]?.label || "Auto");
  }
}

function selectQuality(optionId, label) {
  const preserveTime = videoEl.currentTime || 0;

  if (optionId === "original") {
    useDirect(true);
    return;
  }

  if (!hls || usingDirect) {
    // Coming back from Original (or Safari-native) into an hls.js-managed level.
    startHls();
    hls.once(window.Hls.Events.MANIFEST_PARSED, () => {
      videoEl.currentTime = preserveTime;
      hls.currentLevel = optionId === "auto" ? -1 : Number(optionId);
      setActiveQualityLabel(label);
    });
    return;
  }

  hls.currentLevel = optionId === "auto" ? -1 : Number(optionId);
  setActiveQualityLabel(label);
}

function setActiveQualityLabel(label) {
  document.getElementById("quality-label").textContent = label;
}

function closeQualitySheet() {
  document.getElementById("quality-sheet").classList.add("translate-y-full");
  document.getElementById("quality-sheet-backdrop").classList.add("hidden");
}

document.getElementById("quality-btn").addEventListener("click", () => {
  const isMobile = window.matchMedia("(max-width: 767px)").matches;
  if (isMobile) {
    document.getElementById("quality-sheet").classList.remove("translate-y-full");
    document.getElementById("quality-sheet-backdrop").classList.remove("hidden");
  } else {
    document.getElementById("quality-dropdown").classList.toggle("hidden");
  }
});
document.getElementById("quality-sheet-backdrop").addEventListener("click", closeQualitySheet);
document.getElementById("quality-sheet-close").addEventListener("click", closeQualitySheet);

function setupControls() {
  const playBtn = document.getElementById("play-btn");
  const playIcon = document.getElementById("play-icon");
  const timeline = document.getElementById("timeline");
  const progressBar = document.getElementById("timeline-progress");
  const bufferedBar = document.getElementById("timeline-buffered");
  const currentTimeEl = document.getElementById("current-time");
  const durationEl = document.getElementById("duration-time");
  const muteBtn = document.getElementById("mute-btn");
  const volumeIcon = document.getElementById("volume-icon");
  const volumeSlider = document.getElementById("volume-slider");
  const fullscreenBtn = document.getElementById("fullscreen-btn");

  function togglePlay() {
    if (videoEl.paused) videoEl.play();
    else videoEl.pause();
  }
  playBtn.addEventListener("click", togglePlay);
  videoEl.addEventListener("click", togglePlay);
  videoEl.addEventListener("play", () => {
    playIcon.textContent = "pause";
  });
  videoEl.addEventListener("pause", () => {
    playIcon.textContent = "play_arrow";
  });
  videoEl.addEventListener("playing", () => {
    if (viewCounted) return;
    viewCounted = true;
    registerView(videoId).catch(() => {});
  });

  videoEl.addEventListener("timeupdate", () => {
    if (videoEl.duration) {
      progressBar.style.width = `${(videoEl.currentTime / videoEl.duration) * 100}%`;
      currentTimeEl.textContent = formatDuration(videoEl.currentTime);
    }
  });
  videoEl.addEventListener("loadedmetadata", () => {
    durationEl.textContent = formatDuration(videoEl.duration);
  });
  videoEl.addEventListener("progress", () => {
    if (videoEl.buffered.length && videoEl.duration) {
      const end = videoEl.buffered.end(videoEl.buffered.length - 1);
      bufferedBar.style.width = `${(end / videoEl.duration) * 100}%`;
    }
  });

  timeline.addEventListener("click", (e) => {
    const rect = timeline.getBoundingClientRect();
    const ratio = Math.min(Math.max((e.clientX - rect.left) / rect.width, 0), 1);
    if (videoEl.duration) videoEl.currentTime = ratio * videoEl.duration;
  });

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

  fullscreenBtn.addEventListener("click", () => {
    toggleFullscreen(document.getElementById("player-container"), videoEl);
  });
}

function setupKeyboardShortcuts() {
  document.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA") return;

    switch (e.key.toLowerCase()) {
      case " ":
      case "k":
        e.preventDefault();
        if (videoEl.paused) videoEl.play();
        else videoEl.pause();
        break;
      case "f":
        document.getElementById("fullscreen-btn").click();
        break;
      case "m":
        document.getElementById("mute-btn").click();
        break;
      case "arrowleft":
        videoEl.currentTime = Math.max(0, videoEl.currentTime - 10);
        break;
      case "arrowright":
        videoEl.currentTime = Math.min(videoEl.duration || Infinity, videoEl.currentTime + 10);
        break;
      case "arrowup":
        e.preventDefault();
        videoEl.volume = Math.min(1, videoEl.volume + 0.1);
        document.getElementById("volume-slider").value = videoEl.volume;
        break;
      case "arrowdown":
        e.preventDefault();
        videoEl.volume = Math.max(0, videoEl.volume - 0.1);
        document.getElementById("volume-slider").value = videoEl.volume;
        break;
      default:
        break;
    }
  });
}

async function loadMoreRecordings(excludeId) {
  try {
    const data = await getVideos({ page: 1, limit: 8 });
    const items = (data.items || []).filter((v) => v.id !== excludeId);
    document.getElementById("more-recordings").innerHTML = items
      .map(
        (v) => `
      <a href="/player/${encodeURIComponent(v.id)}" class="flex gap-3 group">
        <div class="relative w-32 aspect-video rounded-md overflow-hidden shrink-0 glass-panel">
          <div class="absolute inset-0 bg-cover bg-center group-hover:scale-105 transition-transform"
            style="background-image:url('${thumbnailUrl(v.id)}')"></div>
          <div class="absolute bottom-1 right-1 bg-black/60 px-1 rounded font-label-sm text-[10px] text-white">${formatDuration(v.duration)}</div>
        </div>
        <div class="min-w-0">
          <h3 class="font-body-md text-body-md font-medium truncate">${escapeHtml(v.title)}</h3>
          <p class="font-body-md text-sm text-on-surface-variant/60">${formatRelativeDate(v.created_at)}</p>
        </div>
      </a>`
      )
      .join("");
  } catch {
    /* non-critical */
  }
}

let editTags = [];

function renderEditTagChips() {
  const chipsEl = document.getElementById("edit-tag-chips");
  chipsEl.innerHTML = editTags
    .map(
      (t, i) => `<span class="chip active flex items-center gap-1">${escapeHtml(t)}
        <button type="button" data-idx="${i}" class="edit-tag-remove-btn leading-none">&times;</button>
      </span>`
    )
    .join("");
  chipsEl.querySelectorAll(".edit-tag-remove-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      editTags.splice(Number(btn.dataset.idx), 1);
      renderEditTagChips();
    });
  });
}

function openEditModal() {
  if (!videoData) return;
  document.getElementById("edit-title-input").value = videoData.title || "";
  document.getElementById("edit-description-input").value = videoData.description || "";
  editTags = [...(videoData.tags || [])];
  renderEditTagChips();
  document.getElementById("edit-modal-backdrop").classList.remove("hidden");
  document.getElementById("edit-modal").classList.remove("hidden");
  document.getElementById("edit-modal").classList.add("flex");
}

function closeEditModal() {
  document.getElementById("edit-modal-backdrop").classList.add("hidden");
  document.getElementById("edit-modal").classList.add("hidden");
  document.getElementById("edit-modal").classList.remove("flex");
}

function setupEditModal() {
  const tagInput = document.getElementById("edit-tag-input");

  document.getElementById("edit-btn").addEventListener("click", openEditModal);
  document.getElementById("edit-modal-close").addEventListener("click", closeEditModal);
  document.getElementById("edit-modal-backdrop").addEventListener("click", closeEditModal);
  document.getElementById("edit-cancel-btn").addEventListener("click", closeEditModal);

  tagInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      const value = tagInput.value.trim().replace(/,$/, "");
      if (value && !editTags.includes(value)) {
        editTags.push(value);
        renderEditTagChips();
      }
      tagInput.value = "";
    } else if (e.key === "Backspace" && !tagInput.value && editTags.length > 0) {
      editTags.pop();
      renderEditTagChips();
    }
  });

  document.getElementById("edit-save-btn").addEventListener("click", async () => {
    const title = document.getElementById("edit-title-input").value.trim();
    if (!title) {
      showToast("Title can't be empty", { variant: "error" });
      return;
    }
    const description = document.getElementById("edit-description-input").value;
    try {
      videoData = await updateVideo(videoId, { title, description, tags: editTags });
      renderMeta(videoData);
      closeEditModal();
      showToast("Details updated");
    } catch (err) {
      showToast(`Update failed: ${err.message}`, { variant: "error" });
    }
  });
}

let editVideoMode = "trim";
let trimStart = 0;
let trimEnd = 0;
let cutRanges = [];
let pendingCutStart = null;
let draggingHandle = null;
let editSaving = false;

function clampTime(t) {
  const duration = videoData?.duration || 0;
  return Math.min(Math.max(t, 0), duration);
}

function timeToPct(t) {
  const duration = videoData?.duration || 1;
  return (clampTime(t) / duration) * 100;
}

function renderEditTimeline() {
  const keptEl = document.getElementById("edit-timeline-kept");
  const cutsEl = document.getElementById("edit-timeline-cuts");
  const startHandle = document.getElementById("trim-handle-start");
  const endHandle = document.getElementById("trim-handle-end");
  const pendingMarker = document.getElementById("edit-timeline-cut-marker");

  if (editVideoMode === "trim") {
    keptEl.style.display = "block";
    keptEl.style.left = `${timeToPct(trimStart)}%`;
    keptEl.style.width = `${Math.max(0, timeToPct(trimEnd) - timeToPct(trimStart))}%`;
    startHandle.style.display = "block";
    endHandle.style.display = "block";
    startHandle.style.left = `${timeToPct(trimStart)}%`;
    endHandle.style.left = `${timeToPct(trimEnd)}%`;
    cutsEl.innerHTML = "";
    pendingMarker.classList.add("hidden");
  } else {
    keptEl.style.display = "none";
    startHandle.style.display = "none";
    endHandle.style.display = "none";
    cutsEl.innerHTML = cutRanges
      .map(
        ([s, e]) =>
          `<div class="absolute top-0 h-full bg-error/70 rounded-full" style="left:${timeToPct(s)}%;width:${Math.max(0, timeToPct(e) - timeToPct(s))}%"></div>`
      )
      .join("");
    if (pendingCutStart != null) {
      pendingMarker.classList.remove("hidden");
      pendingMarker.style.left = `${timeToPct(pendingCutStart)}%`;
    } else {
      pendingMarker.classList.add("hidden");
    }
  }

  document.getElementById("trim-start-label").textContent = formatDuration(trimStart);
  document.getElementById("trim-end-label").textContent = formatDuration(trimEnd);
  renderCutRangesList();
}

function renderCutRangesList() {
  const list = document.getElementById("cut-ranges-list");
  if (cutRanges.length === 0) {
    list.innerHTML = '<span class="font-body-md text-body-md text-on-surface-variant/60">No cut ranges yet.</span>';
    return;
  }
  list.innerHTML = cutRanges
    .map(
      ([s, e], i) => `
    <div class="flex items-center justify-between glass-panel rounded-md px-3 py-2">
      <span class="font-body-md text-body-md">${formatDuration(s)} &ndash; ${formatDuration(e)}</span>
      <button type="button" data-idx="${i}" class="cut-range-remove-btn text-error">
        <span class="material-symbols-outlined text-[18px]">delete</span>
      </button>
    </div>`
    )
    .join("");
  list.querySelectorAll(".cut-range-remove-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      cutRanges.splice(Number(btn.dataset.idx), 1);
      renderEditTimeline();
    });
  });
}

function setEditMode(mode) {
  editVideoMode = mode;
  document.querySelectorAll(".edit-mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.editMode === mode);
  });
  document.getElementById("trim-controls").classList.toggle("hidden", mode !== "trim");
  document.getElementById("cut-controls").classList.toggle("flex", mode === "cut");
  document.getElementById("cut-controls").classList.toggle("hidden", mode !== "cut");
  renderEditTimeline();
}

function openEditPanel() {
  if (!videoData) return;
  editVideoMode = "trim";
  trimStart = 0;
  trimEnd = videoData.duration || 0;
  cutRanges = [];
  pendingCutStart = null;
  document.getElementById("edit-title-output-input").value = `${videoData.title} (edited)`;
  document.getElementById("edit-progress").classList.add("hidden");
  setEditSaving(false);
  setEditMode("trim");
  document.getElementById("edit-panel").classList.remove("hidden");
  document.getElementById("edit-panel").classList.add("flex");
}

function closeEditPanel() {
  document.getElementById("edit-panel").classList.add("hidden");
  document.getElementById("edit-panel").classList.remove("flex");
}

function setupEditPanelDrag() {
  const timelineEl = document.getElementById("edit-timeline");
  const startHandle = document.getElementById("trim-handle-start");
  const endHandle = document.getElementById("trim-handle-end");

  function ratioFromEvent(e) {
    const rect = timelineEl.getBoundingClientRect();
    return Math.min(Math.max((e.clientX - rect.left) / rect.width, 0), 1);
  }

  function bindHandle(handle, which) {
    handle.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      e.stopPropagation();
      handle.setPointerCapture(e.pointerId);
      draggingHandle = which;
    });
    handle.addEventListener("pointermove", (e) => {
      if (draggingHandle !== which) return;
      const t = ratioFromEvent(e) * (videoData?.duration || 0);
      if (which === "start") {
        trimStart = Math.max(0, Math.min(t, trimEnd - 0.1));
      } else {
        trimEnd = Math.min(videoData?.duration || 0, Math.max(t, trimStart + 0.1));
      }
      renderEditTimeline();
    });
    handle.addEventListener("pointerup", (e) => {
      handle.releasePointerCapture(e.pointerId);
      draggingHandle = null;
    });
  }

  bindHandle(startHandle, "start");
  bindHandle(endHandle, "end");

  timelineEl.addEventListener("click", (e) => {
    if (draggingHandle) return;
    const ratio = ratioFromEvent(e);
    videoEl.currentTime = ratio * (videoData?.duration || 0);
  });
}

function setEditSaving(saving) {
  editSaving = saving;
  document.getElementById("edit-progress").classList.toggle("hidden", !saving);
  document.getElementById("edit-panel-save").disabled = saving;
  document.getElementById("edit-panel-save").classList.toggle("opacity-50", saving);
}

async function pollEditStatus(newId) {
  for (let i = 0; i < 60; i++) {
    let status;
    try {
      status = await getVideoStatus(newId);
    } catch {
      break;
    }
    if (status.status === "ready") {
      showToast("New video is ready");
      window.location.href = `/player/${newId}`;
      return;
    }
    if (status.status === "error") {
      showToast("Editing failed while processing", { variant: "error" });
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 1500));
  }
  showToast("Still processing - check the library shortly");
}

async function saveEdit() {
  if (editSaving) return;

  const title = document.getElementById("edit-title-output-input").value.trim();
  let payload;
  if (editVideoMode === "trim") {
    if (trimEnd - trimStart < 0.2) {
      showToast("Trim range is too short", { variant: "error" });
      return;
    }
    payload = { mode: "trim", start: trimStart, end: trimEnd, title: title || undefined };
  } else {
    if (cutRanges.length === 0) {
      showToast("Add at least one cut range first", { variant: "error" });
      return;
    }
    payload = { mode: "cut", ranges: cutRanges, title: title || undefined };
  }

  setEditSaving(true);
  try {
    const res = await editVideo(videoId, payload);
    await pollEditStatus(res.id);
  } catch (err) {
    showToast(`Edit failed: ${err.message}`, { variant: "error" });
  } finally {
    setEditSaving(false);
  }
}

function setupEditPanel() {
  document.getElementById("edit-video-btn").addEventListener("click", openEditPanel);
  document.getElementById("edit-panel-close").addEventListener("click", closeEditPanel);
  document.getElementById("edit-panel-cancel").addEventListener("click", closeEditPanel);

  document.querySelectorAll(".edit-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => setEditMode(btn.dataset.editMode));
  });

  document.getElementById("trim-start-set").addEventListener("click", () => {
    trimStart = Math.max(0, Math.min(videoEl.currentTime, trimEnd - 0.1));
    renderEditTimeline();
  });
  document.getElementById("trim-end-set").addEventListener("click", () => {
    trimEnd = Math.min(videoData?.duration || 0, Math.max(videoEl.currentTime, trimStart + 0.1));
    renderEditTimeline();
  });

  document.getElementById("cut-mark-start").addEventListener("click", () => {
    pendingCutStart = videoEl.currentTime;
    document.getElementById("cut-pending-label").textContent =
      `Start marked at ${formatDuration(pendingCutStart)} - now mark the end`;
    renderEditTimeline();
  });
  document.getElementById("cut-mark-end").addEventListener("click", () => {
    if (pendingCutStart == null) {
      showToast("Mark a cut start first", { variant: "error" });
      return;
    }
    const start = Math.min(pendingCutStart, videoEl.currentTime);
    const end = Math.max(pendingCutStart, videoEl.currentTime);
    if (end - start < 0.1) {
      showToast("Cut range is too short", { variant: "error" });
      return;
    }
    cutRanges.push([start, end]);
    pendingCutStart = null;
    document.getElementById("cut-pending-label").textContent = "";
    renderEditTimeline();
  });

  document.getElementById("edit-panel-save").addEventListener("click", saveEdit);

  setupEditPanelDrag();
}

document.getElementById("share-btn").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(window.location.href);
    showToast("Link copied to clipboard");
  } catch {
    showToast("Couldn't copy link", { variant: "error" });
  }
});

document.getElementById("delete-btn").addEventListener("click", async () => {
  if (!window.confirm("Delete this recording? This cannot be undone.")) return;
  try {
    await deleteVideo(videoId);
    showToast("Recording deleted");
    window.location.href = "/";
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, { variant: "error" });
  }
});

document.getElementById("publish-toggle-btn").addEventListener("click", async () => {
  try {
    videoData = videoData.visibility === "private" ? await publishVideo(videoId) : await unpublishVideo(videoId);
    updatePublishButton();
    showToast(videoData.visibility === "public" ? "Video published" : "Video unpublished");
  } catch (err) {
    showToast(`Failed: ${err.message}`, { variant: "error" });
  }
});

async function init() {
  currentUser = await requireUser();
  if (!currentUser) return;

  renderNav({ active: null, user: currentUser });
  setupControls();
  setupKeyboardShortcuts();
  setupEditModal();
  setupEditPanel();
  loadVideo();
}

init();
