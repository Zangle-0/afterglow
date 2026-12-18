import { useCallback, useEffect, useRef, useState } from "react";
import {
  avatarColor,
  displayTime,
  formatDateTime,
  initials,
  lightboxFullUrl,
  lightboxPlaceholderUrl,
  mediaFor,
} from "../utils.js";
import { IconDownload, IconExpand, IconHeart, IconNext, IconPrev, IconShield } from "../icons.jsx";
import { useI18n } from "../i18n/index.jsx";

function distance(touches) {
  const [a, b] = touches;
  return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
}

function midpoint(touches) {
  const [a, b] = touches;
  return { x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
}

export default function Lightbox({
  uploads,
  index,
  onIndexChange,
  onClose,
  stripMetadata = true,
  onLike = null,
}) {
  const { locale, t } = useI18n();
  const open = index !== null && index !== undefined && uploads[index];
  const upload = open ? uploads[index] : null;
  const [mediaError, setMediaError] = useState(false);
  const [loadedKey, setLoadedKey] = useState(null);
  const [direction, setDirection] = useState(0);
  const [animSeq, setAnimSeq] = useState(0);
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [scale, setScale] = useState(1);
  const [tx, setTx] = useState(0);
  const [ty, setTy] = useState(0);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [infoHidden, setInfoHidden] = useState(false);
  const [livePlaying, setLivePlaying] = useState(false);
  const [videoArmed, setVideoArmed] = useState(false);

  const dialogRef = useRef(null);
  const videoRef = useRef(null);
  const liveVideoRef = useRef(null);
  const touchRef = useRef(null);
  const pinchRef = useRef(null);
  const lastTapRef = useRef(0);
  const scaleRef = useRef(1);
  const txRef = useRef(0);
  const tyRef = useRef(0);
  scaleRef.current = scale;
  txRef.current = tx;
  tyRef.current = ty;

  const step = useCallback(
    (delta) => {
      if (!uploads.length) return;
      const next = (index + delta + uploads.length) % uploads.length;
      setDirection(delta > 0 ? 1 : -1);
      setAnimSeq((value) => value + 1);
      onIndexChange(next);
    },
    [index, onIndexChange, uploads.length]
  );

  const resetView = useCallback(() => {
    setScale(1);
    setTx(0);
    setTy(0);
    setDragX(0);
    setDragging(false);
  }, []);

  useEffect(() => {
    setMediaError(false);
    resetView();
    const nextUpload = index !== null && index !== undefined ? uploads[index] : null;
    setLivePlaying(Boolean(nextUpload && nextUpload.kind === "live"));
    setVideoArmed(false);
    if (nextUpload && nextUpload.kind === "video") {
      const timer = setTimeout(() => setVideoArmed(true), 260);
      return () => clearTimeout(timer);
    }
    return undefined;
  }, [upload && upload.id, index, resetView]);

  useEffect(() => {
    if (!videoArmed || !upload || upload.kind !== "video") return;
    const video = videoRef.current;
    if (!video) return;
    const attempt = video.play();
    if (attempt && typeof attempt.catch === "function") attempt.catch(() => {});
  }, [videoArmed, upload && upload.kind, upload && upload.id]);

  useEffect(() => {
    if (!open) return undefined;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [open]);

  useEffect(() => {
    function onFullscreenChange() {
      const active = Boolean(document.fullscreenElement);
      setIsFullscreen(active);
      if (!active) setInfoHidden(false);
    }
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
  }, []);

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

  const isVideo = upload && upload.kind === "video";
  const isLive = upload && upload.kind === "live";
  const placeholderUrl = upload ? lightboxPlaceholderUrl(upload) : null;
  const fullUrl = upload ? lightboxFullUrl(upload) : null;
  const fullLoaded = Boolean(upload && loadedKey === upload.id);
  const livePreview = upload ? mediaFor(upload, "preview") : null;

  // I-6 progressive large: show medium first, swap in large when decoded.
  useEffect(() => {
    if (!upload || isVideo) return undefined;
    const uploadId = upload.id;
    if (!fullUrl || fullUrl === placeholderUrl) {
      setLoadedKey(uploadId);
      return undefined;
    }
    setLoadedKey(null);
    let cancelled = false;
    const loader = new Image();
    loader.onload = () => {
      if (!cancelled) setLoadedKey(uploadId);
    };
    loader.onerror = () => {
      if (!cancelled) setLoadedKey(null);
    };
    loader.src = fullUrl;
    return () => {
      cancelled = true;
    };
  }, [upload && upload.id, fullUrl, placeholderUrl, isVideo]);

  useEffect(() => {
    if (!isLive || !livePlaying) return;
    const video = liveVideoRef.current;
    if (!video) return;
    video.muted = true;
    const attempt = video.play();
    if (attempt && typeof attempt.catch === "function") attempt.catch(() => {});
  }, [isLive, livePlaying, upload && upload.id]);

  const toggleFullscreen = useCallback(async () => {
    const target = dialogRef.current || document.documentElement;
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
        return;
      }
      if (target && target.requestFullscreen) {
        await target.requestFullscreen();
        return;
      }
    } catch {
      // fall through to immersive fallback
    }
    setIsFullscreen((value) => {
      const next = !value;
      setInfoHidden(false);
      return next;
    });
  }, []);

  const clampScale = (value) => Math.min(4, Math.max(1, value));

  const applyScaleAt = (nextScale, clientX, clientY) => {
    const bounded = clampScale(nextScale);
    if (bounded <= 1) {
      setScale(1);
      setTx(0);
      setTy(0);
      return;
    }
    const rect = dialogRef.current?.getBoundingClientRect();
    const cx = rect ? rect.left + rect.width / 2 : window.innerWidth / 2;
    const cy = rect ? rect.top + rect.height / 2 : window.innerHeight / 2;
    const ratio = bounded / scaleRef.current;
    const nextTx = (clientX - cx) - ((clientX - cx) - txRef.current) * ratio;
    const nextTy = (clientY - cy) - ((clientY - cy) - tyRef.current) * ratio;
    setScale(bounded);
    setTx(nextTx);
    setTy(nextTy);
  };

  const toggleDoubleZoom = (clientX, clientY) => {
    if (scaleRef.current > 1) {
      setScale(1);
      setTx(0);
      setTy(0);
    } else {
      applyScaleAt(2, clientX, clientY);
    }
  };

  useEffect(() => {
    if (!upload) return undefined;
    const onWheel = (event) => {
      if (isVideo) return;
      if (!event.ctrlKey && scaleRef.current <= 1) return;
      event.preventDefault();
      applyScaleAt(scaleRef.current * (event.deltaY < 0 ? 1.12 : 0.89), event.clientX, event.clientY);
    };
    const node = dialogRef.current;
    if (node) node.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      if (node) node.removeEventListener("wheel", onWheel);
    };
  }, [upload && upload.id, isVideo]);

  if (!upload) return null;

  const uploader = upload.uploader_label || "guest";
  const timeLabel = formatDateTime(displayTime(upload), locale);
  const fullscreenActive = isFullscreen || Boolean(document.fullscreenElement);
  const uiHidden = fullscreenActive && infoHidden;
  const imageSrc = fullLoaded ? fullUrl || placeholderUrl : placeholderUrl || fullUrl;
  const zoomable = !isVideo && !(isLive && livePlaying);
  const mediaTransform = scale > 1
    ? `translate(${tx}px, ${ty}px) scale(${scale})`
    : dragX
      ? `translateX(${dragX}px)`
      : "none";

  const handleTouchStart = (event) => {
    if (event.touches.length === 2 && zoomable) {
      const mid = midpoint(event.touches);
      pinchRef.current = {
        startDist: distance(event.touches) || 1,
        startScale: scaleRef.current,
        x: mid.x,
        y: mid.y,
        startTx: txRef.current,
        startTy: tyRef.current,
      };
      touchRef.current = null;
      setDragging(false);
      return;
    }
    if (event.touches.length === 1) {
      const touch = event.touches[0];
      const now = Date.now();
      if (now - lastTapRef.current < 300 && zoomable) {
        lastTapRef.current = 0;
        toggleDoubleZoom(touch.clientX, touch.clientY);
        touchRef.current = null;
        return;
      }
      lastTapRef.current = now;
      touchRef.current = {
        x: touch.clientX,
        y: touch.clientY,
        startTx: txRef.current,
        startTy: tyRef.current,
        time: now,
        mode: scaleRef.current > 1 ? "pan" : "swipe",
      };
    }
  };

  const handleTouchMove = (event) => {
    if (event.touches.length === 2 && pinchRef.current && zoomable) {
      event.preventDefault();
      const pinch = pinchRef.current;
      const dist = distance(event.touches) || 1;
      const mid = midpoint(event.touches);
      const nextScale = clampScale(pinch.startScale * (dist / pinch.startDist));
      if (nextScale <= 1) {
        setScale(1);
        setTx(0);
        setTy(0);
      } else {
        const rect = dialogRef.current?.getBoundingClientRect();
        const cx = rect ? rect.left + rect.width / 2 : window.innerWidth / 2;
        const cy = rect ? rect.top + rect.height / 2 : window.innerHeight / 2;
        const contentX =
          (pinch.x - cx - pinch.startTx) / Math.max(pinch.startScale, 0.01);
        const contentY =
          (pinch.y - cy - pinch.startTy) / Math.max(pinch.startScale, 0.01);
        setScale(nextScale);
        setTx(mid.x - cx - contentX * nextScale);
        setTy(mid.y - cy - contentY * nextScale);
      }
      return;
    }
    if (!touchRef.current || event.touches.length !== 1) return;
    const touch = event.touches[0];
    const dx = touch.clientX - touchRef.current.x;
    const dy = touch.clientY - touchRef.current.y;
    if (touchRef.current.mode === "pan") {
      event.preventDefault();
      setTx(touchRef.current.startTx + dx);
      setTy(touchRef.current.startTy + dy);
      return;
    }
    if (Math.abs(dx) > Math.abs(dy) || dragging) {
      event.preventDefault();
      setDragging(true);
      setDragX(dx);
    }
  };

  const handleTouchEnd = (event) => {
    if (pinchRef.current) {
      pinchRef.current = null;
      if (scaleRef.current <= 1) resetView();
      return;
    }
    if (!touchRef.current) return;
    const touch = event.changedTouches && event.changedTouches[0];
    const ref = touchRef.current;
    touchRef.current = null;
    if (ref.mode === "pan") {
      if (scaleRef.current <= 1) resetView();
      return;
    }
    if (!touch) {
      setDragging(false);
      setDragX(0);
      return;
    }
    const dx = touch.clientX - ref.x;
    const dy = touch.clientY - ref.y;
    const elapsed = Math.max(1, Date.now() - ref.time);
    const fast = elapsed < 300 && Math.abs(dx) > 20;
    const passed = Math.abs(dx) > 48 || fast;
    setDragging(false);
    if (passed && Math.abs(dx) > Math.abs(dy) && scaleRef.current <= 1) {
      setDragX(0);
      step(dx < 0 ? 1 : -1);
    } else {
      setDragX(0);
    }
  };

  const handleMediaClick = (event) => {
    event.stopPropagation();
    if (fullscreenActive) {
      setInfoHidden((value) => !value);
      return;
    }
    if (isLive && !livePlaying) {
      setLivePlaying(true);
    }
  };

  return (
    <div
      ref={dialogRef}
      className={`lb on ${fullscreenActive ? "is-fullscreen" : ""} ${
        uiHidden ? "ui-hidden" : ""
      }`}
      role="dialog"
      aria-modal="true"
      aria-label={t("lightbox.ariaLabel")}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="lb-top">
        <span className="lb-count">
          {index + 1} / {uploads.length}
          {isVideo
            ? t("lightbox.videoSuffix")
            : isLive
              ? t("lightbox.liveSuffix")
              : ""}
        </span>
        <span className="sp" />
        {upload.original_url ? (
          <a
            className="lb-action"
            href={upload.original_url}
            download
            aria-label={t("common.downloadOriginalAria")}
          >
            <IconDownload width="16" height="16" />
            {t("common.downloadOriginalShort")}
          </a>
        ) : null}
        <button
          type="button"
          className="lb-action"
          onClick={toggleFullscreen}
          aria-label={fullscreenActive ? t("lightbox.exitFullscreen") : t("lightbox.fullscreen")}
        >
          <IconExpand width="16" height="16" />
          {fullscreenActive ? t("lightbox.exitFullscreen") : t("lightbox.fullscreen")}
        </button>
        <button type="button" onClick={onClose} aria-label={t("lightbox.closeAria")}>
          {t("common.close")}
        </button>
      </div>

      <div
        className="lb-mid"
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        onTouchCancel={() => {
          touchRef.current = null;
          pinchRef.current = null;
          setDragging(false);
          setDragX(0);
        }}
        onClick={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        {uploads.length > 1 ? (
          <button type="button" className="lb-nav lb-prev" onClick={() => step(-1)} aria-label={t("lightbox.prev")}>
            <IconPrev width="22" height="22" />
          </button>
        ) : null}

        <div
          className={`lb-media ${dragging ? "dragging" : ""}`}
          onClick={handleMediaClick}
          onDoubleClick={(event) => {
            event.stopPropagation();
            if (zoomable) toggleDoubleZoom(event.clientX, event.clientY);
          }}
          style={{ touchAction: "none" }}
        >
          {mediaError ? (
            <div className="lb-failed">
              <p>{t("lightbox.failedTitle")}</p>
              <span>{t("lightbox.failedSub")}</span>
            </div>
          ) : isVideo ? (
            mediaFor(upload, "preview") ? (
              <video
                key={`video-${upload.id}-${animSeq}`}
                ref={videoRef}
                className={`lb-video dir-${direction} anim-${animSeq}`}
                src={mediaFor(upload, "preview")}
                poster={mediaFor(upload, "poster") || mediaFor(upload, "poster_thumb") || undefined}
                controls
                autoPlay={false}
                playsInline
                onClick={(event) => event.stopPropagation()}
                onError={() => setMediaError(true)}
              />
            ) : (
              <div className="lb-failed">
                <p>{t("lightbox.videoUnavailable")}</p>
              </div>
            )
          ) : imageSrc ? (
            <div
              key={`wrap-${upload.id}-${animSeq}`}
              className={`lb-photo-wrap dir-${direction}`}
              style={{
                transform: mediaTransform,
                transition: dragging ? "none" : "transform 200ms ease",
              }}
            >
              <img
                key={`img-${upload.id}-${animSeq}`}
                className="lb-img"
                src={imageSrc}
                alt={
                  isLive
                    ? t("lightbox.altLive", { uploader })
                    : t("lightbox.altPhoto", { uploader })
                }
                draggable={false}
                onError={() => setMediaError(true)}
              />
              {isLive && livePreview && livePlaying ? (
                <video
                  key={`live-${upload.id}-${animSeq}`}
                  ref={liveVideoRef}
                  className="lb-live-video"
                  src={livePreview}
                  muted
                  playsInline
                  autoPlay
                  onEnded={() => setLivePlaying(false)}
                  onError={() => setLivePlaying(false)}
                />
              ) : null}
              {isLive && !livePlaying ? (
                <span className="lb-live-replay">{t("lightbox.replayLive")}</span>
              ) : null}
            </div>
          ) : (
            <div className="lb-failed">
              <p>{t("lightbox.photoUnavailable")}</p>
            </div>
          )}
        </div>

        {uploads.length > 1 ? (
          <button type="button" className="lb-nav lb-next" onClick={() => step(1)} aria-label={t("lightbox.next")}>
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
          <span>{t("common.uploadedAt", { time: timeLabel })}</span>
        </div>
        {onLike ? (
          <button
            type="button"
            className={`lb-like ${upload.liked ? "on" : ""}`}
            onClick={(event) => {
              event.stopPropagation();
              onLike(upload);
            }}
            aria-label={
              upload.liked
                ? t("guest.unlikeAria")
                : t("guest.likeAria")
            }
            aria-pressed={Boolean(upload.liked)}
          >
            <IconHeart filled={Boolean(upload.liked)} width="16" height="16" />
            <span>{upload.like_count || 0}</span>
          </button>
        ) : null}
        <span className="priv">
          <IconShield width="13" height="13" />
          {stripMetadata
            ? t("lightbox.privacyStripped")
            : t("lightbox.privacyRaw")}
        </span>
      </div>
    </div>
  );
}
