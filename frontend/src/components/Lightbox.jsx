import { useCallback, useEffect, useRef, useState } from "react";
import {
  avatarColor,
  displayTime,
  formatDateTime,
  initials,
  lightboxImageUrl,
  mediaFor,
} from "../utils.js";
import { IconClose, IconDownload, IconNext, IconPrev, IconShield } from "../icons.jsx";

export default function Lightbox({ uploads, index, onIndexChange, onClose }) {
  const open = index !== null && index !== undefined && uploads[index];
  const upload = open ? uploads[index] : null;
  const [mediaError, setMediaError] = useState(false);
  const touchRef = useRef(null);

  const step = useCallback(
    (delta) => {
      if (!uploads.length) return;
      const next = (index + delta + uploads.length) % uploads.length;
      onIndexChange(next);
    },
    [index, onIndexChange, uploads.length]
  );

  useEffect(() => {
    setMediaError(false);
  }, [upload && upload.id]);

  useEffect(() => {
    if (!open) return undefined;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    function onKeyDown(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        step(-1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        step(1);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onClose, step]);

  if (!upload) return null;

  const isVideo = upload.kind === "video";
  const preview = mediaFor(upload, "preview");
  const poster = mediaFor(upload, "poster") || mediaFor(upload, "poster_thumb");
  const imageUrl = lightboxImageUrl(upload);
  const uploader = upload.uploader_label || "guest";
  const timeLabel = formatDateTime(displayTime(upload));

  return (
    <div
      className="lb on"
      role="dialog"
      aria-modal="true"
      aria-label="照片详情"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="lb-top">
        <span className="lb-count">
          {index + 1} / {uploads.length}
          {isVideo ? " · 视频预览 720p" : ""}
        </span>
        <span className="sp" />
        {upload.original_url ? (
          <a
            className="lb-action"
            href={upload.original_url}
            download
            aria-label="下载原图"
          >
            <IconDownload width="16" height="16" />
            下载原图
          </a>
        ) : null}
        <button type="button" onClick={onClose} aria-label="关闭大图">
          <IconClose width="16" height="16" />
          关闭 ✕
        </button>
      </div>

      <div
        className="lb-mid"
        onTouchStart={(event) => {
          const touch = event.changedTouches[0];
          touchRef.current = { x: touch.clientX, y: touch.clientY };
        }}
        onTouchEnd={(event) => {
          if (!touchRef.current) return;
          const touch = event.changedTouches[0];
          const dx = touch.clientX - touchRef.current.x;
          const dy = touch.clientY - touchRef.current.y;
          touchRef.current = null;
          if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy)) {
            step(dx < 0 ? 1 : -1);
          }
        }}
        onClick={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        {uploads.length > 1 ? (
          <button type="button" className="lb-nav lb-prev" onClick={() => step(-1)} aria-label="上一张">
            <IconPrev width="22" height="22" />
          </button>
        ) : null}

        <div className="lb-media" onClick={(event) => event.stopPropagation()}>
          {mediaError ? (
            <div className="lb-failed">
              <p>这条内容暂时无法加载</p>
              <span>可能已被主持人下架，或网络暂时中断。</span>
            </div>
          ) : isVideo ? (
            preview ? (
              <video
                key={upload.id}
                className="lb-video"
                src={preview}
                poster={poster || undefined}
                controls
                autoPlay
                playsInline
                onError={() => setMediaError(true)}
              />
            ) : (
              <div className="lb-failed">
                <p>视频预览暂不可用</p>
              </div>
            )
          ) : imageUrl ? (
            <img
              key={upload.id}
              src={imageUrl}
              alt={`${uploader} 上传的${isVideo ? "视频" : "照片"}`}
              onError={() => setMediaError(true)}
            />
          ) : (
            <div className="lb-failed">
              <p>图片暂不可用</p>
            </div>
          )}
        </div>

        {uploads.length > 1 ? (
          <button type="button" className="lb-nav lb-next" onClick={() => step(1)} aria-label="下一张">
            <IconNext width="22" height="22" />
          </button>
        ) : null}
      </div>

      <div className="lb-cap" onClick={(event) => event.stopPropagation()}>
        <span className="ava" style={{ background: avatarColor(uploader) }}>
          {initials(uploader)}
        </span>
        <div className="lb-cap-text">
          <b>{uploader}</b>
          <span>{timeLabel} 上传</span>
        </div>
        <span className="priv">
          <IconShield width="13" height="13" />
          GPS 已剥离 · 原文件主持人可下
        </span>
      </div>
    </div>
  );
}
