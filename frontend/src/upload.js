import {
  ApiError,
  guestUploadComplete,
  guestUploadInit,
  guestUploadSession,
} from "./api.js";
import { sleep } from "./utils.js";

// D-2: one initial attempt + up to 8 automatic retries (backoff 1/2/4/8/16/32/32/32s).
// Stall window is 60s: on weak venue uplinks a chunk can sit in the socket
// buffer with no progress events while the server is still receiving, and a
// 20s window aborted those transfers forever (2026-12-20 live event).
const MAX_RETRIES = 8;
const CHUNK_ATTEMPTS = 1 + MAX_RETRIES;
const STALL_TIMEOUT_MS = 60000;

function retryDelay(retryIndex) {
  return Math.min(1000 * 2 ** (retryIndex - 1), 32000);
}

function isRetryable(err) {
  if (err && err.code === "session_busy") return true;
  const status = err && err.status !== undefined ? err.status : 0;
  return status === 0 || status >= 500 || status === 408 || status === 429;
}

export function uploadSessionKey(eventId, file) {
  return `pa_session_${eventId}_${file.name}_${file.size}_${file.lastModified || 0}`;
}

function readSessionId(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeSessionId(key, sessionId) {
  try {
    if (sessionId) window.localStorage.setItem(key, sessionId);
    else window.localStorage.removeItem(key);
  } catch {
    // Storage can be full or blocked (private mode); resume simply degrades.
  }
}

function parseXhrJson(xhr) {
  if (xhr.status === 204) return null;
  const text = xhr.responseText;
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { message: text };
  }
}

function xhrError(xhr) {
  const data = parseXhrJson(xhr);
  const error = data && data.error ? data.error : null;
  return new ApiError(
    xhr.status,
    error && error.code ? error.code : "request_failed",
    error && error.message
      ? error.message
      : data && data.message
        ? data.message
        : `HTTP ${xhr.status}`,
    error || data
  );
}

/**
 * D-2 chunk PUT via XMLHttpRequest: reports upload progress and aborts a
 * stalled chunk after STALL_TIMEOUT_MS without a progress event. 4xx business
 * errors are rejected immediately and are not retried by the caller.
 */
export function putChunkXhr(
  eventId,
  sessionId,
  index,
  blob,
  { onProgress, onStall, stallMs = STALL_TIMEOUT_MS, t = (key) => key } = {}
) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let settled = false;
    let stallTimer = null;

    function clearStall() {
      if (stallTimer) {
        clearTimeout(stallTimer);
        stallTimer = null;
      }
    }

    function armStall() {
      clearStall();
      stallTimer = setTimeout(() => {
        if (settled) return;
        settled = true;
        clearStall();
        if (onStall) onStall();
        try {
          xhr.abort();
        } catch {
          // ignore abort failure
        }
        reject(new ApiError(0, "upload_stalled", t("upload.notice.stalled")));
      }, stallMs);
    }

    function succeed(payload) {
      if (settled) return;
      settled = true;
      clearStall();
      resolve(payload);
    }

    function fail(err) {
      if (settled) return;
      settled = true;
      clearStall();
      reject(err);
    }

    xhr.open(
      "PUT",
      `/api/v1/events/${encodeURIComponent(eventId)}/uploads/${encodeURIComponent(
        sessionId
      )}/chunks/${index}`,
      true
    );
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (event) => {
      if (settled) return;
      armStall();
      if (onProgress && event && event.lengthComputable) {
        onProgress(event.loaded, event.total);
      }
    };
    xhr.upload.onload = () => {
      // Upload bytes reached the network layer; keep waiting for response
      // and refresh stall timer on progress/load.
      if (!settled) armStall();
    };
    xhr.onload = () => {
      if (settled) return;
      if (xhr.status >= 200 && xhr.status < 300) {
        succeed(parseXhrJson(xhr));
      } else {
        fail(xhrError(xhr));
      }
    };
    xhr.onerror = () =>
      fail(new ApiError(0, "network_error", t("upload.notice.stalled")));
    xhr.onabort = () => {
      if (!settled) {
        fail(new ApiError(0, "network_error", t("upload.notice.stalled")));
      }
    };
    xhr.ontimeout = () =>
      fail(new ApiError(0, "network_error", t("upload.notice.stalled")));
    armStall();
    xhr.send(blob);
  });
}

async function fetchSession(eventId, sessionId) {
  try {
    const data = await guestUploadSession(eventId, sessionId);
    return { ...data, state: data.state || "open" };
  } catch (err) {
    if (err && err.status === 404) return { state: "missing" };
    if (err && err.code === "session_closed") return { state: "closed" };
    throw err;
  }
}

async function syncSessionBeforeRetry(eventId, sessionId, received) {
  try {
    const info = await fetchSession(eventId, sessionId);
    if (info.state !== "open") return info;
    if (Array.isArray(info.received_chunks)) {
      for (const got of info.received_chunks) received.add(got);
    }
    return info;
  } catch {
    return null;
  }
}

async function putChunkWithRetry(
  eventId,
  sessionId,
  index,
  blob,
  onNotice,
  progressOptions = {}
) {
  let lastError = null;
  const t = progressOptions.t || ((key) => key);
  for (let attempt = 1; attempt <= CHUNK_ATTEMPTS; attempt += 1) {
    try {
      if (progressOptions.onChunkProgress) progressOptions.onChunkProgress(0);
      return await putChunkXhr(eventId, sessionId, index, blob, {
        onProgress: progressOptions.onChunkProgress,
        t,
      });
    } catch (err) {
      lastError = err;
      if (!isRetryable(err)) throw err;
      if (attempt >= CHUNK_ATTEMPTS) break;
      if (onNotice) {
        onNotice(
          t("upload.notice.retryChunk", {
            index: index + 1,
            attempt,
            max: MAX_RETRIES,
          })
        );
      }
      await sleep(retryDelay(attempt));
      if (progressOptions.received) {
        const info = await syncSessionBeforeRetry(
          eventId,
          sessionId,
          progressOptions.received
        );
        if (info && info.state === "open" && info.received_chunks) {
          if (progressOptions.onSynced) progressOptions.onSynced();
          if (progressOptions.received.has(index)) {
            return { received_chunks: info.received_chunks };
          }
        }
      }
    }
  }
  if (lastError && lastError.code === "upload_stalled") {
    throw new ApiError(
      0,
      "network_error",
      t("upload.notice.retriesExhausted")
    );
  }
  throw lastError || new Error("network error");
}

async function completeWithRetry(eventId, sessionId, onNotice, t = (key) => key) {
  let lastError = null;
  for (let attempt = 1; attempt <= CHUNK_ATTEMPTS; attempt += 1) {
    try {
      return await guestUploadComplete(eventId, sessionId);
    } catch (err) {
      lastError = err;
      if (!isRetryable(err)) throw err;
      if (attempt < CHUNK_ATTEMPTS) {
        if (onNotice) {
          onNotice(t("upload.notice.networkRetry", { attempt, max: MAX_RETRIES }));
        }
        await sleep(retryDelay(attempt));
      }
    }
  }
  throw lastError || new Error("network error");
}

async function completeWithMissingRetry(
  eventId,
  sessionId,
  file,
  chunkSize,
  received,
  onProgress,
  onNotice,
  t = (key) => key
) {
  const totalChunks = Math.max(Math.ceil(file.size / chunkSize), 1);
  const uploadMissing = async (missing) => {
    const ordered = [...missing].sort((a, b) => a - b);
    for (const index of ordered) {
      const start = index * chunkSize;
      const blob = file.slice(start, Math.min(file.size, start + chunkSize));
      const data = await putChunkWithRetry(
        eventId,
        sessionId,
        index,
        blob,
        onNotice,
        {
          received,
          t,
          onChunkProgress: (loaded) =>
            onProgress &&
            onProgress(
              Math.min(
                (received.size * chunkSize + loaded) / Math.max(file.size, 1),
                1
              )
            ),
          onSynced: () => {
            if (onProgress) {
              onProgress(Math.min(received.size / totalChunks, 1));
            }
          },
        }
      );
      for (const got of data.received_chunks || [index]) received.add(got);
      if (onProgress) onProgress(Math.min(received.size / totalChunks, 1));
    }
  };
  try {
    return await completeWithRetry(eventId, sessionId, onNotice, t);
  } catch (err) {
    if (err && err.code === "chunks_missing" && Array.isArray(err.details?.missing_chunks)) {
      if (onNotice) onNotice(t("upload.notice.missingChunks"));
      await uploadMissing(err.details.missing_chunks);
      return await completeWithRetry(eventId, sessionId, onNotice, t);
    }
    throw err;
  }
}

/**
 * Upload one file with the resumable chunk protocol.
 *
 * A session id is remembered in localStorage keyed by event + file identity.
 * On reload the session status is queried first, already-received chunks are
 * skipped, and an expired/closed session is restarted with a clear notice.
 * Chunk size always comes from the session (supports legacy 4MB sessions).
 */
export async function uploadFileWithResume({
  eventId,
  file,
  nickname,
  onProgress,
  onNotice,
  t = (key) => key,
}) {
  const key = uploadSessionKey(eventId, file);
  let sessionId = readSessionId(key);

  for (let round = 0; round < 2; round += 1) {
    try {
      let initData = null;
      let info = null;
      if (sessionId) {
        info = await fetchSession(eventId, sessionId);
        if (info.state === "completed") {
          const upload = await guestUploadComplete(eventId, sessionId);
          writeSessionId(key, null);
          if (onProgress) onProgress(1);
          return upload;
        }
        if (info.state === "open" && Number(info.total_size) === file.size) {
          if (onNotice) onNotice(t("upload.notice.restored"));
        } else {
          if (
            info.state === "expired" ||
            info.state === "aborted" ||
            info.state === "closed" ||
            info.state === "missing"
          ) {
            if (onNotice) onNotice(t("upload.notice.sessionRestarted"));
          }
          writeSessionId(key, null);
          sessionId = null;
          info = null;
        }
      }
      if (!sessionId) {
        initData = await guestUploadInit(eventId, {
          filename: file.name,
          total_size: file.size,
          nickname,
        });
        sessionId = initData.session_id;
        writeSessionId(key, sessionId);
        info = {
          session_id: sessionId,
          total_size: file.size,
          chunk_size: initData.chunk_size,
          received_chunks: [],
          state: "open",
        };
      }
      const chunkSize = Number(
        info.chunk_size || initData?.chunk_size || 1048576
      );
      const totalChunks = Math.ceil(file.size / chunkSize);
      const received = new Set(info.received_chunks || []);
      let maxReported = -1;
      const reportProgress = (value) => {
        if (!onProgress) return;
        const bounded = Math.min(Math.max(value, 0), 1);
        if (bounded > maxReported) {
          maxReported = bounded;
          onProgress(bounded);
        }
      };
      const emitProgress = (index, loaded) => {
        const base = Math.min(received.size * chunkSize, file.size);
        const inFlight = received.has(index) ? 0 : loaded || 0;
        reportProgress((base + inFlight) / Math.max(file.size, 1));
      };
      reportProgress(totalChunks ? received.size / totalChunks : 0);
      for (let index = 0; index < totalChunks; index += 1) {
        if (received.has(index)) continue;
        const start = index * chunkSize;
        const blob = file.slice(start, Math.min(file.size, start + chunkSize));
        const data = await putChunkWithRetry(
          eventId,
          sessionId,
          index,
          blob,
          onNotice,
          {
            received,
            t,
            onChunkProgress: (loaded) => emitProgress(index, loaded),
            onSynced: () => {
              reportProgress(received.size / Math.max(totalChunks, 1));
            },
          }
        );
        for (const got of data.received_chunks || [index]) received.add(got);
        reportProgress(received.size / Math.max(totalChunks, 1));
      }
      if (totalChunks === 0) reportProgress(1);
      const upload = await completeWithMissingRetry(
        eventId,
        sessionId,
        file,
        chunkSize,
        received,
        reportProgress,
        onNotice,
        t
      );
      writeSessionId(key, null);
      return upload;
    } catch (err) {
      if (err && err.code === "session_closed") {
        writeSessionId(key, null);
        sessionId = null;
        if (onNotice) onNotice(t("upload.notice.sessionRestarted"));
        continue;
      }
      throw err;
    }
  }
  throw new Error("upload session failed");
}
