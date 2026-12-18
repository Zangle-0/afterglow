import { formatBytes } from "../utils.js";
import { useI18n } from "../i18n/index.jsx";

export default function StoragePanel({ storage, loading, error, onRefresh }) {
  const { t } = useI18n();
  const data = storage || null;
  const fs = data?.filesystem || {};
  const music = data?.theme_music || {};
  const legacy = data?.legacy || {};
  const events = data?.events || [];
  return (
    <section className="panel storage-panel" id="storage-panel">
      <div className="panel-title-row">
        <div>
          <h2>{t("admin.storageTitle")}</h2>
          <p className="pd">{t("admin.storageLead")}</p>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-small"
          onClick={onRefresh}
          disabled={loading}
        >
          {loading ? t("common.loading") : t("admin.storageRefresh")}
        </button>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {loading && !data ? (
        <p className="muted small-note">{t("admin.storageLoading")}</p>
      ) : data ? (
        <>
          <div className="storage-metrics">
            <div className="storage-metric">
              <span>{t("admin.storageData")}</span>
              <b>{formatBytes(data.data_dir_bytes)}</b>
            </div>
            <div className="storage-metric">
              <span>{t("admin.storageDatabase")}</span>
              <b>{formatBytes(data.database_bytes)}</b>
            </div>
            <div className="storage-metric">
              <span>{t("admin.storageFilesystem")}</span>
              <b>{formatBytes(fs.total_bytes)}</b>
              <small>
                {t("admin.storagePercent", { percent: Number(fs.used_percent || 0).toFixed(1) })} ·{" "}
                {t("admin.storageFree", { size: formatBytes(fs.free_bytes) })}
              </small>
            </div>
            <div className="storage-metric">
              <span>{t("admin.storageTotal")}</span>
              <b>{formatBytes(events.reduce((sum, row) => sum + (row.total_bytes || 0), 0))}</b>
              <small>{t("admin.storageFiles", { count: events.reduce((sum, row) => sum + (row.file_count || 0), 0) })}</small>
            </div>
          </div>
          <div className="storage-bar" aria-hidden="true">
            <i style={{ width: `${Math.min(100, Math.max(0, Number(fs.used_percent || 0)))}%` }} />
          </div>
          <div className="storage-subhead">{t("admin.storageEvents")}</div>
          {events.length ? (
            <div className="storage-events">
              {events.map((row) => (
                <div className="storage-event-row" key={row.event_id}>
                  <b>{row.name}</b>
                  <span>{t("admin.storageOriginal")}: {formatBytes(row.original_bytes)}</span>
                  <span>{t("admin.storageVariants")}: {formatBytes(row.variant_bytes)}</span>
                  <span>{t("admin.storageTotal")}: {formatBytes(row.total_bytes)}</span>
                  <span>{t("admin.storageFiles", { count: row.file_count })}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="muted small-note">{t("admin.storageNoEvents")}</p>
          )}
          <div className="storage-extra">
            <div>
              <b>{t("admin.storageMusic")}</b>
              <span>{t("admin.storageMusicSummary", { count: music.count || 0, size: formatBytes(music.bytes || 0) })}</span>
            </div>
            <div>
              <b>{t("admin.storageLegacy")}</b>
              <span>{formatBytes(legacy.bytes || 0)}</span>
              <small>{t("admin.storageLegacyNote")}</small>
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
