import { useCallback, useEffect, useRef, useState } from "react";
import { guestUploadStatus } from "../api.js";
import { uploadFileWithResume } from "../upload.js";
import { errorMessage, formatBytes, sleep } from "../utils.js";
import { IconCheck, IconImage, IconRetry, IconUpload, IconVideo } from "../icons.jsx";
import { useI18n } from "../i18n/index.jsx";

const PHOTO_EXT = /\.(heic|heif)$/i;
const MAX_CONCURRENT = 2;

function previewKind(file) {
  if (file.type.startsWith("image/")) return "image";
  if (file.type.startsWith("video/")) return "video";
  if (PHOTO_EXT.test(file.name)) return "image";
  return "file";
}

function processingHint(item, stripMetadata = true, t) {
  if (!item) {
    return t(
      stripMetadata
        ? "upload.processing.thumbnailStripped"
        : "upload.processing.thumbnail"
    );
  }
  if (item.kind === "video") return t("upload.processing.video");
  if (PHOTO_EXT.test(item.name)) {
    return t(
      stripMetadata
        ? "upload.processing.heicStripped"
        : "upload.processing.heic"
    );
  }
  return t(
    stripMetadata
      ? "upload.processing.thumbnailStripped"
      : "upload.processing.thumbnail"
  );
}

function statusLabel(item, t) {
  switch (item.status) {
    case "waiting":
      return t("upload.status.waiting");
    case "uploading":
      return t("upload.status.uploading", { progress: item.progress });
    case "processing":
      return t("upload.status.processing");
    case "done":
      return t("upload.status.done");
    case "failed":
      return t("upload.status.failed");
    default:
      return item.status;
  }
}

export default function UploadPanel({
  eventId,
  uploadOpen,
  stripMetadata = true,
  onUploaded,
  onUploadStarted,
  onUploadFailed,
  onViewMine,
  onUploadsClosed,
  nickname: controlledNickname,
  onNicknameChange,
}) {
  const { t } = useI18n();
  const [localNickname, setLocalNickname] = useState(() => {
    try {
      return window.localStorage.getItem("pa_nickname") || "";
    } catch {
      return "";
    }
  });
  const nickname =
    controlledNickname !== undefined ? controlledNickname : localNickname;
  const [items, setItems] = useState([]);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef(null);
  const itemsRef = useRef([]);
  const pendingRef = useRef([]);
  const activeRef = useRef(0);
  const nextIdRef = useRef(0);
  const previewUrlsRef = useRef([]);
  const mountedRef = useRef(true);
  const callbacksRef = useRef({
    onUploaded,
    onUploadStarted,
    onUploadFailed,
    onViewMine,
    onUploadsClosed,
  });
  callbacksRef.current = {
    onUploaded,
    onUploadStarted,
    onUploadFailed,
    onViewMine,
    onUploadsClosed,
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const url of previewUrlsRef.current) URL.revokeObjectURL(url);
      previewUrlsRef.current = [];
    };
  }, []);

  const updateItem = useCallback((id, patch) => {
    const next = itemsRef.current.map((item) =>
      item.id === id ? { ...item, ...patch } : item
    );
    itemsRef.current = next;
    setItems(next);
  }, []);

  const pollUpload = useCallback(
    async (localId, uploadId) => {
      const deadline = Date.now() + 30 * 60 * 1000;
      let warnedNetwork = false;
      while (Date.now() < deadline) {
        if (!mountedRef.current) return { status: "cancelled" };
        try {
          const data = await guestUploadStatus(eventId, uploadId);
          if (data.task_state === "done") return { status: "done" };
          if (data.task_state === "failed" || data.status === "publish_failed") {
            return { status: "failed" };
          }
          const current = itemsRef.current.find((item) => item.id === localId);
          updateItem(localId, {
            detail:
              data.task_state === "queued"
                ? t("upload.pollQueued")
                : processingHint(current, stripMetadata, t),
          });
        } catch (err) {
          // Guest status is anti-enumerating: failed and deleted both
          // answer 404, so a completed upload disappearing here means
          // processing failed or the host took it down.
          if (err && (err.code === "not_found" || err.status === 404)) {
            return { status: "failed", reason: "failed_or_removed" };
          }
          if (err && err.code !== "network_error" && err.status && err.status !== 0) {
            return { status: "failed", reason: err.code };
          }
          if (!warnedNetwork) {
            warnedNetwork = true;
            updateItem(localId, { detail: t("upload.networkFlaky") });
          }
        }
        await sleep(1000);
      }
      return { status: "failed", reason: "timeout" };
    },
    [eventId, updateItem, stripMetadata, t]
  );

  const runItem = useCallback(
    async (item) => {
      const id = item.id;
      updateItem(id, {
        status: "uploading",
        progress: 0,
        detail: t("upload.chunkResumeOn"),
        error: null,
        uploadId: null,
        uploaderLabel: null,
      });
      try {
        const upload = await uploadFileWithResume({
          eventId,
          file: item.file,
          nickname: item.nickname,
          t,
          onProgress: (fraction) => {
            const pct = Math.round(fraction * 100);
            updateItem(id, { progress: pct });
          },
          onNotice: (message) =>
            updateItem(
              id,
              message === t("upload.notice.sessionRestarted")
                ? { detail: message, restarted: true }
                : { detail: message }
            ),
        });
        if (!mountedRef.current) return;
        const current = itemsRef.current.find((entry) => entry.id === id) || item;
        updateItem(id, {
          status: "processing",
          progress: 100,
          detail: processingHint(current, stripMetadata, t),
          uploadId: upload.id,
          uploaderLabel: upload.uploader_label || item.nickname.trim() || "guest",
        });
        callbacksRef.current.onUploadStarted?.(upload, {
          previewUrl: item.previewUrl,
        });
        const result = await pollUpload(id, upload.id);
        if (!mountedRef.current || result.status === "cancelled") return;
        if (result.status === "done") {
          updateItem(id, {
            status: "done",
            progress: 100,
            detail: t("upload.doneDetail"),
          });
          callbacksRef.current.onUploaded?.(upload);
        } else {
          callbacksRef.current.onUploadFailed?.(upload.id, result.reason);
          updateItem(id, {
            status: "failed",
            detail:
              result.reason === "failed_or_removed"
                ? t("upload.failedRemoved")
                : t("upload.failedRetry"),
            error: "processing_failed",
          });
        }
      } catch (err) {
        if (!mountedRef.current) return;
        let detail = errorMessage(t, err);
        if (err && err.code === "uploads_closed") {
          detail = t("upload.failedClosed");
          callbacksRef.current.onUploadsClosed?.();
        }
        updateItem(id, {
          status: "failed",
          detail,
          error: (err && err.code) || "failed",
        });
      }
    },
    [eventId, pollUpload, updateItem, stripMetadata, t]
  );

  const drainQueue = useCallback(
    function drain() {
      if (!mountedRef.current) return;
      while (activeRef.current < MAX_CONCURRENT && pendingRef.current.length) {
        const id = pendingRef.current.shift();
        const item = itemsRef.current.find((entry) => entry.id === id);
        if (!item) continue;
        activeRef.current += 1;
        Promise.resolve(runItem(item)).finally(() => {
          activeRef.current -= 1;
          if (mountedRef.current) drain();
        });
      }
    },
    [runItem]
  );

  const addFiles = useCallback(
    (fileList) => {
      const files = Array.from(fileList || []);
      if (!files.length) return;
      const currentNick = nickname.trim();
      try {
        window.localStorage.setItem("pa_nickname", currentNick);
      } catch {
        // Ignore blocked storage.
      }
      const created = files.map((file) => {
        nextIdRef.current += 1;
        const kind = previewKind(file);
        let previewUrl = null;
        if (file.type && (file.type.startsWith("image/") || file.type.startsWith("video/"))) {
          try {
            previewUrl = URL.createObjectURL(file);
            previewUrlsRef.current.push(previewUrl);
          } catch {
            previewUrl = null;
          }
        }
        return {
          id: nextIdRef.current,
          file,
          name: file.name,
          size: file.size,
          kind,
          previewUrl,
          status: "waiting",
          progress: 0,
          detail: "",
          error: null,
          uploadId: null,
          uploaderLabel: null,
          nickname: currentNick,
        };
      });
      const next = [...itemsRef.current, ...created];
      itemsRef.current = next;
      setItems(next);
      pendingRef.current.push(...created.map((item) => item.id));
      drainQueue();
    },
    [drainQueue, nickname]
  );

  const retryItem = useCallback(
    (id) => {
      const item = itemsRef.current.find((entry) => entry.id === id);
      if (!item) return;
      if (["waiting", "uploading", "processing"].includes(item.status)) return;
      updateItem(id, {
        status: "waiting",
        progress: 0,
        detail: t("upload.retryWaiting"),
        error: null,
        uploadId: null,
      });
      pendingRef.current.push(id);
      drainQueue();
    },
    [drainQueue, updateItem, t]
  );

  function handleNicknameInput(event) {
    const value = event.target.value;
    if (onNicknameChange) {
      onNicknameChange(value);
      return;
    }
    setLocalNickname(value);
    try {
      window.localStorage.setItem("pa_nickname", value.trim());
    } catch {
      // Ignore blocked storage.
    }
  }

  function openMine(item) {
    const target = item.uploaderLabel || item.nickname.trim() || "guest";
    callbacksRef.current.onViewMine?.(target, item.uploadId || null);
  }

  if (!uploadOpen) {
    return (
      <section className="panel upload-panel upload-closed" id="upload" aria-label={t("upload.sectionAria")}>
        <div className="closed-icon">
          <IconCheck width="28" height="28" />
        </div>
        <div>
          <h2>{t("upload.closedTitle")}</h2>
          <p className="pd">{t("upload.closedBody")}</p>
        </div>
      </section>
    );
  }

  const hasDone = items.some((item) => item.status === "done");
  const doneItem = items.find((item) => item.status === "done");
  const ordered = [...items].reverse();

  return (
    <section className="panel upload-panel" id="upload" aria-label={t("upload.sectionOpenAria")}>
      <div className="upload-head">
        <div>
          <h2>{t("upload.title")}</h2>
          <p className="pd">{t("upload.lead")}</p>
        </div>
        {hasDone ? (
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={() => openMine(doneItem)}
          >
            {t("upload.viewMine")}
          </button>
        ) : null}
      </div>

      <div className="upload-grid">
        <div className="field">
          <label htmlFor="nickname">{t("upload.nicknameLabel")}</label>
          <input
            id="nickname"
            type="text"
            maxLength={40}
            value={nickname}
            onChange={handleNicknameInput}
            placeholder={t("upload.nicknamePlaceholder")}
            autoComplete="off"
          />
        </div>

        <div
          className={`drop ${dragOver ? "over" : ""}`}
          role="button"
          tabIndex={0}
          onClick={(event) => {
            if (event.target !== inputRef.current) inputRef.current?.click();
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              inputRef.current?.click();
            }
          }}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            addFiles(event.dataTransfer.files);
          }}
        >
          <IconUpload width="38" height="38" />
          <p>{t("upload.dropPrimary")}</p>
          <small>{t("upload.dropTypes")}</small>
          <small>{t("upload.dropResume")}</small>
          <input
            ref={inputRef}
            type="file"
            id="files"
            className="visually-hidden"
            accept="image/jpeg,image/png,image/heic,image/heif,video/mp4,video/quicktime,video/*"
            multiple
            onChange={(event) => {
              addFiles(event.target.files);
              event.target.value = "";
            }}
          />
        </div>
      </div>
      <p className="upload-live-hint small-note">{t("upload.iphoneLiveHint")}</p>

      {ordered.length ? (
        <ul className="queue" aria-label={t("upload.queueAria")}>
          {ordered.map((item) => (
            <li
              key={item.id}
              className={`qitem q-${item.status}`}
              onClick={item.status === "done" ? () => openMine(item) : undefined}
              onKeyDown={
                item.status === "done"
                  ? (event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        openMine(item);
                      }
                    }
                  : undefined
              }
              tabIndex={item.status === "done" ? 0 : undefined}
              role={item.status === "done" ? "button" : undefined}
              aria-label={item.status === "done" ? t("upload.viewInGalleryAria", { name: item.name }) : undefined}
            >
              <div className="qthumb">
                <span className="qthumb-fallback" aria-hidden="true">
                  {item.kind === "video" ? (
                    <IconVideo width="22" height="22" />
                  ) : (
                    <IconImage width="22" height="22" />
                  )}
                </span>
                {item.previewUrl && item.kind === "image" ? (
                  <img
                    src={item.previewUrl}
                    alt=""
                    onError={(event) => {
                      event.currentTarget.style.display = "none";
                    }}
                  />
                ) : item.previewUrl && item.kind === "video" ? (
                  <video src={item.previewUrl} muted preload="metadata" />
                ) : null}
                {item.kind === "video" ? (
                  <span className="qkind">
                    <IconVideo width="12" height="12" />
                  </span>
                ) : null}
              </div>
              <div className="qi">
                <div className="qn">
                  <span className="qname">{item.name}</span>
                  <em>{PHOTO_EXT.test(item.name) ? "HEIC" : item.kind === "video" ? t("upload.kindVideo") : formatBytes(item.size)}</em>
                  {item.restarted ? (
                    <span className="restart-badge">{t("upload.restarted")}</span>
                  ) : null}
                </div>
                <div className="bar" aria-hidden="true">
                  <i style={{ width: `${item.status === "done" || item.status === "processing" ? 100 : item.progress}%` }} />
                </div>
                <div className={`qs ${item.status === "done" ? "done" : item.status === "processing" ? "proc" : item.status === "failed" ? "err" : ""}`}>
                  {item.status === "processing" ? (
                    <>
                      {t("upload.processingLabel")}
                      {item.detail ? <span className="qdetail">: {item.detail}</span> : null}
                    </>
                  ) : (
                    <>
                      {statusLabel(item, t)}
                      {item.detail ? <span className="qdetail"> · {item.detail}</span> : null}
                    </>
                  )}
                </div>
              </div>
              <div className="qactions">
                {item.status === "done" ? (
                  <button
                    type="button"
                    className="mini-link"
                    onClick={(event) => {
                      event.stopPropagation();
                      openMine(item);
                    }}
                  >
                     {t("upload.viewMineShort")}
                  </button>
                ) : null}
                {item.status === "failed" ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={(event) => {
                      event.stopPropagation();
                      retryItem(item.id);
                    }}
                  >
                    <IconRetry width="14" height="14" />
                    {t("common.retry")}
                  </button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="upload-empty muted">{t("upload.emptyHint")}</p>
      )}
    </section>
  );
}
