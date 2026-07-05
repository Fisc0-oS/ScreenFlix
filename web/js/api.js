const LOGIN_PATH = "/login";

/** Any 401 means the session is missing/expired - bounce to /login with a
 * `next` so the user lands back where they were. The login page's own
 * request (checkAuth: false) is the one exception, since a failed login
 * attempt should show an inline error, not redirect to itself. */
function redirectToLogin() {
  if (window.location.pathname === LOGIN_PATH) return;
  const next = encodeURIComponent(window.location.pathname + window.location.search);
  window.location.href = `${LOGIN_PATH}?next=${next}`;
}

async function request(path, { method = "GET", json = null, form = null, checkAuth = true } = {}) {
  const headers = {};
  let body;
  if (json !== null) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) {
    body = form;
  }

  const res = await fetch(path, { method, headers, body, credentials: "same-origin" });
  if (res.status === 401 && checkAuth) {
    redirectToLogin();
    throw new Error("Authentication required");
  }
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

export async function login(username, password) {
  return request("/api/auth/login", { method: "POST", json: { username, password }, checkAuth: false });
}

export async function logout() {
  return request("/api/auth/logout", { method: "POST", checkAuth: false });
}

/** Returns the current user, or null if there is no valid session (instead
 * of redirecting) - callers that need to gate a whole page should redirect
 * themselves so they can attach a `next` back to the right place. */
export async function getMe() {
  try {
    return await request("/api/auth/me", { checkAuth: false });
  } catch (err) {
    if (err.status === 401) return null;
    throw err;
  }
}

/** Resolves the current user, redirecting to /login (with a `next` back to
 * this page) if there isn't one. Every page but /login itself should call
 * this before rendering anything - `if (!user) return;` after calling it,
 * since the redirect is already underway. */
export async function requireUser() {
  const user = await getMe();
  if (!user) {
    redirectToLogin();
    return null;
  }
  return user;
}

export async function changePassword(currentPassword, newPassword) {
  return request("/api/auth/change-password", {
    method: "POST",
    json: { current_password: currentPassword, new_password: newPassword },
  });
}

export async function getUsers() {
  return request("/api/users");
}

export async function createUser(username, password) {
  return request("/api/users", { method: "POST", json: { username, password } });
}

export async function deleteUser(id) {
  return request(`/api/users/${encodeURIComponent(id)}`, { method: "DELETE" });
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

export async function deleteVideo(id) {
  return request(`/api/videos/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function updateVideo(id, payload) {
  return request(`/api/videos/${encodeURIComponent(id)}`, { method: "PATCH", json: payload });
}

export async function editVideo(id, payload) {
  return request(`/api/videos/${encodeURIComponent(id)}/edit`, { method: "POST", json: payload });
}

export async function publishVideo(id) {
  return request(`/api/videos/${encodeURIComponent(id)}/publish`, { method: "POST" });
}

export async function unpublishVideo(id) {
  return request(`/api/videos/${encodeURIComponent(id)}/unpublish`, { method: "POST" });
}

/** Fail soft to "no live streams" if MediaMTX is unreachable. */
export async function getLive() {
  try {
    return await request("/api/live");
  } catch {
    return { items: [] };
  }
}

/** Admin-only: a stream key's configured visibility, regardless of whether
 * it's currently broadcasting. */
export async function getLiveStreamConfig(key) {
  return request(`/api/live/${encodeURIComponent(key)}`);
}

export async function publishLiveStream(key) {
  return request(`/api/live/${encodeURIComponent(key)}/publish`, { method: "POST" });
}

export async function unpublishLiveStream(key) {
  return request(`/api/live/${encodeURIComponent(key)}/unpublish`, { method: "POST" });
}

export async function initUpload(payload) {
  return request("/api/upload/init", { method: "POST", json: payload });
}

export async function uploadChunk(uploadId, chunkIndex, blob) {
  const form = new FormData();
  form.set("upload_id", uploadId);
  form.set("chunk_index", String(chunkIndex));
  form.set("file", blob, `chunk_${chunkIndex}`);
  return request("/api/upload/chunk", { method: "POST", form });
}

export async function getUploadStatus(uploadId) {
  return request(`/api/upload/${encodeURIComponent(uploadId)}/status`);
}

export async function finalizeUpload(uploadId, checksum) {
  return request("/api/upload/finalize", { method: "POST", json: { upload_id: uploadId, checksum } });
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
