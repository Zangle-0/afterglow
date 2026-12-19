import { useCallback, useEffect, useRef, useState } from "react";
import {
  adminArchiveEvent,
  adminCreateEvent,
  adminDeleteMessage,
  adminDeleteUpload,
  adminExportZipUrl,
  adminFeatureUpload,
  adminGetEvent,
  adminGetStorage,
  adminListEvents,
  adminListMessages,
  adminListUploads,
  adminLogin,
  adminLogout,
  adminPatchEvent,
  adminResetUploadLikes,
  adminRestoreMessage,
  adminRestoreUpload,
  adminRetryUpload,
  adminToggleUpload,
  adminUnarchiveEvent,
  adminUnfeatureUpload,
  healthz,
} from "../api.js";
import Brand from "../components/Brand.jsx";
import HealthBanner from "../components/HealthBanner.jsx";
import QrCode from "../components/QrCode.jsx";
import StoragePanel from "../components/StoragePanel.jsx";
import ThemeMusicControl from "../components/ThemeMusicControl.jsx";
import ThemePicker from "../components/ThemePicker.jsx";
import { useToast } from "../components/Toast.jsx";
import {
  IconArchive,
  IconCopy,
  IconDownload,
  IconHeart,
  IconImage,
  IconLock,
  IconMessage,
  IconPlay,
  IconRefresh,
  IconRetry,
  IconScreen,
  IconStar,
  IconTrash,
  IconUpload,
  IconVideo,
} from "../icons.jsx";
import { Link, useRouter } from "../router.jsx";
import { LanguageSwitcher, useI18n } from "../i18n/index.jsx";
import {
  avatarColor,
  copyText,
  errorMessage,
  failureCodeLabel,
  formatBytes,
  formatDateTime,
  formatShortTime,
  guestShareInfo,
  hostThumbUrl,
  initials,
  mediaFor,
} from "../utils.js";
import { applyTheme } from "../themes.js";

function LoginView({ onLogin, error, pending }) {
  const { t } = useI18n();
  const [password, setPassword] = useState("");
  return (
    <div className="admin-login-page">
      <div className="admin-login-glow" aria-hidden="true" />
      <div className="admin-login-top">
        <Brand tag={t("app.adminTag")} />
        <LanguageSwitcher />
      </div>
      <div className="admin-login-card">
        <span className="eyebrow">HOST CONSOLE</span>
        <h1>{t("admin.loginTitle")}</h1>
        <p className="pd">{t("admin.loginLead")}</p>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (!password) {
              onLogin("");
              return;
            }
            onLogin(password);
          }}
          className="login-form"
        >
          <label htmlFor="admin-password">{t("admin.passwordLabel")}</label>
          <input
            id="admin-password"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder={t("admin.passwordPlaceholder")}
            autoComplete="current-password"
            autoFocus
            required
          />
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button type="submit" className="btn btn-main" disabled={pending}>
            {pending ? t("guest.verifying") : t("admin.enter")}
          </button>
        </form>
      </div>
    </div>
  );
}

function SetupRequired() {
  const { t } = useI18n();
  return (
    <div className="admin-login-page">
      <div className="admin-login-glow" aria-hidden="true" />
      <div className="admin-login-top">
        <Brand tag={t("app.adminTag")} />
        <LanguageSwitcher />
      </div>
      <div className="admin-login-card">
        <span className="eyebrow">SETUP REQUIRED</span>
        <h1>{t("admin.setupTitle")}</h1>
        <p className="pd">
          {t("admin.setupBefore")}
          <code>ADMIN_PASSWORD</code>
          {t("admin.setupMiddle")}
          <code>.env.example</code>
          {t("admin.setupAfter")}
        </p>
      </div>
    </div>
  );
}

function EventListView({
  events,
  loading,
  error,
  onRefresh,
  onCreate,
  creating,
  createError,
  onToggleUpload,
  busyIds,
  storage,
  storageLoading,
  storageError,
  onRefreshStorage,
}) {
  const { locale, t } = useI18n();
  const { navigate } = useRouter();
  const [name, setName] = useState("");
  const [passcode, setPasscode] = useState("");
  const [stripMetadata, setStripMetadata] = useState(true);
  const [theme, setTheme] = useState("afterglow");
  const [bgmEnabled, setBgmEnabled] = useState(true);

  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim()) return;
    const created = await onCreate(
      name.trim(),
      passcode.trim(),
      stripMetadata,
      theme,
      bgmEnabled
    );
    if (created) {
      setName("");
      setPasscode("");
      setStripMetadata(true);
      setTheme("afterglow");
      setBgmEnabled(true);
    }
  };

  const focusCreate = () => {
    const panel = document.getElementById("create-event");
    if (panel) panel.scrollIntoView({ behavior: "smooth", block: "start" });
    const input = document.getElementById("event-name");
    if (input) input.focus({ preventScroll: true });
  };

  return (
    <>
      <div className="admin-head">
        <div>
          <span className="eyebrow">EVENTS</span>
          <h1>{t("admin.eventsTitle")}</h1>
          <p className="lead">{t("admin.eventsLead")}</p>
        </div>
        <div className="admin-head-actions">
          <button type="button" className="btn btn-main btn-small" onClick={focusCreate}>
            <IconUpload width="15" height="15" />
            {t("admin.newEvent")}
          </button>
          <button type="button" className="btn btn-ghost btn-small" onClick={onRefresh}>
            <IconRefresh width="15" height="15" />
            {t("admin.refresh")}
          </button>
        </div>
      </div>

      <div className="panel create-panel" id="create-event">
        <div className="create-head">
          <h2>{t("admin.newEventTitle")}</h2>
          <p className="pd">{t("admin.newEventLead")}</p>
        </div>
        <form className="create-form" onSubmit={submit}>
          <section className="form-group" aria-labelledby="create-group-basic">
            <h3 className="form-group-title" id="create-group-basic">
              {t("admin.groupBasic")}
            </h3>
            <div className="create-basic-grid">
              <div className="field">
                <label htmlFor="event-name">{t("admin.nameLabel")}</label>
                <input
                  id="event-name"
                  type="text"
                  maxLength={120}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder={t("admin.namePlaceholder")}
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="event-passcode">{t("admin.passcodeLabel")}</label>
                <input
                  id="event-passcode"
                  type="text"
                  maxLength={64}
                  value={passcode}
                  onChange={(event) => setPasscode(event.target.value)}
                  placeholder={t("admin.passcodePlaceholder")}
                  autoComplete="off"
                />
              </div>
            </div>
          </section>

          <section className="form-group" aria-labelledby="create-group-theme">
            <h3 className="form-group-title" id="create-group-theme">
              {t("admin.groupTheme")}
            </h3>
            <ThemePicker value={theme} onChange={setTheme} />
            <ThemeMusicControl theme={theme} />
          </section>

          <section className="form-group" aria-labelledby="create-group-privacy">
            <h3 className="form-group-title" id="create-group-privacy">
              {t("admin.groupPrivacy")}
            </h3>
            <div className="toggle-list">
              <div className="toggle-row">
                <div className="ti">
                  <div className="tt">{t("admin.stripLabel")}</div>
                  <div className="td">{t("admin.stripImmutable")}</div>
                </div>
                <button
                  type="button"
                  id="event-strip-metadata"
                  role="switch"
                  aria-checked={stripMetadata}
                  aria-label={t("admin.stripLabel")}
                  className={`sw ${stripMetadata ? "on" : ""}`}
                  onClick={() => setStripMetadata((value) => !value)}
                >
                  <span className="visually-hidden">{t("admin.stripLabel")}</span>
                </button>
              </div>
              <div className="toggle-row">
                <div className="ti">
                  <div className="tt">{t("admin.bgmLabel")}</div>
                  <div className="td">{t("admin.bgmHint")}</div>
                </div>
                <button
                  type="button"
                  id="create-bgm-enabled"
                  role="switch"
                  aria-checked={bgmEnabled}
                  aria-label={t("admin.bgmLabel")}
                  className={`sw ${bgmEnabled ? "on" : ""}`}
                  onClick={() => setBgmEnabled((value) => !value)}
                >
                  <span className="visually-hidden">{t("admin.bgmLabel")}</span>
                </button>
              </div>
            </div>
          </section>

          <div className="create-actions">
            <button type="submit" className="btn btn-main create-submit" disabled={creating}>
              {creating ? t("admin.creating") : t("admin.create")}
            </button>
            {createError ? <span className="form-error" role="alert">{createError}</span> : null}
            <p className="create-note small-note">{t("admin.createNote")}</p>
          </div>
        </form>
      </div>

      <StoragePanel
        storage={storage}
        loading={storageLoading}
        error={storageError}
        onRefresh={onRefreshStorage}
      />

      <section className="events-section" aria-busy={loading}>
        <div className="section-title-row">
          <h2>{t("admin.allEvents")}</h2>
          <span className="muted">{t("admin.eventCount", { count: events.length })}</span>
        </div>
        {loading && !events.length ? (
          <div className="gallery-loading">
            <div className="spinner" aria-hidden="true" />
            <p>{t("admin.loadingEvents")}</p>
          </div>
        ) : error && !events.length ? (
          <div className="state-box">
            <p>{error}</p>
            <button type="button" className="btn btn-main btn-small" onClick={onRefresh}>
              <IconRetry width="15" height="15" />
              {t("common.retry")}
            </button>
          </div>
        ) : events.length ? (
          <div className="event-list">
            {events.map((item) => {
              const failed = Number(item.failed_count || 0);
              const busy = busyIds.has(item.id);
              return (
                <article
                  key={item.id}
                  className="event-card panel"
                  onClick={(event) => {
                    if (event.target.closest("button,a")) return;
                    navigate(`/admin/events/${encodeURIComponent(item.id)}`);
                  }}
                >
                  <div className="event-card-main">
                    <Link
                      to={`/admin/events/${encodeURIComponent(item.id)}`}
                      className="event-card-title"
                    >
                      <h3>{item.name}</h3>
                    </Link>
                    <div className="event-card-stats-inline">
                      <span>
                        <b>{item.photo_count ?? 0}</b> {t("admin.statPhotos")}
                      </span>
                      <span>
                        <b>{item.video_count ?? 0}</b> {t("admin.statVideos")}
                      </span>
                      <span>
                        <b>{item.message_count ?? 0}</b> {t("admin.messagesShort")}
                      </span>
                      <span className="muted">
                        {t("admin.lastUpload", {
                          time: item.last_upload_at ? formatDateTime(item.last_upload_at, locale) : "—",
                        })}
                      </span>
                    </div>
                  </div>
                  {item.archived ? (
                    <span className="pill warm event-archived-badge">
                      <IconArchive width="12" height="12" />
                      {t("admin.archived")}
                    </span>
                  ) : null}
                  {failed > 0 ? (
                    <span className="pill bad event-failed-badge">
                      {t("admin.failedCount", { count: failed })}
                    </span>
                  ) : null}
                  <div className="event-card-controls">
                    {item.requires_passcode ? (
                      <span className="pill warm">
                        <IconLock width="12" height="12" />
                        {t("admin.passcodeShort")}
                      </span>
                    ) : null}
                    <span className="muted small-note">
                      {item.archived
                        ? t("admin.stateReadonly")
                        : item.upload_open
                          ? t("admin.uploadOpen")
                          : t("admin.uploadClosed")}
                    </span>
                    <button
                      type="button"
                      className={`sw ${item.upload_open ? "on" : ""}`}
                      disabled={busy || Boolean(item.archived)}
                      aria-label={
                        item.upload_open
                          ? t("admin.toggleCloseAria", { name: item.name })
                          : t("admin.toggleOpenAria", { name: item.name })
                      }
                      aria-pressed={Boolean(item.upload_open)}
                      onClick={() => onToggleUpload(item)}
                    >
                      <span className="visually-hidden">
                        {item.upload_open ? t("admin.closeUpload") : t("admin.openUpload")}
                      </span>
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="empty-gallery">
            <div className="empty-icon">
              <IconUpload width="30" height="30" />
            </div>
            <h3>{t("admin.noEventsTitle")}</h3>
            <p>{t("admin.noEventsBody")}</p>
          </div>
        )}
      </section>
    </>
  );
}

function AdminUploadCard({
  upload,
  busy,
  archived,
  onDelete,
  onRestore,
  onRetry,
  onToggleFeature,
  onResetLikes,
}) {
  const { locale, t } = useI18n();
  const isVideo = upload.kind === "video";
  const actionsDisabled = busy || archived;
  const canFeature =
    upload.status === "active" && upload.task_state === "done";
  const thumbUrl = hostThumbUrl(upload);
  const originalUrl = upload.original_url || null;
  const previewUrl = mediaFor(upload, "preview");
  const isDeleted = upload.status === "deleted";
  const isFailed =
    upload.status === "publish_failed" || upload.task_state === "failed";
  const isProcessing =
    !isDeleted &&
    !isFailed &&
    ["queued", "processing"].includes(upload.task_state);
  const failureLabel = failureCodeLabel(upload.failure_code, t);

  return (
    <article
      className={`mitem admin-mitem ${isDeleted ? "is-deleted" : ""} ${
        isFailed ? "is-failed" : ""
      }`}
      title={`${upload.original_filename || ""} · ${upload.uploader_label}`}
    >
      <div className="mitem-thumb">
        {thumbUrl && !isDeleted ? (
          <img src={thumbUrl} alt="" loading="lazy" />
        ) : (
          <span className="thumb-placeholder">
            {isVideo ? <IconVideo width="24" height="24" /> : <IconImage width="24" height="24" />}
          </span>
        )}
      </div>

      {isDeleted ? (
        <div className="mitem-overlay deleted">
          <span className="pill muted">{t("admin.removed")}</span>
          <button
            type="button"
            className="overlay-btn main"
            onClick={() => onRestore(upload)}
            disabled={actionsDisabled}
          >
            {busy ? t("admin.restoring") : t("admin.restoreToWall")}
          </button>
        </div>
      ) : isFailed ? (
        <div className="mitem-overlay failed">
          <strong>{failureLabel}</strong>
          <div className="mitem-overlay-actions">
            <button
              type="button"
              className="overlay-btn"
              onClick={() => onRetry(upload)}
              disabled={actionsDisabled}
            >
              {busy ? t("admin.busy") : t("common.retry")}
            </button>
            {originalUrl ? (
              <a className="overlay-btn" href={originalUrl} download>
                {t("common.downloadOriginal")}
              </a>
            ) : null}
          </div>
        </div>
      ) : isProcessing ? (
        <div className="mitem-overlay processing">
          <span className="pill warm">
            <span className="mini-spinner" aria-hidden="true" />
            {upload.task_state === "queued" ? t("admin.waitingProcess") : t("upload.processingLabel")}
          </span>
        </div>
      ) : (
        <>
          {canFeature ? (
            <button
              type="button"
              className={`mitem-quick star ${upload.featured ? "on" : ""}`}
              onClick={() => onToggleFeature(upload)}
              disabled={actionsDisabled}
              aria-label={upload.featured ? t("admin.unfeature") : t("admin.feature")}
              aria-pressed={Boolean(upload.featured)}
              title={upload.featured ? t("admin.unfeature") : t("admin.feature")}
            >
              <IconStar
                width="13"
                height="13"
                fill={upload.featured ? "currentColor" : "none"}
              />
              <span className="visually-hidden">
                {upload.featured ? t("admin.unfeature") : t("admin.feature")}
              </span>
            </button>
          ) : null}
          {isVideo && previewUrl ? (
            <a
              className="mitem-quick preview"
              href={previewUrl}
              target="_blank"
              rel="noreferrer"
              aria-label={t("common.preview")}
              title={t("common.preview")}
            >
              <IconPlay width="12" height="12" />
              <span className="visually-hidden">{t("common.preview")}</span>
            </a>
          ) : null}
          {originalUrl ? (
            <a
              className="mitem-quick download"
              href={originalUrl}
              download
              aria-label={t("common.downloadOriginal")}
              title={t("common.downloadOriginal")}
            >
              <IconDownload width="13" height="13" />
              <span className="visually-hidden">{t("common.downloadOriginal")}</span>
            </a>
          ) : null}
        </>
      )}

      {!isDeleted ? (
        <button
          type="button"
          className="del mitem-delete"
          onClick={() => onDelete(upload)}
          disabled={actionsDisabled}
          aria-label={t("admin.deleteUploadAria", { name: upload.uploader_label })}
          title={t("common.delete")}
        >
          <IconTrash width="15" height="15" />
          <span className="visually-hidden">{t("common.delete")}</span>
        </button>
      ) : null}

      <div className="mb">
        <span className="mb-user">{upload.uploader_label}</span>
        <span className="mb-time">{formatShortTime(upload.created_at, true, locale)}</span>
        {onResetLikes && !isDeleted && Number(upload.like_count || 0) > 0 ? (
          <button
            type="button"
            className="mini-link reset-likes"
            onClick={() => onResetLikes(upload)}
            disabled={actionsDisabled}
            title={t("admin.resetLikes")}
            aria-label={`${t("admin.resetLikes")} · ${upload.uploader_label}`}
          >
            <IconHeart filled width="12" height="12" />
            {upload.like_count || 0} · {t("admin.resetLikes")}
          </button>
        ) : null}
      </div>
    </article>
  );
}

function AdminMessagesPanel({ eventId, onChanged }) {
  const { locale, t } = useI18n();
  const showToast = useToast();
  const [statusFilter, setStatusFilter] = useState("all");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyIds, setBusyIds] = useState(() => new Set());
  const loadRef = useRef(null);
  const busyRef = useRef(new Set());
  busyRef.current = busyIds;

  const handleError = useCallback(
    (err) => {
      if (err && err.status === 401) {
        showToast(t("errors.unauthorized"));
        window.dispatchEvent(new CustomEvent("afterglow-unauthorized"));
      } else {
        showToast(errorMessage(t, err));
      }
    },
    [showToast, t]
  );

  const loadMessages = useCallback(
    async ({ silent = false } = {}) => {
      if (!silent) setLoading(true);
      try {
        const data = await adminListMessages(eventId, {
          status: statusFilter,
        });
        setMessages(data);
        setError("");
      } catch (err) {
        if (err && err.status === 401) {
          handleError(err);
          return;
        }
        if (!silent) setError(errorMessage(t, err));
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [eventId, statusFilter, handleError, t]
  );
  loadRef.current = loadMessages;

  useEffect(() => {
    setMessages([]);
    loadMessages();
  }, [loadMessages]);

  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      if (busyRef.current.size > 0) return;
      loadRef.current?.({ silent: true });
    }, 3000);
    return () => clearInterval(timer);
  }, []);

  const setBusy = (id, value) => {
    setBusyIds((previous) => {
      const next = new Set(previous);
      if (value) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const handleDelete = async (message) => {
    setBusy(message.id, true);
    try {
      await adminDeleteMessage(eventId, message.id);
      await loadMessages({ silent: true });
      onChanged?.();
      showToast(t("admin.messageDeleted"), {
        label: t("admin.undo"),
        onClick: async () => {
          try {
            await adminRestoreMessage(eventId, message.id);
            await loadMessages({ silent: true });
            onChanged?.();
            showToast(t("admin.messageRestored"));
          } catch (err) {
            handleError(err);
          }
        },
      });
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(message.id, false);
    }
  };

  const handleRestore = async (message) => {
    setBusy(message.id, true);
    try {
      await adminRestoreMessage(eventId, message.id);
      await loadMessages({ silent: true });
      onChanged?.();
      showToast(t("admin.messageRestored"));
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(message.id, false);
    }
  };

  return (
    <section className="panel wide messages-panel">
      <div className="panel-title-row">
        <div>
          <h2>{t("admin.messagesTitle")}</h2>
          <p className="pd">{t("admin.messagesLead")}</p>
        </div>
        <div className="filter-row message-status-filter">
          {[
            ["all", t("admin.statusAll")],
            ["active", t("admin.statusActive")],
            ["deleted", t("admin.statusDeleted")],
          ].map(([value, label]) => (
            <button
              type="button"
              key={value}
              className={`chip ${statusFilter === value ? "on" : ""}`}
              onClick={() => setStatusFilter(value)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {loading && !messages.length ? (
        <div className="gallery-loading">
          <div className="spinner" aria-hidden="true" />
          <p>{t("admin.loadingMessages")}</p>
        </div>
      ) : error && !messages.length ? (
        <div className="state-box">
          <p>{error}</p>
          <button
            type="button"
            className="btn btn-main btn-small"
            onClick={() => loadMessages()}
          >
            <IconRetry width="15" height="15" />
            {t("common.reload")}
          </button>
        </div>
      ) : messages.length ? (
        <div className="admin-message-list">
          {messages.map((message) => {
            const author = message.author_label || "guest";
            const busy = busyIds.has(message.id);
            const deleted = message.status === "deleted";
            return (
              <article
                key={message.id}
                className={`admin-message-row ${deleted ? "is-deleted" : ""}`}
              >
                <div className="admin-message-main">
                  <div className="admin-message-head">
                    <span
                      className="ava"
                      style={{ background: avatarColor(author) }}
                    >
                      {initials(author)}
                    </span>
                    <b>{author}</b>
                    <span className={`pill ${deleted ? "muted" : "ok"}`}>
                      {deleted ? t("admin.statusDeleted") : t("admin.onWall")}
                    </span>
                    <span className="muted small-note">
                      {formatDateTime(message.created_at, locale)}
                    </span>
                  </div>
                  <p className="admin-message-body">{message.body}</p>
                </div>
                <div className="admin-message-actions">
                  {deleted ? (
                    <button
                      type="button"
                      className="btn btn-main btn-small"
                      onClick={() => handleRestore(message)}
                      disabled={busy}
                    >
                      <IconMessage width="14" height="14" />
                      {busy ? t("admin.restoring") : t("admin.restoreMessage")}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-danger btn-small"
                      onClick={() => handleDelete(message)}
                      disabled={busy}
                    >
                      <IconTrash width="14" height="14" />
                      {t("common.delete")}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      ) : (
        <div className="empty-gallery compact">
          <div className="empty-icon">
            <IconMessage width="28" height="28" />
          </div>
          <h3>{t("admin.noMessagesTitle")}</h3>
          <p>{t("admin.noMessagesBody")}</p>
        </div>
      )}
    </section>
  );
}

function EventDetailView({
  eventId,
  detail,
  detailLoading,
  detailError,
  uploads,
  uploadsLoading,
  uploadsError,
  onReload,
  onDetailUpdate,
  onReplaceUpload,
  onRefreshDetail,
  health,
  storage,
  storageLoading,
  storageError,
  onRefreshStorage,
}) {
  const { locale, t } = useI18n();
  const { navigate } = useRouter();
  const showToast = useToast();
  const [toggling, setToggling] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [busyIds, setBusyIds] = useState(() => new Set());
  const busyRef = useRef(new Set());
  busyRef.current = busyIds;
  const pollingRef = useRef(false);

  useEffect(() => {
    applyTheme(detail?.theme || "afterglow");
  }, [detail?.theme]);

  const authOrToast = useCallback(
    (err) => {
      if (err && err.status === 401) {
        showToast(t("errors.unauthorized"));
        window.dispatchEvent(new CustomEvent("afterglow-unauthorized"));
      } else {
        showToast(errorMessage(t, err));
      }
    },
    [showToast, t]
  );

  // Silent poll so processing uploads flip to published without manual refresh.
  useEffect(() => {
    if (!detail) return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      if (pollingRef.current || busyRef.current.size > 0 || toggling) return;
      pollingRef.current = true;
      Promise.resolve(onRefreshDetail())
        .catch(() => {})
        .finally(() => {
          pollingRef.current = false;
        });
    }, 3000);
    return () => clearInterval(timer);
  }, [detail, onRefreshDetail, toggling]);

  const handleCopy = async (text, message) => {
    try {
      await copyText(text);
      showToast(message);
    } catch {
      showToast(t("admin.copyFailed"));
    }
  };

  const handleArchive = async (archived) => {
    if (!detail || archiving) return;
    setArchiving(true);
    try {
      const updated = archived
        ? await adminArchiveEvent(eventId)
        : await adminUnarchiveEvent(eventId);
      onDetailUpdate(updated);
      onRefreshDetail();
      showToast(
        archived
          ? t("admin.archiveDone")
          : t("admin.unarchiveDone")
      );
    } catch (err) {
      authOrToast(err);
    } finally {
      setArchiving(false);
    }
  };

  const handleFeature = async (upload) => {
    if (!detail) return;
    setBusy(upload.id, true);
    try {
      const updated = upload.featured
        ? await adminUnfeatureUpload(eventId, upload.id)
        : await adminFeatureUpload(eventId, upload.id);
      onReplaceUpload(updated);
      onRefreshDetail();
      showToast(updated.featured ? t("admin.featuredDone") : t("admin.unfeaturedDone"));
    } catch (err) {
      authOrToast(err);
    } finally {
      setBusy(upload.id, false);
    }
  };

  const handlePatchSettings = async (patch) => {
    if (!detail || settingsBusy) return;
    setSettingsBusy(true);
    try {
      const updated = await adminPatchEvent(eventId, patch);
      onDetailUpdate(updated);
      onRefreshDetail();
      showToast(t("admin.settingsUpdated"));
    } catch (err) {
      authOrToast(err);
    } finally {
      setSettingsBusy(false);
    }
  };

  const handleResetLikes = async (upload) => {
    setBusy(upload.id, true);
    try {
      const result = await adminResetUploadLikes(eventId, upload.id);
      onReplaceUpload({ ...upload, like_count: Number(result.like_count || 0) });
      showToast(t("admin.likesReset"));
    } catch (err) {
      authOrToast(err);
    } finally {
      setBusy(upload.id, false);
    }
  };

  const handleToggle = async () => {
    if (!detail || toggling || detail.archived) return;
    setToggling(true);
    try {
      const result = await adminToggleUpload(eventId);
      onDetailUpdate({ ...detail, upload_open: Boolean(result.upload_open) });
      showToast(
        result.upload_open
          ? t("admin.uploadsOpened")
          : t("admin.uploadsClosed")
      );
    } catch (err) {
      authOrToast(err);
    } finally {
      setToggling(false);
    }
  };

  const setBusy = (id, value) => {
    setBusyIds((previous) => {
      const next = new Set(previous);
      if (value) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const handleDelete = async (upload) => {
    setBusy(upload.id, true);
    try {
      const updated = await adminDeleteUpload(eventId, upload.id);
      onReplaceUpload(updated);
      onRefreshDetail();
      const kindLabel =
        upload.kind === "video"
          ? t("upload.kindVideo")
          : t("admin.uploadKindPhoto");
      showToast(t("admin.deletedUpload", { name: upload.uploader_label, kind: kindLabel }), {
        label: t("admin.undo"),
        onClick: async () => {
          try {
            const restored = await adminRestoreUpload(eventId, upload.id);
            onReplaceUpload(restored);
            onRefreshDetail();
            showToast(t("admin.restoredWall"));
          } catch (err) {
            authOrToast(err);
          }
        },
      });
    } catch (err) {
      authOrToast(err);
    } finally {
      setBusy(upload.id, false);
    }
  };

  const handleRestore = async (upload) => {
    setBusy(upload.id, true);
    try {
      const restored = await adminRestoreUpload(eventId, upload.id);
      onReplaceUpload(restored);
      onRefreshDetail();
      showToast(t("admin.restoredWall"));
    } catch (err) {
      authOrToast(err);
    } finally {
      setBusy(upload.id, false);
    }
  };

  const handleRetry = async (upload) => {
    setBusy(upload.id, true);
    try {
      const retried = await adminRetryUpload(eventId, upload.id);
      onReplaceUpload(retried);
      onRefreshDetail();
      showToast(t("admin.retried"));
    } catch (err) {
      authOrToast(err);
    } finally {
      setBusy(upload.id, false);
    }
  };

  if (detailLoading && !detail) {
    return (
      <div className="gallery-loading">
        <div className="spinner" aria-hidden="true" />
        <p>{t("admin.loadingDetail")}</p>
      </div>
    );
  }

  if (detailError && !detail) {
    return (
      <div className="state-box">
        <p>{detailError}</p>
        <div className="state-box-actions">
          <button type="button" className="btn btn-main btn-small" onClick={onReload}>
            <IconRetry width="15" height="15" />
            {t("common.retry")}
          </button>
          <Link to="/admin" className="btn btn-ghost btn-small">
            {t("admin.backToList")}
          </Link>
        </div>
      </div>
    );
  }

  if (!detail) return null;

  const guestUrls = detail.guest_urls || {};
  const share = guestShareInfo(eventId, guestUrls);
  const shareLabel = t(share.labelKey);
  const photoCount = Number(
    detail.photo_count ?? uploads.filter((item) => item.status === "active" && item.kind !== "video").length
  );
  const videoCount = Number(detail.video_count ?? 0);
  const uploadCount = Number(detail.upload_count ?? 0);
  const failedCount = Number(
    detail.failed_count ?? uploads.filter((item) => item.status === "publish_failed").length
  );
  const uploaderCount = Number(
    detail.uploader_count ??
      new Set(
        uploads
          .filter((item) => item.status === "active")
          .map((item) => item.uploader_label || "guest")
      ).size
  );
  const storageBytes = Number(detail.storage_bytes ?? 0);
  const messageCount = Number(detail.message_count ?? 0);
  const pendingCount = uploads.filter((item) =>
    ["queued", "processing"].includes(item.task_state)
  ).length;

  return (
    <>
      <div className="detail-head">
        <div className="detail-title">
          <button type="button" className="back-link" onClick={() => navigate("/admin")}>
            {t("admin.backToListShort")}
          </button>
          <div className="detail-title-row">
            <h1>{detail.name}</h1>
            {detail.archived ? (
              <span className="pill warm detail-archived-badge">
                <IconArchive width="12" height="12" />
                {t("admin.archived")}
              </span>
            ) : null}
            <span className={`pill ${detail.upload_open ? "ok" : "muted"}`}>
              {detail.upload_open ? t("admin.detailOpen") : t("admin.detailClosed")}
            </span>
            {detail.requires_passcode ? (
              <span className="pill warm">
                <IconLock width="12" height="12" /> {t("guest.passcodeProtected")}
              </span>
            ) : null}
          </div>
          <p className="lead">
            {detail.archived
              ? t("admin.detailArchivedLead")
              : detail.upload_open
                ? t("admin.detailOpenLead")
                : t("admin.detailClosedLead")}
          </p>
        </div>
        <div className="detail-actions">
          <a
            className="btn btn-ghost btn-small"
            href={`/e/${encodeURIComponent(eventId)}`}
            target="_blank"
            rel="noreferrer"
          >
            {t("admin.openGuest")}
          </a>
          <a
            className="btn btn-ghost btn-small"
            href={`/e/${encodeURIComponent(eventId)}/screen`}
            target="_blank"
            rel="noreferrer"
          >
            <IconScreen width="15" height="15" />
            {t("admin.openScreen")}
          </a>
          <a
            className="btn btn-ghost btn-small"
            href={adminExportZipUrl(eventId)}
            download
          >
            <IconDownload width="15" height="15" />
            {t("admin.exportZip")}
          </a>
          <button type="button" className="btn btn-ghost btn-small" onClick={onReload}>
            <IconRefresh width="15" height="15" />
            {t("admin.refresh")}
          </button>
        </div>
      </div>

      <HealthBanner health={health} />
      {detail.archived ? (
        <div className="archived-banner" role="status">
          <strong>{t("admin.archivedBannerTitle")}</strong>
          <span>{t("admin.archivedBannerBody")}</span>
        </div>
      ) : null}

      <div className="host-grid">
        <section className="panel qr-panel">
          <h2>{t("admin.qrTitle")}</h2>
          <p className="pd">{t("admin.qrLead")}</p>
          <div className="qrduo single">
            <div className="qrbox">
              <QrCode value={share.value} size={300} label={t("admin.qrLabel", { label: shareLabel })} />
              <b>{shareLabel}</b>
              <span>{share.value}</span>
              <button
                type="button"
                className="mini-link copy-link"
                onClick={() => handleCopy(share.value, t("admin.linkCopied"))}
              >
                <IconCopy width="13" height="13" />
                {t("common.copyLink")}
              </button>
            </div>
          </div>
        </section>

        <section className="panel settings-panel">
          <h2>{t("admin.settingsTitle")}</h2>
          <p className="pd">{t("admin.settingsLead")}</p>
          <div className="switch-row">
            <div className="st">
              <b>{t("admin.uploadSwitchTitle")}</b>
              <span>
                {detail.archived
                  ? t("admin.switchArchived")
                  : detail.upload_open
                    ? t("admin.switchOpen")
                    : t("admin.switchClosed")}
              </span>
            </div>
            <button
              type="button"
              className={`sw ${detail.upload_open ? "on" : ""}`}
              onClick={handleToggle}
              disabled={toggling || detail.archived}
              aria-label={detail.upload_open ? t("admin.closeUpload") : t("admin.openUpload")}
              aria-pressed={Boolean(detail.upload_open)}
            >
              <span className="visually-hidden">
                {detail.upload_open ? t("admin.closeUpload") : t("admin.openUpload")}
              </span>
            </button>
          </div>
          <div className="switch-row">
            <div className="st">
              <b>{t("admin.archiveSwitchTitle")}</b>
              <span>
                {detail.archived ? t("admin.archiveOn") : t("admin.archiveOff")}
              </span>
            </div>
            <button
              type="button"
              className={`sw archive-switch ${detail.archived ? "on" : ""}`}
              onClick={() => handleArchive(!detail.archived)}
              disabled={archiving}
              aria-label={detail.archived ? t("admin.unarchive") : t("admin.archive")}
              aria-pressed={Boolean(detail.archived)}
            >
              <span className="visually-hidden">
                {detail.archived ? t("admin.unarchive") : t("admin.archive")}
              </span>
            </button>
          </div>
          <div className="settings-form-group">
            <h3 className="form-group-title">{t("admin.groupTheme")}</h3>
            <p className="pd small-note settings-group-lead">{t("admin.themeMusicLead")}</p>
            <ThemePicker
              value={detail.theme || "afterglow"}
              onChange={(nextTheme) => handlePatchSettings({ theme: nextTheme })}
              disabled={settingsBusy}
            />
            <ThemeMusicControl theme={detail.theme || "afterglow"} />
          </div>
          <div className="settings-form-group">
            <h3 className="form-group-title">{t("admin.groupPrivacy")}</h3>
            <div className="toggle-list">
              <div className="toggle-row">
                <div className="ti">
                  <div className="tt">{t("admin.stripLabel")}</div>
                  <div className="td">
                    {detail.strip_metadata ? t("admin.strippingOn") : t("admin.strippingOff")}
                    {t("admin.strippingImmutableSuffix")}
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={Boolean(detail.strip_metadata)}
                  aria-label={t("admin.stripLabel")}
                  className={`sw ${detail.strip_metadata ? "on" : ""}`}
                  disabled
                >
                  <span className="visually-hidden">{t("admin.stripLabel")}</span>
                </button>
              </div>
              <div className="toggle-row">
                <div className="ti">
                  <div className="tt">{t("admin.bgmLabel")}</div>
                  <div className="td">{t("admin.bgmHint")}</div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={detail.bgm_enabled !== false}
                  aria-label={t("admin.bgmLabel")}
                  className={`sw ${detail.bgm_enabled !== false ? "on" : ""}`}
                  onClick={() =>
                    handlePatchSettings({ bgm_enabled: detail.bgm_enabled === false })
                  }
                  disabled={settingsBusy}
                >
                  <span className="visually-hidden">{t("admin.bgmLabel")}</span>
                </button>
              </div>
            </div>
          </div>
          <div className="settings-links">
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => handleCopy(share.value, t("admin.linkCopied"))}
            >
              <IconCopy width="14" height="14" />
              {t("admin.copyEventLink")}
            </button>
          </div>
          <p className="pd small-note">
            {t("admin.eventId")}<code>{detail.id}</code>
          </p>
        </section>

        <section className="panel wide uploads-panel">
          <div className="panel-title-row">
            <div>
              <h2>{t("admin.managePhotosTitle")}</h2>
              <p className="pd">
                {t("admin.managePhotosLead")}
                {t("admin.publishedSummary", { count: uploadCount })}
                {videoCount ? t("admin.withVideos", { count: videoCount }) : ""}
                {t("admin.statementEnd")}
              </p>
            </div>
            <div className="panel-title-meta">
              {pendingCount > 0 ? (
                <span className="processing-pill">
                  <span className="mini-spinner" aria-hidden="true" />
                  {t("admin.processingCount", { count: pendingCount })}
                </span>
              ) : null}
              <span className="muted">{t("admin.recordCount", { count: uploads.length })}</span>
            </div>
          </div>

          {failedCount > 0 ? (
            <div className="failed-banner" role="alert">
              <strong>{t("admin.failedBannerTitle", { count: failedCount })}</strong>
              <span>{t("admin.failedBannerBody")}</span>
            </div>
          ) : null}

          <div className="statrow six-stats">
            <div className="stat">
              <b>{uploaderCount}</b>
              <span>{t("admin.statUploaders")}</span>
            </div>
            <div className="stat">
              <b>{photoCount}</b>
              <span>{t("admin.statPhotos")}</span>
            </div>
            <div className="stat">
              <b>{videoCount}</b>
              <span>{t("admin.statVideos")}</span>
            </div>
            <div className={`stat ${failedCount > 0 ? "stat-fail" : ""}`}>
              <b>{failedCount}</b>
              <span>{t("admin.statFailed")}</span>
            </div>
            <div className="stat">
              <b>{formatBytes(storageBytes)}</b>
              <span>{t("admin.statStorage")}</span>
            </div>
            <div className="stat">
              <b>{messageCount}</b>
              <span>{t("admin.statMessages")}</span>
            </div>
          </div>

          {uploadsLoading && !uploads.length ? (
            <div className="gallery-loading">
              <div className="spinner" aria-hidden="true" />
              <p>{t("admin.loadingUploads")}</p>
            </div>
          ) : uploadsError && !uploads.length ? (
            <div className="state-box">
              <p>{uploadsError}</p>
              <button type="button" className="btn btn-main btn-small" onClick={onReload}>
                <IconRetry width="15" height="15" />
                {t("common.reload")}
              </button>
            </div>
          ) : uploads.length ? (
            <div className="mgrid admin-mgrid">
              {uploads.map((upload) => (
                <AdminUploadCard
                  key={upload.id}
                  upload={upload}
                  busy={busyIds.has(upload.id)}
                  archived={Boolean(detail.archived)}
                  onDelete={handleDelete}
                  onRestore={handleRestore}
                  onRetry={handleRetry}
                  onToggleFeature={handleFeature}
                  onResetLikes={handleResetLikes}
                />
              ))}
            </div>
          ) : (
            <div className="empty-gallery compact">
              <div className="empty-icon">
                <IconImage width="28" height="28" />
              </div>
              <h3>{t("admin.noUploadsTitle")}</h3>
              <p>{t("admin.noUploadsBody")}</p>
            </div>
          )}
        </section>

        <AdminMessagesPanel eventId={eventId} onChanged={onRefreshDetail} />

        <StoragePanel
          storage={storage}
          loading={storageLoading}
          error={storageError}
          onRefresh={onRefreshStorage}
        />
      </div>
    </>
  );
}

export default function AdminPage({ eventId = null }) {
  const { t } = useI18n();
  const showToast = useToast();
  const { navigate } = useRouter();
  const [auth, setAuth] = useState("loading");
  const [authError, setAuthError] = useState("");
  const [loginPending, setLoginPending] = useState(false);
  const [loginError, setLoginError] = useState("");

  const [events, setEvents] = useState([]);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [eventsError, setEventsError] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [eventBusyIds, setEventBusyIds] = useState(() => new Set());

  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [uploads, setUploads] = useState([]);
  const [uploadsLoading, setUploadsLoading] = useState(false);
  const [uploadsError, setUploadsError] = useState("");
  const [health, setHealth] = useState(null);
  const [storage, setStorage] = useState(null);
  const [storageLoading, setStorageLoading] = useState(false);
  const [storageError, setStorageError] = useState("");
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    function onUnauthorized() {
      setAuth("login");
      setLoginError(t("errors.unauthorized"));
    }
    window.addEventListener("afterglow-unauthorized", onUnauthorized);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("afterglow-unauthorized", onUnauthorized);
    };
  }, [t]);

  const loadEvents = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setEventsLoading(true);
    try {
      const data = await adminListEvents();
      if (!mountedRef.current) return;
      setEvents(data.events || []);
      setEventsError("");
      if (!silent) setAuth("ready");
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "admin_unconfigured") {
        setAuth("unconfigured");
      } else if (err && (err.status === 401 || err.code === "unauthorized")) {
        setAuth("login");
      } else if (!silent) {
        setEventsError(errorMessage(t, err));
      }
    } finally {
      if (mountedRef.current && !silent) setEventsLoading(false);
    }
  }, [t]);

  useEffect(() => {
    let active = true;
    async function init() {
      setAuth("loading");
      setAuthError("");
      try {
        const data = await adminListEvents();
        if (!active) return;
        setEvents(data.events || []);
        setAuth("ready");
      } catch (err) {
        if (!active) return;
        if (err && err.code === "admin_unconfigured") setAuth("unconfigured");
        else if (err && (err.status === 401 || err.code === "unauthorized")) {
          setAuth("login");
          setLoginError("");
        } else {
          setAuth("error");
          setAuthError(errorMessage(t, err));
        }
      }
    }
    init();
    return () => {
      active = false;
    };
  }, [t]);

  useEffect(() => {
    if (auth !== "ready") return;
    let cancelled = false;
    healthz()
      .then((data) => {
        if (!cancelled) setHealth(data);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [auth]);

  const loadStorage = useCallback(async () => {
    setStorageLoading(true);
    setStorageError("");
    try {
      const data = await adminGetStorage();
      if (!mountedRef.current) return;
      setStorage(data);
    } catch (err) {
      if (!mountedRef.current) return;
      setStorageError(errorMessage(t, err));
    } finally {
      if (mountedRef.current) setStorageLoading(false);
    }
  }, [t]);

  useEffect(() => {
    if (auth === "ready") loadStorage();
  }, [auth, loadStorage]);

  useEffect(() => {
    if (!eventId) applyTheme("afterglow");
  }, [eventId]);

  const loadDetail = useCallback(
    async ({ silent = false } = {}) => {
      if (!eventId) return;
      if (!silent) {
        setDetailLoading(true);
        setUploadsLoading(true);
        setDetailError("");
        setUploadsError("");
      }
      try {
        const [eventData, uploadData] = await Promise.all([
          adminGetEvent(eventId),
          adminListUploads(eventId),
        ]);
        if (!mountedRef.current) return;
        setDetail(eventData);
        setUploads(uploadData);
        setDetailError("");
        setUploadsError("");
      } catch (err) {
        if (!mountedRef.current) return;
        if (err && err.status === 401) {
          setAuth("login");
          setLoginError(t("errors.unauthorized"));
          return;
        }
        if (err && err.code === "not_found") {
          if (!silent) {
            setDetail(null);
            setUploads([]);
            setDetailError(t("guest.eventNotFound"));
          }
        } else if (!silent) {
          setDetailError(errorMessage(t, err));
        }
      } finally {
        if (mountedRef.current && !silent) {
          setDetailLoading(false);
          setUploadsLoading(false);
        }
      }
    },
    [eventId, t]
  );

  useEffect(() => {
    if (auth !== "ready" || !eventId) {
      if (!eventId) {
        setDetail(null);
        setUploads([]);
        setDetailError("");
        setUploadsError("");
      }
      return;
    }
    setDetail(null);
    setUploads([]);
    loadDetail();
  }, [auth, eventId, loadDetail]);

  const refreshDetail = useCallback(() => {
    return loadDetail({ silent: true });
  }, [loadDetail]);

  const handleLogin = async (password) => {
    if (!password) {
      setLoginError(t("admin.loginRequired"));
      return;
    }
    setLoginPending(true);
    setLoginError("");
    try {
      await adminLogin(password);
      if (!mountedRef.current) return;
      setAuth("ready");
      await loadEvents({ silent: true });
      showToast(t("admin.loginSuccess"));
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "invalid_password") {
        setLoginError(t("errors.invalid_password"));
      } else {
        setLoginError(errorMessage(t, err));
      }
    } finally {
      if (mountedRef.current) setLoginPending(false);
    }
  };

  const handleLogout = async () => {
    try {
      await adminLogout();
    } catch {
      // Clearing the local view is still the right UX even if offline.
    }
    setEvents([]);
    setDetail(null);
    setUploads([]);
    setAuth("login");
    setLoginError("");
    navigate("/admin");
    showToast(t("admin.loggedOut"));
  };

  const handleRefreshEvents = async () => {
    await loadEvents();
  };

  const handleCreate = async (
    name,
    passcode,
    stripMetadata = true,
    theme = "afterglow",
    bgmEnabled = true
  ) => {
    setCreating(true);
    setCreateError("");
    try {
      const created = await adminCreateEvent(
        name,
        passcode,
        stripMetadata,
        theme,
        bgmEnabled
      );
      if (!mountedRef.current) return null;
      setEvents((previous) => [created, ...previous]);
      showToast(t("admin.eventCreated"));
      navigate(`/admin/events/${encodeURIComponent(created.id)}`);
      return created;
    } catch (err) {
      if (!mountedRef.current) return null;
      if (err && err.status === 401) {
        setAuth("login");
        setLoginError(t("errors.unauthorized"));
      } else {
        const message = errorMessage(t, err);
        setCreateError(message);
        showToast(message);
      }
      return null;
    } finally {
      if (mountedRef.current) setCreating(false);
    }
  };

  const handleToggleEvent = async (eventItem) => {
    setEventBusyIds((previous) => new Set(previous).add(eventItem.id));
    try {
      const result = await adminToggleUpload(eventItem.id);
      if (!mountedRef.current) return;
      setEvents((previous) =>
        previous.map((item) =>
          item.id === eventItem.id
            ? { ...item, upload_open: Boolean(result.upload_open) }
            : item
        )
      );
      showToast(
        result.upload_open
          ? t("admin.uploadsOpenedFor", { name: eventItem.name })
          : t("admin.uploadsClosedFor", { name: eventItem.name })
      );
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.status === 401) {
        setAuth("login");
        setLoginError(t("errors.unauthorized"));
      } else {
        showToast(errorMessage(t, err));
      }
    } finally {
      if (mountedRef.current) {
        setEventBusyIds((previous) => {
          const next = new Set(previous);
          next.delete(eventItem.id);
          return next;
        });
      }
    }
  };

  if (auth === "loading") {
    return (
      <div className="admin-login-page">
        <div className="admin-login-glow" aria-hidden="true" />
        <div className="admin-login-top">
          <Brand tag={t("app.adminTag")} />
          <LanguageSwitcher />
        </div>
        <div className="admin-login-card center">
          <div className="spinner" aria-hidden="true" />
          <p>{t("admin.loadingAuth")}</p>
        </div>
      </div>
    );
  }

  if (auth === "unconfigured") return <SetupRequired />;

  if (auth === "login") {
    return (
      <LoginView
        onLogin={handleLogin}
        error={loginError}
        pending={loginPending}
      />
    );
  }

  if (auth === "error") {
    return (
      <div className="admin-login-page">
        <div className="admin-login-glow" aria-hidden="true" />
        <div className="admin-login-top">
          <Brand tag={t("app.adminTag")} />
          <LanguageSwitcher />
        </div>
        <div className="admin-login-card center">
          <h1>{t("admin.connectErrorTitle")}</h1>
          <p className="pd">{authError}</p>
          <button
            type="button"
            className="btn btn-main"
            onClick={() => {
              setAuth("loading");
              window.location.reload();
            }}
          >
            {t("common.retry")}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="admin-page">
      <header className="admin-top">
        <div className="admin-top-in">
          <Link to="/admin" className="brand-link" aria-label={t("admin.backListAria")}>
            <Brand tag={t("app.adminTag")} />
          </Link>
          <nav className="admin-nav" aria-label={t("admin.navAria")}>
            <Link
              to="/admin"
              className={`nav-item ${eventId ? "" : "active"}`}
            >
              {t("admin.navEvents")}
            </Link>
            <span
              className="nav-item disabled"
              title={t("admin.navMessagesDisabled")}
            >
              {t("admin.navMessages")}
              <em>T4</em>
            </span>
          </nav>
          <div className="admin-top-actions">
            <LanguageSwitcher />
            {eventId ? (
              <Link to="/admin" className="btn btn-ghost btn-small">
                {t("admin.backToListShort")}
              </Link>
            ) : null}
            <button type="button" className="btn btn-ghost btn-small" onClick={handleLogout}>
              {t("admin.logout")}
            </button>
          </div>
        </div>
      </header>

      <main className="wrap admin-main">
        {Number(storage?.filesystem?.used_percent || 0) > 85 ? (
          <div className="storage-warning-banner" role="alert">
            {t("admin.storageWarning")}
          </div>
        ) : null}
        {!eventId ? <HealthBanner health={health} /> : null}
        {eventId ? (
          <EventDetailView
            eventId={eventId}
            detail={detail}
            detailLoading={detailLoading}
            detailError={detailError}
            uploads={uploads}
            uploadsLoading={uploadsLoading}
            uploadsError={uploadsError}
            onReload={() => loadDetail()}
            onDetailUpdate={setDetail}
            onReplaceUpload={(updated) =>
              setUploads((previous) =>
                previous.map((item) => (item.id === updated.id ? updated : item))
              )
            }
            onRefreshDetail={refreshDetail}
            health={health}
            storage={storage}
            storageLoading={storageLoading}
            storageError={storageError}
            onRefreshStorage={loadStorage}
          />
        ) : (
          <EventListView
            events={events}
            loading={eventsLoading}
            error={eventsError}
            onRefresh={handleRefreshEvents}
            onCreate={handleCreate}
            creating={creating}
            createError={createError}
            onToggleUpload={handleToggleEvent}
            busyIds={eventBusyIds}
            storage={storage}
            storageLoading={storageLoading}
            storageError={storageError}
            onRefreshStorage={loadStorage}
          />
        )}
      </main>

      <footer className="guest-foot">
        <div className="fzh">{t("app.guestFooterBrand")}</div>
        <p>{t("app.adminFooter")}</p>
      </footer>
    </div>
  );
}
