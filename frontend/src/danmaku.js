// Shared danmaku pool policy: keep the newest 100 active messages (oldest
// evicted first); new arrivals jump ahead of the rotating backlog, and the
// remaining pool cycles round-robin. Deletions arrive via full active-list
// reconciliation using the existing messages endpoint.
export const DANMAKU_POOL_LIMIT = 100;

export function buildDanmakuPool(messages) {
  const unique = new Map();
  for (const message of messages || []) {
    if (message && message.id != null && message.body) {
      unique.set(message.id, message);
    }
  }
  return [...unique.values()]
    .sort((a, b) => b.id - a.id)
    .slice(0, DANMAKU_POOL_LIMIT);
}
