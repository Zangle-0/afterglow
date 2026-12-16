import { useCallback, useEffect, useRef, useState } from "react";
import { guestUploadStatus } from "../api.js";
import { uploadFileWithResume } from "../upload.js";
import { errorMessage, formatBytes, sleep } from "../utils.js";
import { IconCheck, IconImage, IconRetry, IconUpload, IconVideo } from "../icons.jsx";

const PHOTO_EXT = /\.(heic|heif)$/i;

function previewKind(file) {
  if (file.type.startsWith("image/")) return "image";
  if (file.type.startsWith("video/")) return "video";
  if (PHOTO_EXT.test(file.name)) return "image";
  return "file";
}

export default function UploadPanel({
  eventId,
  uploadOpen,
  onUploaded,
  onViewMine,
  onUploadsClosed,
}) {
  const [nickname, setNickname] = useState(() => {
    try {
      return window.localStorage.getItem("pa_nickname") || "";
    } catch {
      return "";
    }
  });
  const [items, setItems] = useState([]);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef(null);
  const itemsRef = useRef([]);
  const pendingRef = useRef([]);
  const busyRef = useRef(false);
  const nextIdRef = useRef(0);
  const previewUrlsRef = useRef([]);
  const mountedRef = useRef(true);
  const callbacksRef = useRef({ onUploaded, onViewMine, onUploadsClosed });
  callbacksRef.current = { onUploaded, onViewMine, onUploadsClosed };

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
          updateItem(localId, {
            detail:
              data.task_state === "queued"
                ? "排队处理中…"
                : "处理中：转码 / 剥离位置信息 / 生成缩略图…",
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
            updateItem(localId, { detail: "网络波动，继续查询处理进度…" });
          }
        }
        await sleep(1000);
      }
      return { status: "failed", reason: "timeout" };
    },
    [eventId, updateItem]
  );

  const runItem = useCallback(
    async (item) => {
      const id = item.id;
      updateItem(id, {
        status: "uploading",
        progress: 0,
        detail: "准备上传…",
        error: null,
        uploadId: null,
        uploaderLabel: null,
      });
      try {
        const upload = await uploadFileWithResume({
          eventId,
          file: item.file,
          nickname: item.nickname,
          onProgress: (fraction) => {
            const pct = Math.round(fraction * 100);
            updateItem(id, { progress: pct, detail: `上传中 ${pct}% · 分片续传已开启` });
          },
          onNotice: (message) => updateItem(id, { detail: message }),
        });
        if (!mountedRef.current) return;
        updateItem(id, {
          status: "processing",
          progress: 100,
          detail: "已收到，正在处理：转码 / 剥离位置信息 / 生成缩略图…",
          uploadId: upload.id,
          uploaderLabel: upload.uploader_label || item.nickname.trim() || "guest",
        });
        const result = await pollUpload(id, upload.id);
        if (!mountedRef.current || result.status === "cancelled") return;
        if (result.status === "done") {
          updateItem(id, {
            status: "done",
            progress: 100,
            detail: "处理完成 · 画廊与大屏都能看到",
          });
          callbacksRef.current.onUploaded?.(upload);
        } else {
          updateItem(id, {
            status: "failed",
            detail:
              result.reason === "failed_or_removed"
                ? "处理失败或已被主持人下架（主持人后台可查看）"
                : "处理失败，请重试或让主持人后台查看",
            error: "processing_failed",
          });
        }
      } catch (err) {
        if (!mountedRef.current) return;
        let detail = errorMessage(err);
        if (err && err.code === "uploads_closed") {
          detail = "上传已截止，无法继续上传";
          callbacksRef.current.onUploadsClosed?.();
        }
        updateItem(id, {
          status: "failed",
          detail,
          error: (err && err.code) || "failed",
        });
      }
    },
    [eventId, pollUpload, updateItem]
  );

  const drainQueue = useCallback(async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    try {
      while (pendingRef.current.length) {
        if (!mountedRef.current) break;
        const id = pendingRef.current.shift();
        const item = itemsRef.current.find((entry) => entry.id === id);
        if (!item) continue;
        await runItem(item);
      }
    } finally {
      busyRef.current = false;
    }
  }, [runItem]);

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
        if (kind && file.type && (file.type.startsWith("image/") || file.type.startsWith("video/"))) {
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
          detail: "等待上传…",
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
        detail: "等待重试…",
        error: null,
        uploadId: null,
      });
      pendingRef.current.push(id);
      drainQueue();
    },
    [drainQueue, updateItem]
  );

  function onNicknameChange(event) {
    const value = event.target.value;
    setNickname(value);
    try {
      window.localStorage.setItem("pa_nickname", value.trim());
    } catch {
      // Ignore blocked storage.
    }
  }

  if (!uploadOpen) {
    return (
      <section className="panel upload-panel upload-closed" id="upload" aria-label="上传">
        <div className="closed-icon">
          <IconCheck width="28" height="28" />
        </div>
        <div>
          <h2>上传已截止</h2>
          <p className="pd">
            主持人已关闭本场活动的上传，感谢你的分享。下方画廊仍可继续浏览已上墙的照片和视频。
          </p>
        </div>
      </section>
    );
  }

  const hasDone = items.some((item) => item.status === "done");
  const doneItem = items.find((item) => item.status === "done");
  const ordered = [...items].reverse();

  return (
    <section className="panel upload-panel" id="upload" aria-label="上传照片或视频">
      <div className="upload-head">
        <div>
          <h2>上传照片 / 视频</h2>
          <p className="pd">
            免注册，填个昵称就能传。处理完成后立刻出现在画廊和大屏。
          </p>
        </div>
        {hasDone ? (
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={() => {
              const target = doneItem.uploaderLabel || doneItem.nickname.trim() || "guest";
              callbacksRef.current.onViewMine?.(target);
            }}
          >
            去画廊看我的照片
          </button>
        ) : null}
      </div>

      <div className="upload-grid">
        <div className="field">
          <label htmlFor="nickname">你的昵称（会显示在照片下）</label>
          <input
            id="nickname"
            type="text"
            maxLength={40}
            value={nickname}
            onChange={onNicknameChange}
            placeholder="例如：小马"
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
          <IconUpload width="34" height="34" />
          <p>点击选择照片 / 视频，或拖到这里</p>
          <small>支持 JPG · PNG · HEIC · MP4 / MOV · 可多选</small>
          <small>大文件自动分片续传，断网回来接着传</small>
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

      {ordered.length ? (
        <ul className="queue" aria-label="上传队列">
          {ordered.map((item) => (
            <li key={item.id} className={`qitem q-${item.status}`}>
              <div className="qthumb">
                {item.previewUrl && item.kind === "image" ? (
                  <img src={item.previewUrl} alt="" />
                ) : item.previewUrl && item.kind === "video" ? (
                  <video src={item.previewUrl} muted preload="metadata" />
                ) : (
                  <IconImage width="22" height="22" />
                )}
                {item.kind === "video" ? (
                  <span className="qkind">
                    <IconVideo width="12" height="12" />
                  </span>
                ) : null}
              </div>
              <div className="qi">
                <div className="qn">
                  <span className="qname">{item.name}</span>
                  <em>{PHOTO_EXT.test(item.name) ? "HEIC" : item.kind === "video" ? "视频" : formatBytes(item.size)}</em>
                </div>
                <div className="bar" aria-hidden="true">
                  <i style={{ width: `${item.status === "done" || item.status === "processing" ? 100 : item.progress}%` }} />
                </div>
                <div className={`qs ${item.status === "done" ? "done" : item.status === "processing" ? "proc" : item.status === "failed" ? "err" : ""}`}>
                  {item.status === "waiting" ? "等待上传" : null}
                  {item.status === "uploading" ? `上传中 ${item.progress}%` : null}
                  {item.status === "processing" ? "处理中" : null}
                  {item.status === "done" ? "已上墙" : null}
                  {item.status === "failed" ? "失败" : null}
                  <span className="qdetail"> · {item.detail}</span>
                </div>
              </div>
              <div className="qactions">
                {item.status === "done" ? (
                  <button
                    type="button"
                    className="mini-link"
                    onClick={() => {
                      const target = item.uploaderLabel || item.nickname.trim() || "guest";
                      callbacksRef.current.onViewMine?.(target);
                    }}
                  >
                    看我的照片
                  </button>
                ) : null}
                {item.status === "failed" ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => retryItem(item.id)}
                  >
                    <IconRetry width="14" height="14" />
                    重试
                  </button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="upload-empty muted">还没有选择文件。第一批照片上墙后，这里会显示每个文件的上传进度。</p>
      )}
    </section>
  );
}
