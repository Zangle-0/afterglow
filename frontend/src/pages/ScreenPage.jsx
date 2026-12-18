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
  guestShareInfo,
  initials,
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
const MESSAGE_MS = 6000;
const SWIPE_THRESHOLD = 48;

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
  const [progress, setProgress] = useState(0);
  const [imageLoaded, setImageLoaded] = useState(false);
  const [loadedSeq, setLoadedSeq] = useState(null);
  const [direction, setDirection] = useState(0);
  const [dragX, setDragX] = useState(0);

  const mountedRef = useRef(true);
  const uploadsRef = useRef([]);
  const messagesRef = useRef([]);
  const currentRef = useRef(null);
  const priorityRef = useRef([]);
  const seenIdsRef = useRef(new Set());
  const seenMessageIdsRef = useRef(new Set());
  const sinceCursorRef = useRef("1970-01-01T00:00:00Z|0");
  const maxMessageIdRef = useRef(0);
  const uploadsSinceMessageRef = useRef(0);
  const lastUploadIdRef = useRef(null);
  const messageCycleRef = useRef(0);
  const pollingRef = useRef(false);
  const messagesPollingRef = useRef(false);
  const playingRef = useRef(true);
  const slideSeqRef = useRef(0);
  const newTagTimerRef = useRef(null);
  const prevTimerRef = useRef(null);
  const deadlineRef = useRef(null);
  const remainingRef = useRef(null);
  const durationRef = useRef(PHOTO_MS);
  const timerRef = useRef(null);
  const progressRafRef = useRef(null);
  const slideLoadedRef = useRef(false);
  const advanceRef = useRef(null);
  const swipeRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (newTagTimerRef.current) clearTimeout(newTagTimerRef.current);
      if (prevTimerRef.current) clearTimeout(prevTimerRef.current);
      if (timerRef.current) clearTimeout(timerRef.current);
      if (progressRafRef.current) cancelAnimationFrame(progressRafRef.current);
    };
  }, []);

  useEffect(() => {
    playingRef.current = playing;
  }, [playing]);

  const clearSlideTiming = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (progressRafRef.current) {
      cancelAnimationFrame(progressRafRef.current);
      progressRafRef.current = null;
    }
  }, []);

  const showSlide = useCallback((descriptor, isNew = false) => {
    const old = currentRef.current;
    slideSeqRef.current += 1;
    const seq = slideSeqRef.current;
    const nextCurrent = descriptor ? { ...descriptor, isNew, seq } : null;
    currentRef.current = nextCurrent;
    clearSlideTiming();
    deadlineRef.current = null;
    remainingRef.current = null;
    slideLoadedRef.current = false;
    setProgress(0);
    setImageLoaded(false);
    setDragX(0);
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
    setCurrent(nextCurrent);
    if (newTagTimerRef.current) clearTimeout(newTagTimerRef.current);
    if (descriptor && isNew) {
      setShowNewTag(true);
      newTagTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setShowNewTag(false);
      }, 3200);
    } else {
      setShowNewTag(false);
    }
  }, [clearSlideTiming]);

  const beginOrResumeSlide = useCallback((seq) => {
    const cur = currentRef.current;
    if (!cur) return;
    if (seq !== undefined && seq !== null && cur.seq !== seq) return;
    if (cur.kind === "upload") {
      slideLoadedRef.current = true;
      setImageLoaded(true);
    }
    const duration = cur.kind === "message" ? MESSAGE_MS : PHOTO_MS;
    durationRef.current = duration;
    clearSlideTiming();
    if (!playingRef.current) {
      deadlineRef.current = null;
      if (remainingRef.current === null) remainingRef.current = duration;
      return;
    }
    const remaining =
      remainingRef.current === null ? duration : remainingRef.current;
    if (remaining <= 0) {
      advanceRef.current?.();
      return;
    }
    const now = Date.now();
    deadlineRef.current = now + remaining;
    remainingRef.current = null;
    setProgress(Math.max(0, 1 - remaining / duration));
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      if (!mountedRef.current) return;
      // While hidden, leave the wall-clock deadline expired; visibilitychange
      // / pageshow / focus catches up exactly one slide on return (D-3).
      if (document.visibilityState === "hidden") return;
      deadlineRef.current = null;
      remainingRef.current = null;
      advanceRef.current?.();
    }, remaining);
    const tick = () => {
      const dl = deadlineRef.current;
      if (dl === null) return;
      const rem = dl - Date.now();
      setProgress(Math.min(1, Math.max(0, 1 - rem / duration)));
      if (rem > 0) {
        progressRafRef.current = requestAnimationFrame(tick);
      } else {
        progressRafRef.current = null;
      }
    };
    progressRafRef.current = requestAnimationFrame(tick);
  }, [clearSlideTiming]);

  const advance = useCallback(() => {
    const list = uploadsRef.current;
    const msgs = messagesRef.current;
    if (!list.length && !msgs.length) {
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
      if (msgs.length && (!list.length || uploadsSinceMessageRef.current >= 3)) {
        const index = messageCycleRef.current % msgs.length;
        next = { kind: "message", message: msgs[index] };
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
    setDirection(1);
    showSlide(next, isNew);
  }, [showSlide]);
  advanceRef.current = advance;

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
      setDirection(delta < 0 ? -1 : 1);
      showSlide({ kind: "upload", upload: nextUpload }, false);
    },
    [showSlide]
  );

  // Pause freezes remaining wall-clock time; resume continues from it.
  useEffect(() => {
    if (!current) return;
    if (!playing) {
      if (deadlineRef.current !== null) {
        remainingRef.current = Math.max(0, deadlineRef.current - Date.now());
        deadlineRef.current = null;
      }
      clearSlideTiming();
    } else if (slideLoadedRef.current || current.kind === "message") {
      beginOrResumeSlide(current.seq);
    } else {
      // Photo is still loading; onLoad will start from full duration.
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing]);

  // New slide: messages/timers start timing immediately, photos wait onLoad.
  useEffect(() => {
    if (!current) {
      clearSlideTiming();
      deadlineRef.current = null;
      remainingRef.current = null;
      setProgress(0);
      return;
    }
    clearSlideTiming();
    deadlineRef.current = null;
    remainingRef.current = null;
    slideLoadedRef.current = false;
    setImageLoaded(false);
    setProgress(0);
    if (current.kind === "message") {
      slideLoadedRef.current = true;
      setImageLoaded(true);
      beginOrResumeSlide(current.seq);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current && current.seq]);

  // The photo load event only records loadedSeq; timing starts in this
  // effect after the slide-reset effect, avoiding an onLoad/effect race.
  useEffect(() => {
    const cur = currentRef.current;
    if (!cur || cur.kind !== "upload") return;
    if (loadedSeq !== cur.seq) return;
    slideLoadedRef.current = true;
    setImageLoaded(true);
    beginOrResumeSlide(cur.seq);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedSeq, current && current.seq]);

  const catchUpIfExpired = useCallback(() => {
    if (!mountedRef.current) return;
    if (!playingRef.current) return;
    const dl = deadlineRef.current;
    if (dl === null) return;
    if (Date.now() < dl) return;
    clearSlideTiming();
    deadlineRef.current = null;
    remainingRef.current = null;
    setProgress(0);
    advanceRef.current?.();
  }, [clearSlideTiming]);

  useEffect(() => {
    function onVisible() {
      if (document.visibilityState === "visible") catchUpIfExpired();
    }
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("pageshow", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("pageshow", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, [catchUpIfExpired]);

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
      const [galleryPage, messageRows] = await Promise.all([
        guestGetAllGallery(eventId),
        guestGetAllMessages(eventId).catch(() => []),
      ]);
      if (!mountedRef.current) return;
      const rows = Array.isArray(galleryPage)
        ? galleryPage
        : galleryPage.uploads || [];
      if (!Array.isArray(galleryPage) && galleryPage.next_since) {
        sinceCursorRef.current = galleryPage.next_since;
      }
      const sorted = sortUploads(rows.filter((row) => row.kind !== "video"));
      const sortedMessages = [...messageRows].sort((a, b) => b.id - a.id);
      seenIdsRef.current = new Set(sorted.map((row) => row.id));
      seenMessageIdsRef.current = new Set(sortedMessages.map((row) => row.id));
      uploadsRef.current = sorted;
      messagesRef.current = sortedMessages;
      setUploads(sorted);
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
        lastUploadIdRef.current = sorted[0].id;
        uploadsSinceMessageRef.current = 1;
        showSlide({ kind: "upload", upload: sorted[0] }, false);
      } else if (sortedMessages.length) {
        showSlide({ kind: "message", message: sortedMessages[0] }, false);
        messageCycleRef.current = 1;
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

  // Poll floor items: photos/live only; videos never enter the slideshow.
  useEffect(() => {
    if (loadState !== "ready") return undefined;
    async function poll() {
      if (document.visibilityState !== "visible" || pollingRef.current) return;
      pollingRef.current = true;
      try {
        const page = await guestGetGallerySince(eventId, sinceCursorRef.current);
        const rows = Array.isArray(page) ? page : page.uploads || [];
        if (!Array.isArray(page) && page.next_since) {
          sinceCursorRef.current = page.next_since;
        }
        if (!mountedRef.current) return;
        const fresh = rows
          .filter((row) => row.kind !== "video" && !seenIdsRef.current.has(row.id))
          .sort((a, b) => a.id - b.id);
        if (fresh.length) {
          for (const row of fresh) seenIdsRef.current.add(row.id);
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

  // Poll new guestbook messages via since increments; queue as cards.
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

  // I-7 idle prefetch of the next photo's large after the current displays.
  useEffect(() => {
    if (!current || current.kind !== "upload" || !imageLoaded) return undefined;
    const list = uploadsRef.current;
    if (!list.length) return undefined;
    const currentId =
      currentRef.current?.kind === "upload"
        ? currentRef.current.upload.id
        : null;
    const idx = list.findIndex((item) => item.id === currentId);
    const next = list.length > 1 ? list[(idx + 1) % list.length] : null;
    if (!next) return undefined;
    const url = screenImageUrl(next);
    if (!url) return undefined;
    let cancelled = false;
    let idleId = null;
    let timerId = null;
    const preload = () => {
      if (cancelled) return;
      const img = new Image();
      img.src = url;
    };
    if (typeof window !== "undefined" && window.requestIdleCallback) {
      idleId = window.requestIdleCallback(preload, { timeout: 1200 });
    } else {
      timerId = setTimeout(preload, 150);
    }
    return () => {
      cancelled = true;
      if (idleId && window.cancelIdleCallback) window.cancelIdleCallback(idleId);
      if (timerId) clearTimeout(timerId);
    };
  }, [current, imageLoaded]);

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

  const goBack = useCallback(() => {
    navigate(`/e/${encodeURIComponent(eventId)}`);
  }, [eventId, navigate]);

  if (loadState === "loading") {
    return (
      <div className="screen-page screen-state">
        <div className="spinner" aria-hidden="true" />
        <p>正在点亮大屏…</p>
      </div>
    );
  }

  const share = guestShareInfo(eventId, info?.guest_urls);

  if (loadState === "locked") {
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
          <div className="waiting-qrs single">
            <div className="qrcard large">
              <QrCode value={share.value} size={240} label={`${share.label}解锁二维码`} />
              <p>扫码解锁 · {share.label}</p>
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-small" onClick={goBack}>
            返回活动页
          </button>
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

  const hasSlide = Boolean(current);
  const currentUpload =
    current && current.kind === "upload" ? current.upload : null;
  const uploader = currentUpload ? currentUpload.uploader_label || "guest" : "";
  const photoUrl = currentUpload ? screenImageUrl(currentUpload) : null;

  const handleStageTouchStart = (event) => {
    if (event.touches.length !== 1) return;
    const touch = event.touches[0];
    swipeRef.current = { x: touch.clientX, y: touch.clientY, time: Date.now() };
    setDragX(0);
  };
  const handleStageTouchMove = (event) => {
    if (!swipeRef.current || event.touches.length !== 1) return;
    const touch = event.touches[0];
    const dx = touch.clientX - swipeRef.current.x;
    const dy = touch.clientY - swipeRef.current.y;
    if (Math.abs(dx) > Math.abs(dy)) {
      event.preventDefault();
      setDragX(dx);
    }
  };
  const handleStageTouchEnd = (event) => {
    if (!swipeRef.current) return;
    const touch = event.changedTouches && event.changedTouches[0];
    const start = swipeRef.current;
    swipeRef.current = null;
    setDragX(0);
    if (!touch) return;
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    const elapsed = Math.max(1, Date.now() - start.time);
    const fast = elapsed < 300 && Math.abs(dx) > 20;
    const passed = Math.abs(dx) > SWIPE_THRESHOLD || fast;
    if (passed && Math.abs(dx) > Math.abs(dy)) {
      if (dx < 0) advance();
      else step(-1);
    }
  };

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
      {hasSlide ? (
        <div className={`screen-progress ${uiHidden ? "hidden" : ""}`} aria-hidden="true">
          <i style={{ width: `${Math.round(progress * 100)}%` }} />
        </div>
      ) : null}
      <div
        className="screen-stage"
        onTouchStart={handleStageTouchStart}
        onTouchMove={handleStageTouchMove}
        onTouchEnd={handleStageTouchEnd}
        onTouchCancel={() => {
          swipeRef.current = null;
          setDragX(0);
        }}
      >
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
            ) : screenImageUrl(previous.upload) ? (
              <img
                className="screen-media"
                src={screenImageUrl(previous.upload)}
                alt=""
              />
            ) : null}
          </div>
        ) : null}
        {hasSlide ? (
          <div
            className={`screen-slide current dir-${direction} ${
              current.kind === "message" ? "message-slide" : ""
            }`}
            key={`cur-${current.seq}`}
            style={{
              transform: dragX ? `translateX(${dragX}px)` : undefined,
              transition: dragX ? "none" : "transform 180ms ease",
            }}
          >
            {current.kind === "message" ? (
              <MessageCard message={current.message} />
            ) : photoUrl ? (
              <>
                <img
                  key={`photo-${currentUpload.id}-${current.seq}`}
                  className={`screen-media kb ${imageLoaded ? "loaded" : ""}`}
                  src={photoUrl}
                  alt=""
                  onLoad={() => {
                    if (currentRef.current?.seq === current.seq) {
                      setLoadedSeq(current.seq);
                    }
                  }}
                  onError={() => {
                    if (currentRef.current?.seq === current.seq) {
                      setTimeout(() => {
                        if (mountedRef.current) advanceRef.current?.();
                      }, 1200);
                    }
                  }}
                />
                {!imageLoaded ? (
                  <div className="screen-loading">
                    <span className="spinner" aria-hidden="true" />
                    照片加载中…
                  </div>
                ) : null}
              </>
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
          <p className="waiting-sub">扫码上传照片，一起点亮今晚的大屏</p>
          <div className="waiting-qrs single">
            <div className="qrcard large">
              <QrCode value={share.value} size={240} label={`${share.label}扫码上传二维码`} />
              <p>扫码上传 · {share.label}</p>
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-small" onClick={goBack}>
            返回活动页
          </button>
        </div>
      ) : (
        <div className={`screen-top ${uiHidden ? "hidden" : ""}`}>
          <div className="screen-title">
            <div className="t">
              {info?.name}
              <small>AFTERGLOW · 扫码一起上墙</small>
            </div>
          </div>
          <div className="screen-qrs single">
            <div className="qrcard">
              <QrCode value={share.value} size={190} label={`${share.label}扫码上传二维码`} />
              <p>{share.label} · 扫码上传</p>
            </div>
          </div>
        </div>
      )}

      {hasSlide && current.isNew && showNewTag ? (
        <div className={`newtag ${showNewTag ? "show" : ""}`}>
          {current.kind === "message" ? "新留言上墙" : "新照片上墙"}
        </div>
      ) : null}

      {!playing && hasSlide ? (
        <div className={`screen-paused-badge ${uiHidden ? "hidden" : ""}`}>已暂停</div>
      ) : null}

      {offline ? (
        <div className="screen-offline" role="status">
          连接中断，正在自动重连…
        </div>
      ) : null}

      {hasSlide ? (
        <div className="screen-bottom">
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
          <div
            className={`screen-controls ${uiHidden ? "hidden" : ""}`}
            onClick={(event) => event.stopPropagation()}
          >
          <button
            type="button"
            className="ctl"
            onClick={goBack}
            aria-label="返回活动页"
          >
            <IconPrev width="16" height="16" />
            返回
          </button>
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
        </div>
      ) : null}
    </div>
  );
}
