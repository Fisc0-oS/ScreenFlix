import { initUpload, uploadChunk, finalizeUpload, getVideoStatus, requireUser } from "./api.js";
import { renderNav, escapeHtml, showToast } from "./ui.js";

const CHUNK_SIZE = 5 * 1024 * 1024; // 5MB, per spec

const dropZone = document.getElementById("drop-zone");
const dropZoneText = dropZone.querySelector("p");
const fileInput = document.getElementById("file-input");
const titleInput = document.getElementById("title-input");
const descriptionInput = document.getElementById("description-input");
const tagInput = document.getElementById("tag-input");
const tagChipsEl = document.getElementById("tag-chips");
const progressPanel = document.getElementById("upload-progress-panel");
const progressFilename = document.getElementById("progress-filename");
const progressChunks = document.getElementById("progress-chunks");
const progressPercent = document.getElementById("progress-percent");
const progressSpeed = document.getElementById("progress-speed");
const progressBar = document.getElementById("progress-bar");
const progressStatus = document.getElementById("progress-status");
const submitBtns = [document.getElementById("submit-btn"), document.getElementById("submit-btn-mobile")];

let selectedFile = null;
let tags = [];
let uploading = false;

function setSubmitEnabled(enabled) {
  submitBtns.forEach((btn) => {
    btn.disabled = !enabled;
  });
}

["dragenter", "dragover", "dragleave", "drop"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (e) => {
    e.preventDefault();
    e.stopPropagation();
  });
});
["dragenter", "dragover"].forEach((eventName) => {
  dropZone.addEventListener(eventName, () => dropZone.classList.add("drag-active"));
});
["dragleave", "drop"].forEach((eventName) => {
  dropZone.addEventListener(eventName, () => dropZone.classList.remove("drag-active"));
});
dropZone.addEventListener("drop", (e) => {
  const file = e.dataTransfer.files?.[0];
  if (file) handleFileSelected(file);
});
dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  const file = fileInput.files?.[0];
  if (file) handleFileSelected(file);
});

function handleFileSelected(file) {
  selectedFile = file;
  if (!titleInput.value) {
    titleInput.value = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim();
  }
  dropZoneText.textContent = file.name;
  setSubmitEnabled(true);
}

function renderTagChips() {
  tagChipsEl.innerHTML = tags
    .map(
      (t, i) => `<span class="chip active flex items-center gap-1">${escapeHtml(t)}
        <button type="button" data-idx="${i}" class="tag-remove-btn leading-none">&times;</button>
      </span>`
    )
    .join("");
  tagChipsEl.querySelectorAll(".tag-remove-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      tags.splice(Number(btn.dataset.idx), 1);
      renderTagChips();
    });
  });
}

tagInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === ",") {
    e.preventDefault();
    const value = tagInput.value.trim().replace(/,$/, "");
    if (value && !tags.includes(value)) {
      tags.push(value);
      renderTagChips();
    }
    tagInput.value = "";
  } else if (e.key === "Backspace" && !tagInput.value && tags.length > 0) {
    tags.pop();
    renderTagChips();
  }
});

function formatSpeed(bytesPerSec) {
  if (!bytesPerSec || !Number.isFinite(bytesPerSec)) return "-- MB/s";
  return `${(bytesPerSec / (1024 * 1024)).toFixed(1)} MB/s`;
}

async function startUpload() {
  if (!selectedFile || uploading) return;

  uploading = true;
  setSubmitEnabled(false);
  progressPanel.classList.remove("hidden");
  progressFilename.textContent = selectedFile.name;
  progressStatus.textContent = "Uploading...";

  const totalChunks = Math.ceil(selectedFile.size / CHUNK_SIZE);
  const spark = new window.SparkMD5.ArrayBuffer();

  try {
    const initResp = await initUpload({
      filename: selectedFile.name,
      total_chunks: totalChunks,
      total_size: selectedFile.size,
      title: titleInput.value || selectedFile.name,
      description: descriptionInput.value || "",
      tags: tags.join(","),
    });
    const uploadId = initResp.upload_id;

    let uploadedBytes = 0;
    const startTime = performance.now();

    for (let i = 0; i < totalChunks; i += 1) {
      const start = i * CHUNK_SIZE;
      const end = Math.min(start + CHUNK_SIZE, selectedFile.size);
      const buffer = await selectedFile.slice(start, end).arrayBuffer();
      spark.append(buffer);
      await uploadChunk(uploadId, i, new Blob([buffer]));

      uploadedBytes += buffer.byteLength;
      const elapsedSec = (performance.now() - startTime) / 1000;
      const speed = uploadedBytes / Math.max(elapsedSec, 0.001);
      const percent = Math.round((uploadedBytes / selectedFile.size) * 100);

      progressPercent.textContent = `${percent}%`;
      progressBar.style.width = `${percent}%`;
      progressChunks.textContent = `chunk ${i + 1} / ${totalChunks}`;
      progressSpeed.textContent = formatSpeed(speed);
    }

    const checksum = spark.end();
    progressStatus.textContent = "Finalizing...";
    const finalizeResp = await finalizeUpload(uploadId, checksum);
    await pollProcessing(finalizeResp.id);
  } catch (err) {
    progressStatus.textContent = `Upload failed: ${err.message}`;
    showToast(`Upload failed: ${err.message}`, { variant: "error" });
    uploading = false;
    setSubmitEnabled(true);
  }
}

async function pollProcessing(videoId) {
  progressStatus.textContent = "Processing...";
  progressPercent.textContent = "100%";
  progressBar.style.width = "100%";

  const poll = async () => {
    try {
      const status = await getVideoStatus(videoId);
      if (status.status === "ready") {
        progressStatus.textContent = "Done! Redirecting...";
        window.location.href = `/player/${encodeURIComponent(videoId)}`;
        return;
      }
      if (status.status === "error") {
        progressStatus.textContent = "Processing failed on the server.";
        showToast("Processing failed on the server", { variant: "error" });
        uploading = false;
        return;
      }
      setTimeout(poll, 1500);
    } catch {
      setTimeout(poll, 1500);
    }
  };
  poll();
}

submitBtns.forEach((btn) => btn.addEventListener("click", startUpload));

async function init() {
  const user = await requireUser();
  if (!user) return;
  if (user.role !== "admin") {
    window.location.href = "/";
    return;
  }
  renderNav({ active: "upload", user });
}

init();
