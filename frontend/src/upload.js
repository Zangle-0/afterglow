import {
  guestUploadChunk,
  guestUploadComplete,
  guestUploadInit,
  guestUploadSession,
} from "./api.js";
import { sleep } from "./utils.js";

const CHUNK_ATTEMPTS = 3;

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

async function putChunkWithRetry(eventId, sessionId, index, blob, onNotice) {
  let lastError = null;
  for (let attempt = 1; attempt <= CHUNK_ATTEMPTS; attempt += 1) {
    try {
      return await guestUploadChunk(eventId, sessionId, index, blob);
    } catch (err) {
      lastError = err;
      const status = err && err.status !== undefined ? err.status : 0;
      const retryable =
        status === 0 || status >= 500 || status === 408 || status === 429;
      if (!retryable) throw err;
      if (attempt < CHUNK_ATTEMPTS) {
        if (onNotice) {
          onNotice(`网络波动，正在重试分片 ${index + 1}（第 ${attempt + 1}/${CHUNK_ATTEMPTS} 次）…`);
        }
        await sleep(400 * attempt);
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
  onNotice
) {
  const uploadMissing = async (missing) => {
    const ordered = [...missing].sort((a, b) => a - b);
    const totalChunks = Math.max(Math.ceil(file.size / chunkSize), 1);
    for (const index of ordered) {
      const start = index * chunkSize;
      const blob = file.slice(start, Math.min(file.size, start + chunkSize));
      const data = await putChunkWithRetry(eventId, sessionId, index, blob, onNotice);
      for (const got of data.received_chunks || [index]) received.add(got);
      if (onProgress) onProgress(Math.min(received.size / totalChunks, 1));
    }
  };
  try {
    return await guestUploadComplete(eventId, sessionId);
  } catch (err) {
    if (err && err.code === "chunks_missing" && Array.isArray(err.details?.missing_chunks)) {
      if (onNotice) onNotice("发现分片缺失，正在自动补齐…");
      await uploadMissing(err.details.missing_chunks);
      return await guestUploadComplete(eventId, sessionId);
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
 */
export async function uploadFileWithResume({
  eventId,
  file,
  nickname,
  onProgress,
  onNotice,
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
          if (onNotice) onNotice("已恢复上次上传，继续传输剩余分片…");
        } else {
          if (info.state === "expired" || info.state === "aborted" || info.state === "closed") {
            if (onNotice) onNotice("上次上传会话已过期，已自动重新开始");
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
      const chunkSize = Number(info.chunk_size || initData?.chunk_size || 4194304);
      const totalChunks = Math.ceil(file.size / chunkSize);
      const received = new Set(info.received_chunks || []);
      if (onProgress) {
        onProgress(totalChunks ? Math.min(received.size / totalChunks, 1) : 0);
      }
      for (let index = 0; index < totalChunks; index += 1) {
        if (received.has(index)) continue;
        const start = index * chunkSize;
        const blob = file.slice(start, Math.min(file.size, start + chunkSize));
        const data = await putChunkWithRetry(eventId, sessionId, index, blob, onNotice);
        for (const got of data.received_chunks || [index]) received.add(got);
        if (onProgress) onProgress(Math.min(received.size / Math.max(totalChunks, 1), 1));
      }
      if (totalChunks === 0 && onProgress) onProgress(1);
      const upload = await completeWithMissingRetry(
        eventId,
        sessionId,
        file,
        chunkSize,
        received,
        onProgress,
        onNotice
      );
      writeSessionId(key, null);
      return upload;
    } catch (err) {
      if (err && err.code === "session_closed") {
        writeSessionId(key, null);
        sessionId = null;
        if (onNotice) onNotice("上次上传会话已过期，已自动重新开始");
        continue;
      }
      throw err;
    }
  }
  throw new Error("upload session failed");
}
