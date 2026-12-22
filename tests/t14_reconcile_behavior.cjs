// Copyright 2026 Zangle
// SPDX-License-Identifier: Apache-2.0
// R1 frontend behaviour test for frontend/src/reconcile.js (gallery reconcile).
// Runs the real module in Node with plain objects; prints one JSON line.
const assert = require("assert");
const path = require("path");
const { pathToFileURL } = require("url");

async function main() {
  const moduleUrl = pathToFileURL(
    path.join(__dirname, "..", "frontend", "src", "reconcile.js")
  ).href;
  const {
    RECONCILE_MS,
    RECONCILE_BACKOFF_MAX_MS,
    nextReconcileDelay,
    reconcileGallery,
  } = await import(moduleUrl);

  // Deletion: snapshot rows missing from the server set are removed, and the
  // survivors keep local order while refreshing like_count / featured.
  const local = [
    { id: 3, like_count: 0, featured: false },
    { id: 2, like_count: 2, featured: false },
    { id: 1, like_count: 0, featured: false },
  ];
  const server = [
    { id: 3, like_count: 7, featured: true },
    { id: 1, like_count: 0, featured: false },
  ];
  const result = reconcileGallery(local, server, new Set([1, 2, 3]));
  assert.deepStrictEqual(result.removedIds, [2]);
  assert.deepStrictEqual(result.uploads.map((row) => row.id), [3, 1]);
  assert.strictEqual(result.uploads[0].like_count, 7);
  assert.strictEqual(result.uploads[0].featured, true);
  assert.strictEqual(result.updated, 1);

  // Race: a row that arrived after the request snapshot is kept even though
  // the (older) response does not contain it.
  const raced = reconcileGallery(
    [{ id: 4, like_count: 0, featured: false }, { id: 1 }],
    [{ id: 1 }],
    new Set([1])
  );
  assert.deepStrictEqual(raced.removedIds, []);
  assert.deepStrictEqual(raced.uploads.map((row) => row.id), [4, 1]);

  // Everything deleted: the snapshot rows are reported, nothing is invented.
  const emptied = reconcileGallery([{ id: 5 }], [], new Set([5]));
  assert.deepStrictEqual(emptied.removedIds, [5]);
  assert.deepStrictEqual(emptied.uploads, []);

  // Backoff: 21s normally, capped at 30s once failures start.
  assert.strictEqual(nextReconcileDelay(0), RECONCILE_MS);
  assert.strictEqual(nextReconcileDelay(1), RECONCILE_BACKOFF_MAX_MS);
  assert.strictEqual(nextReconcileDelay(5), RECONCILE_BACKOFF_MAX_MS);

  console.log(
    JSON.stringify({
      ok: true,
      removed: result.removedIds,
      updated: result.updated,
      backoff: [nextReconcileDelay(0), nextReconcileDelay(1)],
    })
  );
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
