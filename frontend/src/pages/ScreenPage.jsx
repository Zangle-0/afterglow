import { useCallback, useEffect, useRef, useState } from "react";
import {
  guestGetAllGallery,
  guestGetAllMessages,
  guestGetEvent,
  guestGetGallerySince,
  guestGetMessagesSince,
} from "../api.js";
import Brand from "../components/Brand.jsx";
import QrCode from "../components/QrCode.jsx";
import { Link, useRouter } from "../router.jsx";
import {
  avatarColor,
  displayTime,
  errorMessage,
  formatShortTime,
  initials,
  mediaFor,
  screenImageUrl,
} from "../utils.js";
import {
  IconExpand,
  IconEyeOff,
  IconNext,
  IconPause,
  IconPlay,
  IconPrev,
  IconRetry,
} from "../icons.jsx";

const PHOTO_MS = 6000;
const VIDEO_MAX_MS = 30000;
const MESSAGE_MS = 6000;

function sortUploads(rows) {
  return [...rows].sort(
    (a, b) =>
      Number(Boolean(b.featured)) - Number(Boolean(a.featured)) ||
      b.id - a.id
  );
}

function slideKey(descriptor) {
  if (!descriptor) return null;
  return descriptor.kind === "message"
    ? `m-${descriptor.message.id}`
    : `u-${descriptor.upload.id}`;
}

function MessageCard({ message }) {
  const author = message.author_label || "guest";
  return (
    <div className="screen-message-wrap">
      <article className="screen-message-card">
        <span className="screen-message-label">留言</span>
        <p className="screen-message-body">{message.body}</p>
        <div className="screen-message-author">
          <span className="ava" style={{ background: avatarColor(author) }}>
            {initials(author)}
          </span>
          <b>{author}</b>
          <span>{formatShortTime(message.created_at, true)}</span>
        </div>
      </article>
    </div>
  );
}

export default function ScreenPage({ eventId }) {
  const { navigate } = useRouter();
  const [info, setInfo] = useState(null);
  const [loadState, setLoadState] = useState("loading");
  const [loadError, setLoadError] = useState("");
  const [uploads, setUploads] = useState([]);
  const [current, setCurrent] = useState(null);
  const [previous, setPrevious] = useState(null);
  const [playing, setPlaying] = useState(true);
  const [uiHidden, setUiHidden] = useState(false);
  const [offline, setOffline] = useState(false);
  const [showNewTag, setShowNewTag] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);

  const mountedRef = useRef(true);
  const uploadsRef = useRef([]);
  const messagesRef = useRef([]);
  const currentRef = useRef(null);
  const priorityRef = useRef([]);
  const seenIdsRef = useRef(new Set());
  const seenMessageIdsRef = useRef(new Set());
  const maxIdRef = useRef(0);
  const maxMessageIdRef = useRef(0);
  const uploadsSinceMessageRef = useRef(0);
  const lastUploadIdRef = useRef(null);
  const messageCycleRef = useRef(0);
  const pollingRef = useRef(false);
  const messagesPollingRef = useRef(false);
  const playingRef = useRef(true);
  const slideSeqRef = useRef(0);
  const videoRef = useRef(null);
  const newTagTimerRef = useRef(null);
  const prevTimerRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (newTagTimerRef.current) clearTimeout(newTagTimerRef.current);
      if (prevTimerRef.current) clearTimeout(prevTimerRef.current);
    };
  }, []);

  useEffect(() => {
    playingRef.current = playing;
  }, [playing]);

  const showSlide = useCallback((descriptor, isNew = false) => {
    const old = currentRef.current;
    currentRef.current = descriptor || null;
    slideSeqRef.current += 1;
    const seq = slideSeqRef.current;
    if (prevTimerRef.current) {
      clearTimeout(prevTimerRef.current);
      prevTimerRef.current = null;
    }
    if (old && descriptor && slideKey(old) !== slideKey(descriptor)) {
      setPrevious(old);
      prevTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setPrevious(null);
        prevTimerRef.current = null;
      }, 1100);
    } else {
      setPrevious(null);
    }
    setCurrent(
      descriptor ? { ...descriptor, isNew, seq } : null
    );
    if (newTagTimerRef.current) clearTimeout(newTagTimerRef.current);
    if (descriptor && isNew) {
      setShowNewTag(true);
      newTagTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setShowNewTag(false);
      }, 3200);
    } else {
      setShowNewTag(false);
    }
  }, []);

  const advance = useCallback(() => {
    const list = uploadsRef.current;
    if (!list.length) {
      showSlide(null, false);
      return;
    }
    let next = null;
    let isNew = false;
    if (priorityRef.current.length) {
      next = priorityRef.current.shift();
      isNew = true;
    }
    if (!next) {
      const messages = messagesRef.current;
      if (messages.length && uploadsSinceMessageRef.current >= 3) {
        const index = messageCycleRef.current % messages.length;
        next = { kind: "message", message: messages[index] };
        messageCycleRef.current += 1;
      } else {
        const lastId = lastUploadIdRef.current;
        const index =
          lastId == null ? -1 : list.findIndex((item) => item.id === lastId);
        const nextUpload =
          index === -1 ? list[0] : list[(index + 1) % list.length];
        next = { kind: "upload", upload: nextUpload };
      }
    }
    if (next.kind === "upload") {
      lastUploadIdRef.current = next.upload.id;
      uploadsSinceMessageRef.current += 1;
    } else {
      uploadsSinceMessageRef.current = 0;
    }
    showSlide(next, isNew);
  }, [showSlide]);

  const step = useCallback(
    (delta) => {
      const list = uploadsRef.current;
      if (!list.length) return;
      const currentId =
        currentRef.current && currentRef.current.kind === "upload"
          ? currentRef.current.upload.id
          : lastUploadIdRef.current;
      const index = list.findIndex((item) => item.id === currentId);
      const nextIndex =
        index === -1 ? 0 : (index + delta + list.length) % list.length;
      const nextUpload = list[nextIndex];
      lastUploadIdRef.current = nextUpload.id;
      showSlide({ kind: "upload", upload: nextUpload }, false);
    },
    [showSlide]
  );

  const loadScreen = useCallback(async () => {
    setLoadState("loading");
    setLoadError("");
    try {
      const data = await guestGetEvent(eventId);
      if (!mountedRef.current) return;
      setInfo(data);
      if (data.requires_passcode && !data.unlocked) {
        setLoadState("locked");
        return;
      }
      const [rows, messageRows] = await Promise.all([
        guestGetAllGallery(eventId),
        guestGetAllMessages(eventId).catch(() => []),
      ]);
      if (!mountedRef.current) return;
      const sorted = sortUploads(rows);
      const sortedMessages = [...messageRows].sort((a, b) => b.id - a.id);
      seenIdsRef.current = new Set(sorted.map((row) => row.id));
      seenMessageIdsRef.current = new Set(sortedMessages.map((row) => row.id));
      uploadsRef.current = sorted;
      messagesRef.current = sortedMessages;
      setUploads(sorted);
      maxIdRef.current = sorted.reduce((max, row) => Math.max(max, row.id), 0);
      maxMessageIdRef.current = sortedMessages.reduce(
        (max, row) => Math.max(max, row.id),
        0
      );
      priorityRef.current = [];
      uploadsSinceMessageRef.current = 0;
      lastUploadIdRef.current = null;
      messageCycleRef.current = 0;
      setPrevious(null);
      if (sorted.length) {
        const first = { kind: "upload", upload: sorted[0] };
        lastUploadIdRef.current = sorted[0].id;
        uploadsSinceMessageRef.current = 1;
        showSlide(first, false);
      } else {
        currentRef.current = null;
        setCurrent(null);
      }
      setLoadState("ready");
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "not_found") setLoadState("not_found");
      else {
        setLoadError(errorMessage(err));
        setLoadState("error");
      }
    }
  }, [eventId, showSlide]);

  useEffect(() => {
    loadScreen();
  }, [loadScreen]);

  // Poll for new uploads every 3 seconds; new items jump the queue.
  useEffect(() => {
    if (loadState !== "ready") return undefined;
    async function poll() {
      if (document.visibilityState !== "visible" || pollingRef.current) return;
      pollingRef.current = true;
      try {
        const rows = await guestGetGallerySince(eventId, maxIdRef.current);
        if (!mountedRef.current) return;
        const fresh = rows
          .filter((row) => !seenIdsRef.current.has(row.id))
          .sort((a, b) => a.id - b.id);
        if (fresh.length) {
          for (const row of fresh) seenIdsRef.current.add(row.id);
          maxIdRef.current = Math.max(
            maxIdRef.current,
            ...fresh.map((row) => row.id)
          );
          const merged = sortUploads([...fresh, ...uploadsRef.current]);
          uploadsRef.current = merged;
          setUploads(merged);
          priorityRef.current.push(
            ...[...fresh]
              .sort((a, b) => b.id - a.id)
              .map((upload) => ({ kind: "upload", upload }))
          );
          if (priorityRef.current.length > 200) {
            priorityRef.current = priorityRef.current.slice(-200);
          }
          if (!currentRef.current && playingRef.current) advance();
        }
        setOffline(false);
      } catch {
        if (mountedRef.current) setOffline(true);
      } finally {
        pollingRef.current = false;
      }
    }
    const timer = setInterval(poll, 3000);
    window.addEventListener("online", poll);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", poll);
    };
  }, [loadState, eventId, advance]);

  // Poll new guestbook messages via since increments; they queue as cards.
  useEffect(() => {
    if (loadState !== "ready") return undefined;
    async function pollMessages() {
      if (document.visibilityState !== "visible" || messagesPollingRef.current) {
        return;
      }
      messagesPollingRef.current = true;
      try {
        const rows = await guestGetMessagesSince(
          eventId,
          maxMessageIdRef.current
        );
        if (!mountedRef.current) return;
        const fresh = rows
          .filter((row) => !seenMessageIdsRef.current.has(row.id))
          .sort((a, b) => a.id - b.id);
        if (fresh.length) {
          for (const row of fresh) seenMessageIdsRef.current.add(row.id);
          maxMessageIdRef.current = Math.max(
            maxMessageIdRef.current,
            ...fresh.map((row) => row.id)
          );
          messagesRef.current = [...fresh, ...messagesRef.current].sort(
            (a, b) => b.id - a.id
          );
          priorityRef.current.push(
            ...[...fresh]
              .sort((a, b) => b.id - a.id)
              .map((message) => ({ kind: "message", message }))
          );
          if (priorityRef.current.length > 200) {
            priorityRef.current = priorityRef.current.slice(-200);
          }
          if (!currentRef.current && playingRef.current) advance();
        }
        setOffline(false);
      } catch {
        if (mountedRef.current) setOffline(true);
      } finally {
        messagesPollingRef.current = false;
      }
    }
    const timer = setInterval(pollMessages, 3000);
    window.addEventListener("online", pollMessages);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", pollMessages);
    };
  }, [loadState, eventId, advance]);

  // Photo/message 6s; video up to 30s (or onEnded).
  useEffect(() => {
    if (!current || !playing) return undefined;
    const duration =
      current.kind === "message"
        ? MESSAGE_MS
        : current.upload.kind === "video"
          ? VIDEO_MAX_MS
          : PHOTO_MS;
    const timer = setTimeout(() => {
      if (mountedRef.current) advance();
    }, duration);
    return () => clearTimeout(timer);
  }, [current, playing, advance]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (playing) {
      const attempt = video.play();
      if (attempt && typeof attempt.catch === "function") {
        attempt.catch(() => {
          if (mountedRef.current) {
            video.muted = true;
            const again = video.play();
            if (again && typeof again.catch === "function") again.catch(() => {});
          }
        });
      }
    } else {
      video.pause();
    }
  }, [playing, current]);

  const toggleFullscreen = useCallback(async () => {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else if (document.documentElement.requestFullscreen) {
        await document.documentElement.requestFullscreen();
      }
    } catch {
      // Fullscreen may be refused; F11 still works.
    }
  }, []);

  useEffect(() => {
    function onFullscreenChange() {
      setIsFullscreen(Boolean(document.fullscreenElement));
    }
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
  }, []);

  useEffect(() => {
    function onKeyDown(event) {
      const tag = event.target && event.target.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === " " || event.code === "Space") {
        event.preventDefault();
        setPlaying((value) => !value);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        step(-1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        advance();
      } else if (event.key === "h" || event.key === "H") {
        setUiHidden((value) => !value);
      } else if (event.key === "f" || event.key === "F") {
        toggleFullscreen();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [advance, step, toggleFullscreen]);

  if (loadState === "loading") {
    return (
      <div className="screen-page screen-state">
        <div className="spinner" aria-hidden="true" />
        <p>正在点亮大屏…</p>
      </div>
    );
  }

  if (loadState === "locked") {
    const guestUrls = info?.guest_urls || {};
    const lanUrl =
      guestUrls.lan || `${window.location.origin}/e/${encodeURIComponent(eventId)}`;
    const publicUrl = guestUrls.public || "";
    return (
      <div className="screen-page screen-state locked-screen">
        <div className="screen-waiting-bg" aria-hidden="true" />
        <div className="waiting-center">
          <div className="waiting-brand">
            追忆 <em>Afterglow</em>
          </div>
          <span className="live">
            <i />
            口令保护 · 大屏等待解锁
          </span>
          <h1>{info?.name || "活动"}</h1>
          <p className="waiting-big serif">请先扫码解锁</p>
          <div className="waiting-qrs">
            <div className="qrcard large">
              <QrCode value={lanUrl} size={240} label="局域网解锁二维码" />
              <p>扫码解锁 · 局域网</p>
            </div>
            {publicUrl ? (
              <div className="qrcard large">
                <QrCode value={publicUrl} size={240} label="公网解锁二维码" />
                <p>扫码解锁 · 公网</p>
              </div>
            ) : null}
          </div>
          <Link to={`/e/${eventId}`} className="btn btn-ghost btn-small">
            前往活动页解锁
          </Link>
        </div>
      </div>
    );
  }

  if (loadState === "not_found") {
    return (
      <div className="screen-page screen-state">
        <Brand tag="大屏轮播" />
        <div className="state-card">
          <h1>活动不存在</h1>
          <p className="pd">请确认活动二维码或链接是否正确。</p>
          <button type="button" className="btn btn-ghost" onClick={() => navigate("/")}>
            返回首页
          </button>
        </div>
      </div>
    );
  }

  if (loadState === "error") {
    return (
      <div className="screen-page screen-state">
        <Brand tag="大屏轮播" />
        <div className="state-card">
          <h1>大屏暂时无法连接</h1>
          <p className="pd">{loadError || "请检查网络后重试"}</p>
          <button type="button" className="btn btn-main" onClick={loadScreen}>
            <IconRetry width="16" height="16" />
            重试
          </button>
        </div>
      </div>
    );
  }

  const guestUrls = info?.guest_urls || {};
  const lanUrl =
    guestUrls.lan || `${window.location.origin}/e/${encodeURIComponent(eventId)}`;
  const publicUrl = guestUrls.public || "";

  const hasSlide = Boolean(current);
  const currentUpload =
    current && current.kind === "upload" ? current.upload : null;
  const uploader = currentUpload ? currentUpload.uploader_label || "guest" : "";
  const isVideo = currentUpload && currentUpload.kind === "video";
  const preview = currentUpload ? mediaFor(currentUpload, "preview") : null;
  const poster = currentUpload
    ? mediaFor(currentUpload, "poster") || mediaFor(currentUpload, "poster_thumb")
    : null;
  const photoUrl = currentUpload ? screenImageUrl(currentUpload) : null;

  return (
    <div
      className={`screen-page ${uiHidden ? "ui-hidden" : ""} ${
        isFullscreen ? "is-fullscreen" : ""
      }`}
      aria-label="大屏轮播"
      onClick={() => {
        if (uiHidden) setUiHidden(false);
      }}
      onMouseMove={() => {
        if (uiHidden) setUiHidden(false);
      }}
      onTouchStart={() => {
        if (uiHidden) setUiHidden(false);
      }}
    >
      <div className="screen-stage">
        {!hasSlide ? <div className="screen-waiting-bg" aria-hidden="true" /> : null}
        {previous && current && slideKey(previous) !== slideKey(current) ? (
          <div
            className={`screen-slide prev ${
              previous.kind === "message" ? "message-slide" : ""
            }`}
            key={`prev-${slideKey(previous)}`}
          >
            {previous.kind === "message" ? (
              <MessageCard message={previous.message} />
            ) : previous.upload.kind === "video" ? (
              mediaFor(previous.upload, "poster") && (
                <img
                  className="screen-media"
                  src={mediaFor(previous.upload, "poster")}
                  alt=""
                />
              )
            ) : (
              screenImageUrl(previous.upload) && (
                <img
                  className="screen-media"
                  src={screenImageUrl(previous.upload)}
                  alt=""
                />
              )
            )}
          </div>
        ) : null}
        {hasSlide ? (
          <div
            className={`screen-slide current ${
              current.kind === "message" ? "message-slide" : ""
            }`}
            key={`cur-${current.seq}`}
          >
            {current.kind === "message" ? (
              <MessageCard message={current.message} />
            ) : isVideo && preview ? (
              <video
                key={`video-${currentUpload.id}-${current.seq}`}
                ref={videoRef}
                className="screen-media screen-video"
                src={preview}
                poster={poster || undefined}
                autoPlay
                playsInline
                onEnded={advance}
                onError={() => setTimeout(() => mountedRef.current && advance(), 1200)}
              />
            ) : isVideo && poster ? (
              <img
                key={`poster-${currentUpload.id}-${current.seq}`}
                className="screen-media kb"
                src={poster}
                alt=""
                onError={() => setTimeout(() => mountedRef.current && advance(), 1200)}
              />
            ) : photoUrl ? (
              <img
                key={`photo-${currentUpload.id}-${current.seq}`}
                className="screen-media kb"
                src={photoUrl}
                alt=""
                onError={() => setTimeout(() => mountedRef.current && advance(), 1200)}
              />
            ) : (
              <div className="screen-missing">这条内容暂时无法加载</div>
            )}
          </div>
        ) : null}
      </div>

      <div className="screen-shade" aria-hidden="true" />

      {!hasSlide ? (
        <div className="waiting-center">
          <div className="waiting-brand">
            追忆 <em>Afterglow</em>
          </div>
          <span className="live">
            <i />
            等待第一张照片
          </span>
          <h1>{info?.name}</h1>
          <p className="waiting-big serif">扫码上传第一张照片</p>
          <p className="waiting-sub">扫码上传照片或视频，一起点亮今晚的大屏</p>
          <div className="waiting-qrs">
            <div className="qrcard large">
              <QrCode value={lanUrl} size={240} label="局域网扫码上传二维码" />
              <p>扫码上传 · 局域网</p>
            </div>
            {publicUrl ? (
              <div className="qrcard large">
                <QrCode value={publicUrl} size={240} label="公网扫码上传二维码" />
                <p>扫码上传 · 公网</p>
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className={`screen-top ${uiHidden ? "hidden" : ""}`}>
          <div className="screen-title">
            <div className="t">
              {info?.name}
              <small>AFTERGLOW · 扫码一起上墙</small>
            </div>
          </div>
          <div className="screen-qrs">
            <div className="qrcard">
              <QrCode value={lanUrl} size={190} label="局域网扫码上传二维码" />
              <p>{publicUrl ? "局域网 · 扫码上传" : "扫码上传"}</p>
            </div>
            {publicUrl ? (
              <div className="qrcard">
                <QrCode value={publicUrl} size={190} label="公网扫码上传二维码" />
                <p>公网 · 扫码上传</p>
              </div>
            ) : null}
          </div>
        </div>
      )}

      {current && current.kind === "upload" ? (
        <div className={`screen-caption ${uiHidden ? "hidden" : ""}`}>
          <span className="ava" style={{ background: avatarColor(uploader) }}>
            {initials(uploader)}
          </span>
          <div className="cb">
            <b>{uploader}</b>
            <span>{formatShortTime(displayTime(currentUpload), true)} 上传</span>
          </div>
        </div>
      ) : null}

      {hasSlide && current.isNew && showNewTag ? (
        <div className={`newtag ${showNewTag ? "show" : ""}`}>
          {current.kind === "message"
            ? "新留言上墙"
            : isVideo
              ? "新视频上墙"
              : "新照片上墙"}
        </div>
      ) : null}

      {offline ? (
        <div className="screen-offline" role="status">
          连接中断，正在自动重连…
        </div>
      ) : null}

      {hasSlide ? (
        <div
          className={`screen-controls ${uiHidden ? "hidden" : ""}`}
          onClick={(event) => event.stopPropagation()}
        >
          <button
            type="button"
            className="ctl"
            onClick={() => setPlaying((value) => !value)}
            aria-label={playing ? "暂停轮播" : "继续轮播"}
          >
            {playing ? <IconPause width="16" height="16" /> : <IconPlay width="16" height="16" />}
            {playing ? "暂停" : "继续"}
          </button>
          <button type="button" className="ctl" onClick={() => step(-1)} aria-label="上一张">
            <IconPrev width="16" height="16" />
            上一张
          </button>
          <button type="button" className="ctl" onClick={advance} aria-label="下一张">
            <IconNext width="16" height="16" />
            下一张
          </button>
          <button
            type="button"
            className="ctl"
            onClick={() => setUiHidden(true)}
            aria-label="隐藏界面"
          >
            <IconEyeOff width="16" height="16" />
            隐藏界面
          </button>
          <button
            type="button"
            className="ctl"
            onClick={toggleFullscreen}
            aria-label={isFullscreen ? "退出全屏" : "全屏"}
          >
            <IconExpand width="16" height="16" />
            {isFullscreen ? "退出全屏" : "全屏"}
          </button>
          <span className="screen-hint">空格 暂停 · 方向键 切换 · H 隐藏 · F 全屏</span>
        </div>
      ) : null}
    </div>
  );
}
