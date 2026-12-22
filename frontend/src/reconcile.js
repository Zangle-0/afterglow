// Shared gallery reconciliation policy for the guest page and the big screen.
//
// Live galleries grow through an incremental "since" cursor, so a photo the
// host deletes never shows up as a deletion event. A low-frequency full fetch
// reconciles the local list against the server's authoritative set instead.
//
// Race rule: the full fetch is a snapshot taken when the request starts. A row
// that arrived locally while the request was in flight is not in that snapshot
// and may be missing from the response even though it exists on the server, so
// removals are limited to ids captured in the snapshot.

export const RECONCILE_MS = 21000;
export const RECONCILE_BACKOFF_MAX_MS = 30000;

/** Delay before the next reconcile: 21s normally, exponential on failures. */
export function nextReconcileDelay(failures) {
  const count = Number(failures) || 0;
  if (count <= 0) return RECONCILE_MS;
  return Math.min(RECONCILE_MS * 2 ** count, RECONCILE_BACKOFF_MAX_MS);
}

/**
 * Merge a full server snapshot into the local upload list.
 *
 * - local rows missing from the snapshot are removed only when their id was in
 *   `snapshotIds` (captured before the request), so in-flight arrivals survive;
 * - rows that still exist refresh like_count / featured from the server;
 * - local order is preserved (no jumps while the wall is being watched).
 *
 * Returns { uploads, removedIds, updated }.
 */
export function reconcileGallery(local, serverRows, snapshotIds) {
  const server = new Map();
  for (const row of serverRows || []) {
    if (row && row.id != null) server.set(row.id, row);
  }
  const uploads = [];
  const removedIds = [];
  let updated = 0;
  for (const row of local || []) {
    if (!row || row.id == null) continue;
    const serverRow = server.get(row.id);
    if (!serverRow) {
      if (snapshotIds && snapshotIds.has(row.id)) removedIds.push(row.id);
      else uploads.push(row);
      continue;
    }
    const likeCount =
      serverRow.like_count != null ? serverRow.like_count : row.like_count;
    const featured =
      serverRow.featured != null ? Boolean(serverRow.featured) : row.featured;
    if (likeCount !== row.like_count || featured !== row.featured) updated += 1;
    uploads.push({ ...row, like_count: likeCount, featured });
  }
  return { uploads, removedIds, updated };
}
