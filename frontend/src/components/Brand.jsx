export default function Brand({ tag = "", compact = false }) {
  return (
    <span className={`brand ${compact ? "compact" : ""}`}>
      <span className="zh">追忆</span>
      <span className="en">Afterglow</span>
      {tag ? <span className="tag">{tag}</span> : null}
    </span>
  );
}
