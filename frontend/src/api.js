// Thin fetch wrapper around the /api/v1 contract. Only relative paths are
// used so the same build works under Vite's dev proxy and same-origin prod.

export class ApiError extends Error {
  constructor(status, code, message, details = null) {
    super(message || code || `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code || "request_failed";
    this.details = details;
  }
}

async function parseResponse(res) {
  if (res.status === 204) return null;
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { message: text };
  }
}

export async function apiRequest(path, options = {}) {
  const { method = "GET", json, body, headers = {}, signal } = options;
  const init = {
    method,
    credentials: "same-origin",
    headers: { ...headers },
    signal,
  };
  if (json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(json);
  } else if (body !== undefined) {
    init.body = body;
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError(0, "network_error", "");
  }
  const data = await parseResponse(res);
  if (!res.ok) {
    const error = data && data.error ? data.error : null;
    throw new ApiError(
      res.status,
      error && error.code ? error.code : "request_failed",
      error && error.message ? error.message : data && data.message ? data.message : `HTTP ${res.status}`,
      error || data
    );
  }
  return data;
}

// -- admin ------------------------------------------------------------

export function adminLogin(password) {
  return apiRequest("/api/v1/admin/login", {
    method: "POST",
    json: { password },
  });
}

export function adminLogout() {
  return apiRequest("/api/v1/admin/logout", { method: "POST" });
}

export function adminListEvents() {
  return apiRequest("/api/v1/admin/events");
}

export function adminCreateEvent(
  name,
  passcode = "",
  stripMetadata = true,
  theme = "afterglow",
  bgmEnabled = true
) {
  const body = {
    name,
    strip_metadata: Boolean(stripMetadata),
    theme,
    bgm_enabled: Boolean(bgmEnabled),
  };
  if (passcode) body.passcode = passcode;
  return apiRequest("/api/v1/admin/events", { method: "POST", json: body });
}

export function adminPatchEvent(eventId, patch) {
  return apiRequest(`/api/v1/admin/events/${encodeURIComponent(eventId)}`, {
    method: "PATCH",
    json: patch,
  });
}

export function adminListThemeMusic() {
  return apiRequest("/api/v1/admin/theme-music");
}

export function adminUploadThemeMusic(theme, file) {
  const body = new FormData();
  body.append("file", file);
  return apiRequest(
    `/api/v1/admin/theme-music/${encodeURIComponent(theme)}`,
    { method: "POST", body }
  );
}

export function adminDeleteThemeMusic(theme) {
  return apiRequest(
    `/api/v1/admin/theme-music/${encodeURIComponent(theme)}`,
    { method: "DELETE" }
  );
}

export function adminGetStorage() {
  return apiRequest("/api/v1/admin/storage");
}

export function adminResetUploadLikes(eventId, uploadId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/likes/reset`,
    { method: "POST" }
  );
}

export function adminGetEvent(eventId) {
  return apiRequest(`/api/v1/admin/events/${encodeURIComponent(eventId)}`);
}

export function adminToggleUpload(eventId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/toggle-upload`,
    { method: "POST" }
  );
}

export async function adminListUploads(eventId) {
  const all = [];
  let cursor = null;
  // Follow the contract's cursor pagination until every host-visible upload
  // (including deleted and failed rows) has been collected.
  for (let guard = 0; guard < 200; guard += 1) {
    const params = new URLSearchParams({ limit: "500" });
    if (cursor !== null) params.set("cursor", String(cursor));
    const page = await apiRequest(
      `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads?${params.toString()}`
    );
    all.push(...(page.uploads || []));
    cursor = page.next_cursor;
    if (cursor === null || cursor === undefined) break;
  }
  return all;
}

export function adminDeleteUpload(eventId, uploadId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/delete`,
    { method: "POST" }
  );
}

export function adminRestoreUpload(eventId, uploadId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/restore`,
    { method: "POST" }
  );
}

export function adminRetryUpload(eventId, uploadId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/retry`,
    { method: "POST" }
  );
}

export function adminArchiveEvent(eventId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/archive`,
    { method: "POST" }
  );
}

export function adminUnarchiveEvent(eventId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/unarchive`,
    { method: "POST" }
  );
}

export function adminFeatureUpload(eventId, uploadId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/feature`,
    { method: "POST" }
  );
}

export function adminUnfeatureUpload(eventId, uploadId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/unfeature`,
    { method: "POST" }
  );
}

export function adminExportZipUrl(eventId) {
  return `/api/v1/admin/events/${encodeURIComponent(eventId)}/export.zip`;
}

export async function adminListMessages(eventId, { status = "all" } = {}) {
  const all = [];
  let cursor = null;
  for (let guard = 0; guard < 200; guard += 1) {
    const params = new URLSearchParams({ limit: "100", status });
    if (cursor !== null) params.set("cursor", String(cursor));
    const page = await apiRequest(
      `/api/v1/admin/events/${encodeURIComponent(eventId)}/messages?${params.toString()}`
    );
    all.push(...(page.messages || []));
    cursor = page.next_cursor;
    if (cursor === null || cursor === undefined) break;
  }
  return all;
}

export function adminDeleteMessage(eventId, messageId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/messages/${messageId}/delete`,
    { method: "POST" }
  );
}

export function adminRestoreMessage(eventId, messageId) {
  return apiRequest(
    `/api/v1/admin/events/${encodeURIComponent(eventId)}/messages/${messageId}/restore`,
    { method: "POST" }
  );
}

// -- guest ------------------------------------------------------------

export function guestGetEvent(eventId) {
  return apiRequest(`/api/v1/events/${encodeURIComponent(eventId)}`);
}

export function guestUnlock(eventId, passcode) {
  return apiRequest(`/api/v1/events/${encodeURIComponent(eventId)}/unlock`, {
    method: "POST",
    json: { passcode },
  });
}

export async function guestGetGallery(
  eventId,
  { since, cursor, limit = 100, uploader, sort } = {}
) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (since !== undefined && since !== null) params.set("since", String(since));
  else if (cursor !== undefined && cursor !== null) params.set("cursor", String(cursor));
  if (uploader) params.set("uploader", uploader);
  if (sort === "hot") params.set("sort", "hot");
  return apiRequest(
    `/api/v1/events/${encodeURIComponent(eventId)}/gallery?${params.toString()}`
  );
}

export async function guestGetAllGallery(eventId, { uploader, sort } = {}) {
  const all = [];
  let cursor = null;
  let nextSince = null;
  for (let guard = 0; guard < 200; guard += 1) {
    const page = await guestGetGallery(eventId, { cursor, limit: 200, uploader, sort });
    all.push(...(page.uploads || []));
    if (!nextSince && page.next_since) nextSince = page.next_since;
    cursor = page.next_cursor;
    if (cursor === null || cursor === undefined) break;
  }
  return { uploads: all, next_since: nextSince };
}

export async function guestGetGallerySince(eventId, since, uploader) {
  const all = [];
  // Contract v1.4: since is an opaque ready_at|id cursor returned as
  // next_since; the frontend only echoes it back without parsing.
  let bound = since;
  let nextSince = since;
  for (let guard = 0; guard < 50; guard += 1) {
    const page = await guestGetGallery(eventId, {
      since: bound || undefined,
      limit: 200,
      uploader,
    });
    const rows = page.uploads || [];
    all.push(...rows);
    nextSince = page.next_since || bound;
    if (!rows.length) break;
    if (!nextSince || nextSince === bound) break;
    bound = nextSince;
    if (rows.length < 200) break;
  }
  return { uploads: all, next_since: nextSince };
}

export function guestUploadInit(eventId, { filename, total_size, nickname }) {
  return apiRequest(`/api/v1/events/${encodeURIComponent(eventId)}/uploads/init`, {
    method: "POST",
    json: { filename, total_size, nickname },
  });
}

export function guestUploadSession(eventId, sessionId) {
  return apiRequest(
    `/api/v1/events/${encodeURIComponent(eventId)}/uploads/${encodeURIComponent(sessionId)}`
  );
}

export function guestUploadComplete(eventId, sessionId) {
  return apiRequest(
    `/api/v1/events/${encodeURIComponent(eventId)}/uploads/${encodeURIComponent(sessionId)}/complete`,
    { method: "POST" }
  );
}

export function guestUploadStatus(eventId, uploadId) {
  return apiRequest(
    `/api/v1/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/status`
  );
}

export async function guestGetMessages(
  eventId,
  { since, cursor, limit = 100 } = {}
) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (since !== undefined && since !== null) params.set("since", String(since));
  else if (cursor !== undefined && cursor !== null) params.set("cursor", String(cursor));
  return apiRequest(
    `/api/v1/events/${encodeURIComponent(eventId)}/messages?${params.toString()}`
  );
}

export async function guestGetAllMessages(eventId) {
  const all = [];
  let cursor = null;
  for (let guard = 0; guard < 200; guard += 1) {
    const page = await guestGetMessages(eventId, { cursor, limit: 100 });
    all.push(...(page.messages || []));
    cursor = page.next_cursor;
    if (cursor === null || cursor === undefined) break;
  }
  return all;
}

export async function guestGetMessagesSince(eventId, since) {
  const all = [];
  let sinceBound = since;
  for (let guard = 0; guard < 50; guard += 1) {
    const page = await guestGetMessages(eventId, {
      since: sinceBound,
      limit: 100,
    });
    all.push(...(page.messages || []));
    if (page.next_cursor === null || page.next_cursor === undefined) break;
    sinceBound = page.next_cursor;
  }
  return all;
}

export function guestPostMessage(eventId, { nickname, body }) {
  return apiRequest(`/api/v1/events/${encodeURIComponent(eventId)}/messages`, {
    method: "POST",
    json: { nickname, body },
  });
}

export function guestToggleLike(eventId, uploadId) {
  return apiRequest(
    `/api/v1/events/${encodeURIComponent(eventId)}/uploads/${uploadId}/like`,
    { method: "POST" }
  );
}

export function guestThemeMusicUrl(eventId) {
  return `/api/v1/events/${encodeURIComponent(eventId)}/theme-music`;
}

export function healthz() {
  return apiRequest("/healthz");
}
