import { useCallback, useEffect, useRef, useState } from "react";
import {
  adminArchiveEvent,
  adminCreateEvent,
  adminDeleteMessage,
  adminDeleteUpload,
  adminExportZipUrl,
  adminFeatureUpload,
  adminGetEvent,
  adminListEvents,
  adminListMessages,
  adminListUploads,
  adminLogin,
  adminLogout,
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
import { useToast } from "../components/Toast.jsx";
import {
  IconArchive,
  IconCopy,
  IconDownload,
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
import {
  avatarColor,
  copyText,
  errorMessage,
  failureCodeLabel,
  formatBytes,
  formatDateTime,
  formatShortTime,
  hostThumbUrl,
  initials,
  mediaFor,
} from "../utils.js";

function LoginView({ onLogin, error, pending }) {
  const [password, setPassword] = useState("");
  return (
    <div className="admin-login-page">
      <div className="admin-login-glow" aria-hidden="true" />
      <div className="admin-login-top">
        <Brand tag="主持人后台" />
      </div>
      <div className="admin-login-card">
        <span className="eyebrow">HOST CONSOLE</span>
        <h1>主持人登录</h1>
        <p className="pd">
          管理活动、二维码与上传。输入服务端配置的主持人口令进入后台。
        </p>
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
          <label htmlFor="admin-password">主持人密码</label>
          <input
            id="admin-password"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="请输入 ADMIN_PASSWORD"
            autoComplete="current-password"
            autoFocus
            required
          />
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button type="submit" className="btn btn-main" disabled={pending}>
            {pending ? "验证中…" : "进入后台"}
          </button>
        </form>
      </div>
    </div>
  );
}

function SetupRequired() {
  return (
    <div className="admin-login-page">
      <div className="admin-login-glow" aria-hidden="true" />
      <div className="admin-login-top">
        <Brand tag="主持人后台" />
      </div>
      <div className="admin-login-card">
        <span className="eyebrow">SETUP REQUIRED</span>
        <h1>需要配置主持人密码</h1>
        <p className="pd">
          服务端尚未设置 <code>ADMIN_PASSWORD</code> 环境变量。请参照
          <code>.env.example</code> 设置一个足够长的随机口令并重启服务；宾客上传页不受影响。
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
}) {
  const { navigate } = useRouter();
  const [name, setName] = useState("");
  const [passcode, setPasscode] = useState("");

  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim()) return;
    const created = await onCreate(name.trim(), passcode.trim());
    if (created) {
      setName("");
      setPasscode("");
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
          <h1>活动</h1>
          <p className="lead">创建活动、打开二维码，让宾客扫码上传；每场活动独立保存。</p>
        </div>
        <div className="admin-head-actions">
          <button type="button" className="btn btn-main btn-small" onClick={focusCreate}>
            <IconUpload width="15" height="15" />
            新建活动
          </button>
          <button type="button" className="btn btn-ghost btn-small" onClick={onRefresh}>
            <IconRefresh width="15" height="15" />
            刷新
          </button>
        </div>
      </div>

      <div className="panel create-panel" id="create-event">
        <h2>新建活动</h2>
        <p className="pd">创建后会立即进入活动详情页，可展示二维码并开始收集照片。</p>
        <form className="create-form" onSubmit={submit}>
          <div className="field">
            <label htmlFor="event-name">活动名称</label>
            <input
              id="event-name"
              type="text"
              maxLength={120}
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：冬夜小聚"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="event-passcode">宾客口令（可选）</label>
            <input
              id="event-passcode"
              type="text"
              maxLength={64}
              value={passcode}
              onChange={(event) => setPasscode(event.target.value)}
              placeholder="留空表示扫码直进，无需口令"
              autoComplete="off"
            />
          </div>
          <div className="create-actions">
            <button type="submit" className="btn btn-main" disabled={creating}>
              {creating ? "创建中…" : "创建活动"}
            </button>
            {createError ? <span className="form-error" role="alert">{createError}</span> : null}
          </div>
        </form>
      </div>

      <section className="events-section" aria-busy={loading}>
        <div className="section-title-row">
          <h2>全部活动</h2>
          <span className="muted">{events.length} 场</span>
        </div>
        {loading && !events.length ? (
          <div className="gallery-loading">
            <div className="spinner" aria-hidden="true" />
            <p>正在加载活动…</p>
          </div>
        ) : error && !events.length ? (
          <div className="state-box">
            <p>{error}</p>
            <button type="button" className="btn btn-main btn-small" onClick={onRefresh}>
              <IconRetry width="15" height="15" />
              重试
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
                        <b>{item.photo_count ?? 0}</b> 照片
                      </span>
                      <span>
                        <b>{item.video_count ?? 0}</b> 视频
                      </span>
                      <span>
                        <b>{item.message_count ?? 0}</b> 留言
                      </span>
                      <span className="muted">
                        最近上传：{item.last_upload_at ? formatDateTime(item.last_upload_at) : "—"}
                      </span>
                    </div>
                  </div>
                  {item.archived ? (
                    <span className="pill warm event-archived-badge">
                      <IconArchive width="12" height="12" />
                      已归档
                    </span>
                  ) : null}
                  {failed > 0 ? (
                    <span className="pill bad event-failed-badge">{failed} 失败</span>
                  ) : null}
                  <div className="event-card-controls">
                    {item.requires_passcode ? (
                      <span className="pill warm">
                        <IconLock width="12" height="12" />
                        口令
                      </span>
                    ) : null}
                    <span className="muted small-note">
                      {item.archived ? "只读" : item.upload_open ? "上传开放" : "已关闭"}
                    </span>
                    <button
                      type="button"
                      className={`sw ${item.upload_open ? "on" : ""}`}
                      disabled={busy || Boolean(item.archived)}
                      aria-label={item.upload_open ? `关闭 ${item.name} 的上传` : `开放 ${item.name} 的上传`}
                      aria-pressed={Boolean(item.upload_open)}
                      onClick={() => onToggleUpload(item)}
                    >
                      <span className="visually-hidden">
                        {item.upload_open ? "关闭上传" : "开放上传"}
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
            <h3>还没有活动</h3>
            <p>在上方填写活动名称，创建第一场聚会吧。</p>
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
}) {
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
  const failureLabel = failureCodeLabel(upload.failure_code);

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
          <span className="pill muted">已下架</span>
          <button
            type="button"
            className="overlay-btn main"
            onClick={() => onRestore(upload)}
            disabled={actionsDisabled}
          >
            {busy ? "恢复中…" : "恢复上墙"}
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
              {busy ? "处理中…" : "重试"}
            </button>
            {originalUrl ? (
              <a className="overlay-btn" href={originalUrl} download>
                下载原文件
              </a>
            ) : null}
          </div>
        </div>
      ) : isProcessing ? (
        <div className="mitem-overlay processing">
          <span className="pill warm">
            <span className="mini-spinner" aria-hidden="true" />
            {upload.task_state === "queued" ? "等待处理" : "处理中"}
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
              aria-label={upload.featured ? "取消精选" : "设为精选"}
              aria-pressed={Boolean(upload.featured)}
              title={upload.featured ? "取消精选" : "设为精选"}
            >
              <IconStar
                width="13"
                height="13"
                fill={upload.featured ? "currentColor" : "none"}
              />
              <span className="visually-hidden">
                {upload.featured ? "取消精选" : "设为精选"}
              </span>
            </button>
          ) : null}
          {isVideo && previewUrl ? (
            <a
              className="mitem-quick preview"
              href={previewUrl}
              target="_blank"
              rel="noreferrer"
              aria-label="预览"
              title="预览"
            >
              <IconPlay width="12" height="12" />
              <span className="visually-hidden">预览</span>
            </a>
          ) : null}
          {originalUrl ? (
            <a
              className="mitem-quick download"
              href={originalUrl}
              download
              aria-label="下载原文件"
              title="下载原文件"
            >
              <IconDownload width="13" height="13" />
              <span className="visually-hidden">下载原文件</span>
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
          aria-label={`删除 ${upload.uploader_label} 的上传`}
          title="删除"
        >
          <IconTrash width="15" height="15" />
          <span className="visually-hidden">删除</span>
        </button>
      ) : null}

      <div className="mb">
        <span className="mb-user">{upload.uploader_label}</span>
        <span className="mb-time">{formatShortTime(upload.created_at, true)}</span>
      </div>
    </article>
  );
}

function AdminMessagesPanel({ eventId, onChanged }) {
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
        showToast("登录已失效，请重新登录");
        window.dispatchEvent(new CustomEvent("afterglow-unauthorized"));
      } else {
        showToast(errorMessage(err));
      }
    },
    [showToast]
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
        if (!silent) setError(errorMessage(err));
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [eventId, statusFilter, handleError]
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
      showToast("已删除留言", {
        label: "撤销",
        onClick: async () => {
          try {
            await adminRestoreMessage(eventId, message.id);
            await loadMessages({ silent: true });
            onChanged?.();
            showToast("已恢复留言");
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
      showToast("已恢复留言");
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
          <h2>留言管理</h2>
          <p className="pd">
            留言直接上墙、不事前审核；删除后立即从宾客画廊与大屏隐藏，可随时恢复。
          </p>
        </div>
        <div className="filter-row message-status-filter">
          {[
            ["all", "全部"],
            ["active", "正常"],
            ["deleted", "已删除"],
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
          <p>正在加载留言…</p>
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
            重新加载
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
                      {deleted ? "已删除" : "已上墙"}
                    </span>
                    <span className="muted small-note">
                      {formatDateTime(message.created_at)}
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
                      {busy ? "恢复中…" : "恢复留言"}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-danger btn-small"
                      onClick={() => handleDelete(message)}
                      disabled={busy}
                    >
                      <IconTrash width="14" height="14" />
                      删除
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
          <h3>还没有留言</h3>
          <p>宾客发送的留言会显示在这里。</p>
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
}) {
  const { navigate } = useRouter();
  const showToast = useToast();
  const [toggling, setToggling] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const [busyIds, setBusyIds] = useState(() => new Set());
  const busyRef = useRef(new Set());
  busyRef.current = busyIds;
  const pollingRef = useRef(false);

  const authOrToast = useCallback(
    (err) => {
      if (err && err.status === 401) {
        showToast("登录已失效，请重新登录");
        window.dispatchEvent(new CustomEvent("afterglow-unauthorized"));
      } else {
        showToast(errorMessage(err));
      }
    },
    [showToast]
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
      showToast("复制失败，请手动复制链接");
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
          ? "已归档活动，上传与留言已关闭；已有内容仍可浏览"
          : "已取消归档，活动恢复可写"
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
      showToast(updated.featured ? "已设为精选" : "已取消精选");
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
          ? "已开放上传，宾客可以继续上传"
          : "已关闭上传，进行中的分片会话已中止"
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
      const kindLabel = upload.kind === "video" ? "视频" : "照片";
      showToast(`已下架 ${upload.uploader_label} 的${kindLabel}`, {
        label: "撤销",
        onClick: async () => {
          try {
            const restored = await adminRestoreUpload(eventId, upload.id);
            onReplaceUpload(restored);
            onRefreshDetail();
            showToast("已恢复上墙");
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
      showToast("已恢复上墙");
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
      showToast("已重新加入处理队列");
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
        <p>正在加载活动详情…</p>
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
            重试
          </button>
          <Link to="/admin" className="btn btn-ghost btn-small">
            返回活动列表
          </Link>
        </div>
      </div>
    );
  }

  if (!detail) return null;

  const guestUrls = detail.guest_urls || {};
  const lanUrl = guestUrls.lan || "";
  const publicUrl = guestUrls.public || "";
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
            ← 活动列表
          </button>
          <div className="detail-title-row">
            <h1>{detail.name}</h1>
            {detail.archived ? (
              <span className="pill warm detail-archived-badge">
                <IconArchive width="12" height="12" />
                已归档
              </span>
            ) : null}
            <span className={`pill ${detail.upload_open ? "ok" : "muted"}`}>
              {detail.upload_open ? "上传开放中" : "上传已关闭"}
            </span>
            {detail.requires_passcode ? (
              <span className="pill warm">
                <IconLock width="12" height="12" /> 口令保护
              </span>
            ) : null}
          </div>
          <p className="lead">
            {detail.archived
              ? "活动已归档，上传与留言已关闭；画廊、留言与大屏仍可只读浏览。"
              : detail.upload_open
                ? "宾客扫描二维码即可免注册上传；上传处理完成后立刻出现在画廊与大屏。"
                : "上传已截止，宾客仍可浏览画廊；随时可以重新开放上传。"}
          </p>
        </div>
        <div className="detail-actions">
          <a
            className="btn btn-ghost btn-small"
            href={`/e/${encodeURIComponent(eventId)}`}
            target="_blank"
            rel="noreferrer"
          >
            打开宾客页
          </a>
          <a
            className="btn btn-ghost btn-small"
            href={`/e/${encodeURIComponent(eventId)}/screen`}
            target="_blank"
            rel="noreferrer"
          >
            <IconScreen width="15" height="15" />
            打开大屏
          </a>
          <a
            className="btn btn-ghost btn-small"
            href={adminExportZipUrl(eventId)}
            download
          >
            <IconDownload width="15" height="15" />
            打包下载
          </a>
          <button type="button" className="btn btn-ghost btn-small" onClick={onReload}>
            <IconRefresh width="15" height="15" />
            刷新
          </button>
        </div>
      </div>

      <HealthBanner health={health} />
      {detail.archived ? (
        <div className="archived-banner" role="status">
          <strong>活动已归档</strong>
          <span>上传与留言已关闭，已有画廊、留言与大屏保持可读；取消归档可恢复可写状态。</span>
        </div>
      ) : null}

      <div className="host-grid">
        <section className="panel qr-panel">
          <h2>邀请二维码</h2>
          <p className="pd">局域网与公网两个入口指向同一场活动，扫码即可上传。</p>
          <div className="qrduo">
            <div className="qrbox">
              <QrCode value={lanUrl} size={300} label="局域网活动二维码" />
              <b>局域网 · 优先</b>
              <span>{lanUrl}</span>
              <button
                type="button"
                className="mini-link copy-link"
                onClick={() => handleCopy(lanUrl, "局域网链接已复制")}
              >
                <IconCopy width="13" height="13" />
                复制局域网链接
              </button>
            </div>
            {publicUrl ? (
              <div className="qrbox">
                <QrCode value={publicUrl} size={300} label="公网活动二维码" />
                <b>公网 · 备用</b>
                <span>{publicUrl}</span>
                <button
                  type="button"
                  className="mini-link copy-link"
                  onClick={() => handleCopy(publicUrl, "公网链接已复制")}
                >
                  <IconCopy width="13" height="13" />
                  复制公网链接
                </button>
              </div>
            ) : (
              <div className="qrbox qr-missing">
                <div className="qr-missing-icon">
                  <IconCopy width="26" height="26" />
                </div>
                <b>公网未配置</b>
                <span>
                  当前为局域网模式，仅显示局域网二维码。配置 PUBLIC_BASE_URL 后可启用公网通道。
                </span>
              </div>
            )}
          </div>
        </section>

        <section className="panel settings-panel">
          <h2>活动设置</h2>
          <p className="pd">改动即时生效，不需要重启服务。</p>
          <div className="switch-row">
            <div className="st">
              <b>开放上传</b>
              <span>
                {detail.archived
                  ? "活动已归档，上传相关操作已禁用；取消归档后可恢复原上传开关状态。"
                  : detail.upload_open
                    ? "当前宾客可以继续上传；关闭后活动转为只读，进行中的分片会话会中止。"
                    : "当前已关闭上传；重新开启后宾客可继续扫码上传。"}
              </span>
            </div>
            <button
              type="button"
              className={`sw ${detail.upload_open ? "on" : ""}`}
              onClick={handleToggle}
              disabled={toggling || detail.archived}
              aria-label={detail.upload_open ? "关闭上传" : "开放上传"}
              aria-pressed={Boolean(detail.upload_open)}
            >
              <span className="visually-hidden">
                {detail.upload_open ? "关闭上传" : "开放上传"}
              </span>
            </button>
          </div>
          <div className="switch-row">
            <div className="st">
              <b>归档活动</b>
              <span>
                {detail.archived
                  ? "已归档：活动只读，上传与留言入口关闭；取消归档后恢复可写。"
                  : "归档后活动转为只读：关闭上传与留言，已有内容仍可浏览；随时可取消归档。"}
              </span>
            </div>
            <button
              type="button"
              className={`sw archive-switch ${detail.archived ? "on" : ""}`}
              onClick={() => handleArchive(!detail.archived)}
              disabled={archiving}
              aria-label={detail.archived ? "取消归档" : "归档活动"}
              aria-pressed={Boolean(detail.archived)}
            >
              <span className="visually-hidden">
                {detail.archived ? "取消归档" : "归档活动"}
              </span>
            </button>
          </div>
          <div className="settings-links">
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => handleCopy(lanUrl, "局域网链接已复制")}
            >
              <IconCopy width="14" height="14" />
              复制局域网链接
            </button>
            {publicUrl ? (
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => handleCopy(publicUrl, "公网链接已复制")}
              >
                <IconCopy width="14" height="14" />
                复制公网链接
              </button>
            ) : (
              <span className="muted small-note">公网未配置 · 仅局域网二维码</span>
            )}
          </div>
          <p className="pd small-note">
            活动 ID：<code>{detail.id}</code>
          </p>
        </section>

        <section className="panel wide uploads-panel">
          <div className="panel-title-row">
            <div>
              <h2>管理照片</h2>
              <p className="pd">
                删除后立即从画廊与大屏下架，可在提示条中撤销恢复；处理失败可重试或下载原文件。
                共 {uploadCount} 条已发布内容{videoCount ? `（含 ${videoCount} 段视频）` : ""}。
              </p>
            </div>
            <div className="panel-title-meta">
              {pendingCount > 0 ? (
                <span className="processing-pill">
                  <span className="mini-spinner" aria-hidden="true" />
                  {pendingCount} 个处理中
                </span>
              ) : null}
              <span className="muted">{uploads.length} 条记录</span>
            </div>
          </div>

          {failedCount > 0 ? (
            <div className="failed-banner" role="alert">
              <strong>{failedCount} 个上传处理失败</strong>
              <span>失败文件不会出现在画廊，也不会对外提供媒体；原文件已保留，可重试或下载原文件离线处理。</span>
            </div>
          ) : null}

          <div className="statrow six-stats">
            <div className="stat">
              <b>{uploaderCount}</b>
              <span>上传人数</span>
            </div>
            <div className="stat">
              <b>{photoCount}</b>
              <span>照片</span>
            </div>
            <div className="stat">
              <b>{videoCount}</b>
              <span>视频</span>
            </div>
            <div className={`stat ${failedCount > 0 ? "stat-fail" : ""}`}>
              <b>{failedCount}</b>
              <span>失败数</span>
            </div>
            <div className="stat">
              <b>{formatBytes(storageBytes)}</b>
              <span>存储占用</span>
            </div>
            <div className="stat">
              <b>{messageCount}</b>
              <span>留言数</span>
            </div>
          </div>

          {uploadsLoading && !uploads.length ? (
            <div className="gallery-loading">
              <div className="spinner" aria-hidden="true" />
              <p>正在加载上传列表…</p>
            </div>
          ) : uploadsError && !uploads.length ? (
            <div className="state-box">
              <p>{uploadsError}</p>
              <button type="button" className="btn btn-main btn-small" onClick={onReload}>
                <IconRetry width="15" height="15" />
                重新加载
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
                />
              ))}
            </div>
          ) : (
            <div className="empty-gallery compact">
              <div className="empty-icon">
                <IconImage width="28" height="28" />
              </div>
              <h3>还没有上传</h3>
              <p>把宾客页二维码发给朋友，上传成功后会显示在这里。</p>
            </div>
          )}
        </section>

        <AdminMessagesPanel eventId={eventId} onChanged={onRefreshDetail} />
      </div>
    </>
  );
}

export default function AdminPage({ eventId = null }) {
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
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    function onUnauthorized() {
      setAuth("login");
      setLoginError("登录已失效，请重新登录");
    }
    window.addEventListener("afterglow-unauthorized", onUnauthorized);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("afterglow-unauthorized", onUnauthorized);
    };
  }, []);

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
        setEventsError(errorMessage(err));
      }
    } finally {
      if (mountedRef.current && !silent) setEventsLoading(false);
    }
  }, []);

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
          setAuthError(errorMessage(err));
        }
      }
    }
    init();
    return () => {
      active = false;
    };
  }, []);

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
          setLoginError("登录已失效，请重新登录");
          return;
        }
        if (err && err.code === "not_found") {
          if (!silent) {
            setDetail(null);
            setUploads([]);
            setDetailError("活动不存在或已被移除");
          }
        } else if (!silent) {
          setDetailError(errorMessage(err));
        }
      } finally {
        if (mountedRef.current && !silent) {
          setDetailLoading(false);
          setUploadsLoading(false);
        }
      }
    },
    [eventId]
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
      setLoginError("请输入主持人密码");
      return;
    }
    setLoginPending(true);
    setLoginError("");
    try {
      await adminLogin(password);
      if (!mountedRef.current) return;
      setAuth("ready");
      await loadEvents({ silent: true });
      showToast("登录成功");
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "invalid_password") {
        setLoginError("口令不正确，请重试");
      } else {
        setLoginError(errorMessage(err));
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
    showToast("已退出登录");
  };

  const handleRefreshEvents = async () => {
    await loadEvents();
  };

  const handleCreate = async (name, passcode) => {
    setCreating(true);
    setCreateError("");
    try {
      const created = await adminCreateEvent(name, passcode);
      if (!mountedRef.current) return null;
      setEvents((previous) => [created, ...previous]);
      showToast("活动已创建");
      navigate(`/admin/events/${encodeURIComponent(created.id)}`);
      return created;
    } catch (err) {
      if (!mountedRef.current) return null;
      if (err && err.status === 401) {
        setAuth("login");
        setLoginError("登录已失效，请重新登录");
      } else {
        const message = errorMessage(err);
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
          ? `已开放 ${eventItem.name} 的上传`
          : `已关闭 ${eventItem.name} 的上传，进行中的分片会话已中止`
      );
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.status === 401) {
        setAuth("login");
        setLoginError("登录已失效，请重新登录");
      } else {
        showToast(errorMessage(err));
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
          <Brand tag="主持人后台" />
        </div>
        <div className="admin-login-card center">
          <div className="spinner" aria-hidden="true" />
          <p>正在确认登录状态…</p>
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
          <Brand tag="主持人后台" />
        </div>
        <div className="admin-login-card center">
          <h1>后台暂时无法连接</h1>
          <p className="pd">{authError}</p>
          <button
            type="button"
            className="btn btn-main"
            onClick={() => {
              setAuth("loading");
              window.location.reload();
            }}
          >
            重试
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="admin-page">
      <header className="admin-top">
        <div className="admin-top-in">
          <Link to="/admin" className="brand-link" aria-label="返回活动列表">
            <Brand tag="主持人后台" />
          </Link>
          <nav className="admin-nav" aria-label="主持台导航">
            <Link
              to="/admin"
              className={`nav-item ${eventId ? "" : "active"}`}
            >
              活动
            </Link>
            <span
              className="nav-item disabled"
              title="留言墙将在 T4 开放"
            >
              留言墙
              <em>T4</em>
            </span>
          </nav>
          <div className="admin-top-actions">
            {eventId ? (
              <Link to="/admin" className="btn btn-ghost btn-small">
                ← 活动列表
              </Link>
            ) : null}
            <button type="button" className="btn btn-ghost btn-small" onClick={handleLogout}>
              退出登录
            </button>
          </div>
        </div>
      </header>

      <main className="wrap admin-main">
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
          />
        )}
      </main>

      <footer className="guest-foot">
        <div className="fzh">追 忆 · A F T E R G L O W</div>
        <p>主持人后台 · 改动即时生效 · 原文件仅在这里可下载</p>
      </footer>
    </div>
  );
}
