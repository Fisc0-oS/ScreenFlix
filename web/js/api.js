async function request(path, { method = "GET", apiKey = null, json = null, form = null } = {}) {
  const headers = {};
  if (apiKey) headers["X-API-Key"] = apiKey;
  let body;
  if (json !== null) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) {
    body = form;
  }

  const res = await fetch(path, { method, headers, body });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : detail;
    } catch {
      /* response wasn't JSON */
    }
    const err = new Error(detail || `Request failed: ${res.status}`);
    err.status = res.status;
    throw err;
  }
  if (res.status === 204) return null;
  const contentType = res.headers.get("content-type") || "";
  return contentType.includes("application/json") ? res.json() : res.text();
}

export async function getVideos({ page = 1, limit = 24, search = "", tag = "" } = {}) {
  const params = new URLSearchParams({ page: String(page), limit: String(limit) });
  if (search) params.set("search", search);
  if (tag && tag !== "All") params.set("tag", tag);
  return request(`/api/videos?${params}`);
}

export async function getVideo(id) {
  return request(`/api/videos/${encodeURIComponent(id)}`);
}

export async function getVideoStatus(id) {
  return request(`/api/videos/${encodeURIComponent(id)}/status`);
}

/** Call once when playback actually starts - not on every HLS/direct media request. */
export async function registerView(id) {
  return request(`/api/videos/${encodeURIComponent(id)}/view`, { method: "POST" });
}

export async function deleteVideo(id, apiKey) {
  return request(`/api/videos/${encodeURIComponent(id)}`, { method: "DELETE", apiKey });
}

export async function updateVideo(id, payload, apiKey) {
  return request(`/api/videos/${encodeURIComponent(id)}`, { method: "PATCH", apiKey, json: payload });
}

export async function editVideo(id, payload, apiKey) {
  return request(`/api/videos/${encodeURIComponent(id)}/edit`, { method: "POST", apiKey, json: payload });
}

/** Fail soft to "no live streams" if MediaMTX is unreachable. */
export async function getLive() {
  try {
    return await request("/api/live");
  } catch {
    return { items: [] };
  }
}

export async function initUpload(payload, apiKey) {
  return request("/api/upload/init", { method: "POST", apiKey, json: payload });
}

export async function uploadChunk(uploadId, chunkIndex, blob, apiKey) {
  const form = new FormData();
  form.set("upload_id", uploadId);
  form.set("chunk_index", String(chunkIndex));
  form.set("file", blob, `chunk_${chunkIndex}`);
  return request("/api/upload/chunk", { method: "POST", apiKey, form });
}

export async function getUploadStatus(uploadId) {
  return request(`/api/upload/${encodeURIComponent(uploadId)}/status`);
}

export async function finalizeUpload(uploadId, checksum, apiKey) {
  return request("/api/upload/finalize", { method: "POST", apiKey, json: { upload_id: uploadId, checksum } });
}

export function thumbnailUrl(id) {
  return `/api/thumbnails/${encodeURIComponent(id)}`;
}

export function directUrl(id) {
  return `/api/stream/${encodeURIComponent(id)}/direct`;
}

export function masterPlaylistUrl(id) {
  return `/api/stream/${encodeURIComponent(id)}/master.m3u8`;
}
