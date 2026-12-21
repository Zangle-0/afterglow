// Copyright 2026 Zangle
// SPDX-License-Identifier: Apache-2.0
// H4 frontend behaviour test for frontend/src/upload.js on a weak uplink.
// Runs real upload.js against a virtual clock, mocked XHR and mocked fetch.
const assert = require("assert");
const path = require("path");
const { pathToFileURL } = require("url");

const CHUNK_SIZE = 262144;
const TOTAL_SIZE = 700000; // 3 chunks at 256 KB
const FILE_NAME = "weak-uplink.jpg";

const timers = new Map();
let nextTimerId = 1;
let now = 0;

globalThis.setTimeout = (fn, ms = 0, ...args) => {
  const id = nextTimerId++;
  timers.set(id, { at: now + Math.max(0, Number(ms) || 0), fn, args });
  return id;
};
globalThis.clearTimeout = (id) => {
  timers.delete(id);
};

const storage = new Map();
globalThis.window = {
  localStorage: {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  },
};

const state = {
  chunks: new Set(),
  attempts: {},
  drops: 0,
  aborts: 0,
  progressEvents: [],
  completeCalls: 0,
};

function scheduleTimer(ms, fn) {
  globalThis.setTimeout(fn, ms);
}

class FakeXMLHttpRequest {
  constructor() {
    this.status = 0;
    this.responseText = "";
    this.upload = {};
    this.aborted = false;
  }
  open(method, url) {
    this.method = method;
    this.url = url;
  }
  setRequestHeader() {}
  abort() {
    state.aborts += 1;
    this.aborted = true;
  }
  send() {
    const match = /\/chunks\/(\d+)$/.exec(this.url);
    assert(match, `unexpected XHR url: ${this.url}`);
    const index = Number(match[1]);
    state.attempts[index] = (state.attempts[index] || 0) + 1;
    const attempt = state.attempts[index];
    // 30s between progress events, each accepted chunk finishes at 45s.
    // chunk 1: first attempt drops after the server stored it (no retransmit).
    // chunk 2: first attempt drops before storage (two drops total); retry succeeds.
    const dropsFirst = index === 1 || index === 2;
    const outcome = dropsFirst && attempt === 1 ? "drop" : "success";
    const storeBeforeDrop = index === 1;
    scheduleTimer(30000, () => {
      if (this.aborted) return;
      state.progressEvents.push({ index, attempt, at: now });
      if (this.upload.onprogress) {
        this.upload.onprogress({
          lengthComputable: true,
          loaded: CHUNK_SIZE / 2,
          total: CHUNK_SIZE,
        });
      }
    });
    scheduleTimer(45000, () => {
      if (this.aborted) return;
      if (outcome === "success") {
        state.chunks.add(index);
        this.status = 200;
        this.responseText = JSON.stringify({
          received_chunks: [...state.chunks].sort((a, b) => a - b),
        });
        if (this.onload) this.onload();
      } else {
        state.drops += 1;
        if (storeBeforeDrop) state.chunks.add(index);
        this.status = 0;
        if (this.onerror) this.onerror();
      }
    });
  }
}
globalThis.XMLHttpRequest = FakeXMLHttpRequest;

function jsonResponse(status, body) {
  const text = JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => text,
  };
}

const sessionInfo = () => ({
  session_id: "sid-weak",
  total_size: TOTAL_SIZE,
  chunk_size: CHUNK_SIZE,
  received_chunks: [...state.chunks].sort((a, b) => a - b),
  state: "open",
});

globalThis.fetch = async (url, init = {}) => {
  const method = (init.method || "GET").toUpperCase();
  if (url.endsWith("/uploads/init") && method === "POST") {
    return jsonResponse(201, {
      session_id: "sid-weak",
      chunk_size: CHUNK_SIZE,
      expires_at: "2099-01-01T00:00:00Z",
    });
  }
  if (/\/uploads\/sid-weak\/complete$/.test(url) && method === "POST") {
    state.completeCalls += 1;
    const missing = [];
    for (let i = 0; i < 3; i += 1) if (!state.chunks.has(i)) missing.push(i);
    if (missing.length) {
      return jsonResponse(409, {
        error: {
          code: "chunks_missing",
          message: "Some chunks are missing.",
          missing_chunks: missing,
        },
      });
    }
    return jsonResponse(201, {
      id: 42,
      kind: "photo",
      uploader_label: "Alex",
      original_filename: FILE_NAME,
    });
  }
  if (/\/uploads\/sid-weak$/.test(url) && method === "GET") {
    return jsonResponse(200, sessionInfo());
  }
  throw new Error(`unexpected fetch ${method} ${url}`);
};

async function flushMicrotasks() {
  for (let i = 0; i < 50; i += 1) await Promise.resolve();
}

function nextTimer() {
  let selectedId = null;
  let selected = null;
  for (const [id, timer] of timers) {
    if (!selected || timer.at < selected.at) {
      selected = timer;
      selectedId = id;
    }
  }
  if (!selected) return false;
  timers.delete(selectedId);
  now = selected.at;
  selected.fn(...selected.args);
  return true;
}

async function main() {
  const uploadModule = await import(
    pathToFileURL(path.resolve(__dirname, "..", "frontend", "src", "upload.js")).href
  );
  const file = {
    name: FILE_NAME,
    size: TOTAL_SIZE,
    lastModified: 123456,
    slice(start, end) {
      const length = Math.max(0, Math.min(end, TOTAL_SIZE) - start);
      return { size: length };
    },
  };
  const progress = [];
  const notices = [];
  let settled = false;
  let result = null;
  let failure = null;
  const promise = uploadModule
    .uploadFileWithResume({
      eventId: "ev-weak",
      file,
      nickname: "Alex",
      onProgress: (value) => progress.push(value),
      onNotice: (message) => notices.push(message),
      t: (key) => key,
    })
    .then(
      (value) => {
        result = value;
        settled = true;
      },
      (err) => {
        failure = err;
        settled = true;
      }
    );

  const virtualLimit = 10 * 60 * 1000;
  while (!settled && now < virtualLimit) {
    await flushMicrotasks();
    if (settled) break;
    if (!nextTimer()) await flushMicrotasks();
  }
  await promise;
  await flushMicrotasks();

  assert.ifError(failure);
  assert(result && result.id === 42, `upload did not complete: ${JSON.stringify(result)}`);
  assert.strictEqual(state.aborts, 0, "stall timer must not abort under 30s progress gaps");
  assert.strictEqual(state.drops, 2, "test should simulate exactly two connection drops");
  assert.deepStrictEqual(state.attempts, { 0: 1, 1: 1, 2: 2 });
  assert.deepStrictEqual([...state.chunks].sort((a, b) => a - b), [0, 1, 2]);
  assert(progress.length > 0 && progress[progress.length - 1] === 1,
    `final progress should be 1, got ${JSON.stringify(progress)}`);
  for (let i = 1; i < progress.length; i += 1) {
    assert(progress[i] >= progress[i - 1], `progress went backwards: ${JSON.stringify(progress)}`);
  }
  assert(state.completeCalls >= 1, "complete was never called");
  assert(notices.length >= 2, `expected retry notices, got ${JSON.stringify(notices)}`);
  const progressTimes = state.progressEvents.filter((event) => event.index === 0);
  assert(progressTimes.length >= 1 && progressTimes[0].at === 30000,
    `chunk 0 progress should land at 30s: ${JSON.stringify(state.progressEvents)}`);
  console.log(JSON.stringify({
    ok: true,
    resultId: result.id,
    attempts: state.attempts,
    drops: state.drops,
    aborts: state.aborts,
    progress,
    notices,
    finalVirtualMs: now,
  }));
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
