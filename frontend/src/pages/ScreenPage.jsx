import { useCallback, useEffect, useRef, useState } from "react";
import {
  guestGetAllGallery,
  guestGetAllMessages,
  guestGetEvent,
  guestGetGallerySince,
  guestGetMessagesSince,
} from "../api.js";
import Brand from "../components/Brand.jsx";
import DanmakuLayer from "../components/DanmakuLayer.jsx";
import QrCode from "../components/QrCode.jsx";
import ThemeMusicPlayer from "../components/ThemeMusicPlayer.jsx";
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
  IconHeart,
  IconNext,
  IconPause,
  IconPlay,
  IconPrev,
  IconRetry,
} from "../icons.jsx";
import { LanguageSwitcher, useI18n } from "../i18n/index.jsx";
import { applyTheme } from "../themes.js";
import {
  RECONCILE_MS,
  nextReconcileDelay,
  reconcileGallery,
} from "../reconcile.js";

const PHOTO_MS = 6000;
const SWIPE_THRESHOLD = 48;
const MESSAGE_POLL_MS = 3000;
const MESSAGE_RECONCILE_MS = 21000;
const MESSAGE_BACKOFF_MAX_MS = 30000;

function sortUploads(rows) {
  return [...rows].sort(
    (a, b) =>
      Number(Boolean(b.featured)) - Number(Boolean(a.featured)) ||
      b.id - a.id
  );
}

function slideKey(descriptor) {
  if (!descriptor) return null;
  return `u-${descriptor.upload.id}`;
}

export default function ScreenPage({ eventId }) {
  const { locale, t } = useI18n();
  const { navigate } = useRouter();
  const [info, setInfo] = useState(null);
  const [loadState, setLoadState] = useState("loading");
  const [loadError, setLoadError] = useState("");
  const [uploads, setUploads] = useState([]);
  const [messages, setMessages] = useState([]);
  const [danmakuOn, setDanmakuOn] = useState(true);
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
  const currentRef = useRef(null);
  const priorityRef = useRef([]);
  const seenIdsRef = useRef(new Set());
  const sinceCursorRef = useRef("1970-01-01T00:00:00Z|0");
  const maxMessageIdRef = useRef(0);
  const lastUploadIdRef = useRef(null);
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
    applyTheme(info?.theme || "afterglow");
  }, [info?.theme]);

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
    slideLoadedRef.current = true;
    setImageLoaded(true);
    const duration = PHOTO_MS;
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
      const lastId = lastUploadIdRef.current;
      const index =
        lastId == null ? -1 : list.findIndex((item) => item.id === lastId);
      const nextUpload =
        index === -1 ? list[0] : list[(index + 1) % list.length];
      next = { kind: "upload", upload: nextUpload };
    }
    lastUploadIdRef.current = next.upload.id;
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
    } else if (slideLoadedRef.current) {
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
      uploadsRef.current = sorted;
      setUploads(sorted);
      setMessages(sortedMessages);
      maxMessageIdRef.current = sortedMessages.reduce(
        (max, row) => Math.max(max, row.id),
        0
      );
      priorityRef.current = [];
      lastUploadIdRef.current = null;
      setPrevious(null);
      if (sorted.length) {
        lastUploadIdRef.current = sorted[0].id;
        showSlide({ kind: "upload", upload: sorted[0] }, false);
      } else {
        currentRef.current = null;
        setCurrent(null);
      }
      setLoadState("ready");
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "not_found") setLoadState("not_found");
      else {
        setLoadError(errorMessage(t, err));
        setLoadState("error");
      }
    }
  }, [eventId, showSlide, t]);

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

  // Low-frequency full-gallery reconcile: the incremental poll only appends,
  // so host-deleted photos would otherwise stay in the rotation forever. It
  // also refreshes like/featured and advances the slide when the photo being
  // shown was deleted (never leaving a black stage). Arrivals that happen
  // while the request is in flight are outside the snapshot and are kept.
  useEffect(() => {
    if (loadState !== "ready") return undefined;
    let cancelled = false;
    let timer = null;
    let failures = 0;
    let inflight = false;

    const schedule = (ms) => {
      if (cancelled) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(run, ms);
    };

    const run = async () => {
      timer = null;
      if (cancelled || inflight) return;
      if (document.visibilityState !== "visible") {
        schedule(RECONCILE_MS);
        return;
      }
      inflight = true;
      const snapshot = new Set(uploadsRef.current.map((row) => row.id));
      try {
        const page = await guestGetAllGallery(eventId);
        if (cancelled || !mountedRef.current) return;
        const rows = (Array.isArray(page) ? page : page.uploads || []).filter(
          (row) => row.kind !== "video"
        );
        const result = reconcileGallery(uploadsRef.current, rows, snapshot);
        if (result.removedIds.length || result.updated) {
          uploadsRef.current = sortUploads(result.uploads);
          setUploads(uploadsRef.current);
        }
        if (result.removedIds.length) {
          const removed = new Set(result.removedIds);
          priorityRef.current = priorityRef.current.filter(
            (descriptor) => !removed.has(descriptor.upload.id)
          );
          for (const id of removed) seenIdsRef.current.delete(id);
          const shown =
            currentRef.current && currentRef.current.kind === "upload"
              ? currentRef.current.upload
              : null;
          if (shown && removed.has(shown.id)) {
            advanceRef.current?.();
          }
        }
        const currentUpload =
          currentRef.current && currentRef.current.kind === "upload"
            ? currentRef.current.upload
            : null;
        if (currentUpload) {
          const refreshed = uploadsRef.current.find(
            (row) => row.id === currentUpload.id
          );
          if (
            refreshed &&
            (refreshed.like_count !== currentUpload.like_count ||
              refreshed.featured !== currentUpload.featured)
          ) {
            const nextCurrent = { ...currentRef.current, upload: refreshed };
            currentRef.current = nextCurrent;
            setCurrent(nextCurrent);
          }
        }
        failures = 0;
      } catch {
        failures += 1;
      } finally {
        inflight = false;
        if (!cancelled) schedule(nextReconcileDelay(failures));
      }
    };

    schedule(RECONCILE_MS);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [loadState, eventId]);

  // Poll guestbook messages: incremental since cursor every 3s, full active
  // list reconciliation every 21s (bounded deletion latency), self-scheduled
  // with exponential backoff on failures (cap 30s; online resumes now).
  useEffect(() => {
    if (loadState !== "ready") return undefined;
    let cancelled = false;
    let timer = null;
    let failures = 0;
    let lastReconcile = Date.now();
    let onlineKick = false;

    function schedule(ms) {
      if (cancelled) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(pollMessages, ms);
    }

    async function pollMessages() {
      timer = null;
      if (cancelled) return;
      if (document.visibilityState !== "visible" || messagesPollingRef.current) {
        if (!messagesPollingRef.current) schedule(MESSAGE_POLL_MS);
        return;
      }
      messagesPollingRef.current = true;
      let failed = false;
      try {
        const since = maxMessageIdRef.current;
        const reconcileDue = Date.now() - lastReconcile >= MESSAGE_RECONCILE_MS;
        const [freshResult, activeResult] = await Promise.allSettled([
          guestGetMessagesSince(eventId, since),
          reconcileDue ? guestGetAllMessages(eventId) : Promise.resolve(null),
        ]);
        if (!mountedRef.current) return;
        const freshRows =
          freshResult.status === "fulfilled" ? freshResult.value : null;
        const activeRows =
          activeResult.status === "fulfilled" ? activeResult.value : null;
        if (freshResult.status === "rejected") failed = true;
        if (reconcileDue) {
          if (activeResult.status === "fulfilled") lastReconcile = Date.now();
          else failed = true;
        }
        if (Array.isArray(activeRows)) {
          const merged = new Map();
          for (const row of activeRows) merged.set(row.id, row);
          for (const row of freshRows || []) {
            if (row && row.id != null) merged.set(row.id, row);
          }
          const sorted = [...merged.values()].sort((a, b) => b.id - a.id);
          maxMessageIdRef.current = Math.max(
            maxMessageIdRef.current,
            ...sorted.map((row) => row.id)
          );
          setMessages(sorted);
        } else if (Array.isArray(freshRows) && freshRows.length) {
          setMessages((previous) => {
            const merged = new Map(previous.map((row) => [row.id, row]));
            for (const row of freshRows) {
              if (row && row.id != null) merged.set(row.id, row);
            }
            return [...merged.values()].sort((a, b) => b.id - a.id);
          });
          maxMessageIdRef.current = Math.max(
            maxMessageIdRef.current,
            ...freshRows
              .map((row) => row.id)
              .filter((id) => typeof id === "number")
          );
        }
        setOffline(failed);
      } catch {
        failed = true;
        if (mountedRef.current) setOffline(true);
      } finally {
        messagesPollingRef.current = false;
        if (!cancelled && mountedRef.current) {
          if (onlineKick) {
            onlineKick = false;
            failures = 0;
            schedule(0);
          } else if (failed) {
            failures += 1;
            schedule(
              Math.min(MESSAGE_POLL_MS * 2 ** failures, MESSAGE_BACKOFF_MAX_MS)
            );
          } else {
            failures = 0;
            schedule(MESSAGE_POLL_MS);
          }
        }
      }
    }

    function onOnline() {
      failures = 0;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (messagesPollingRef.current) {
        onlineKick = true;
        return;
      }
      schedule(0);
    }

    schedule(MESSAGE_POLL_MS);
    window.addEventListener("online", onOnline);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      window.removeEventListener("online", onOnline);
    };
  }, [loadState, eventId]);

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
        <p>{t("screen.loading")}</p>
      </div>
    );
  }

  const share = guestShareInfo(eventId, info?.guest_urls);
  const shareLabel = t(share.labelKey);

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
            {t("screen.lockedBadge")}
          </span>
          <h1>{info?.name || t("common.untitledEvent")}</h1>
          <p className="waiting-big serif">{t("screen.unlockTitle")}</p>
          <div className="waiting-qrs single">
            <div className="qrcard large">
              <QrCode value={share.value} size={240} label={t("screen.unlockQrLabel", { label: shareLabel })} />
              <p>{t("screen.scanUnlock", { label: shareLabel })}</p>
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-small" onClick={goBack}>
            {t("common.backToEvent")}
          </button>
          <LanguageSwitcher className="screen-lang" />
        </div>
      </div>
    );
  }

  if (loadState === "not_found") {
    return (
      <div className="screen-page screen-state">
        <Brand tag={t("app.screenTag")} />
        <div className="state-card">
          <h1>{t("screen.notFoundTitle")}</h1>
          <p className="pd">{t("screen.notFoundBody")}</p>
          <button type="button" className="btn btn-ghost" onClick={() => navigate("/")}>
            {t("common.backHome")}
          </button>
          <LanguageSwitcher className="screen-lang" />
        </div>
      </div>
    );
  }

  if (loadState === "error") {
    return (
      <div className="screen-page screen-state">
        <Brand tag={t("app.screenTag")} />
        <div className="state-card">
          <h1>{t("screen.connectErrorTitle")}</h1>
          <p className="pd">{loadError || t("screen.connectErrorFallback")}</p>
          <button type="button" className="btn btn-main" onClick={loadScreen}>
            <IconRetry width="16" height="16" />
            {t("common.retry")}
          </button>
          <LanguageSwitcher className="screen-lang" />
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
      aria-label={t("screen.ariaLabel")}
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
            className="screen-slide prev"
            key={`prev-${slideKey(previous)}`}
          >
            {screenImageUrl(previous.upload) ? (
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
            className={`screen-slide current dir-${direction}`}
            key={`cur-${current.seq}`}
            style={{
              transform: dragX ? `translateX(${dragX}px)` : undefined,
              transition: dragX ? "none" : "transform 180ms ease",
            }}
          >
            {photoUrl ? (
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
                    {t("screen.photoLoading")}
                  </div>
                ) : null}
              </>
            ) : (
              <div className="screen-missing">{t("lightbox.failedTitle")}</div>
            )}
          </div>
        ) : null}
      </div>

      <div className="screen-shade" aria-hidden="true" />
      <DanmakuLayer
        messages={messages}
        paused={!playing}
        enabled={danmakuOn}
        variant="screen"
      />

      {!hasSlide ? (
        <div className="waiting-center">
          <div className="waiting-brand">
            追忆 <em>Afterglow</em>
          </div>
          <span className="live">
            <i />
            {t("screen.waitingBadge")}
          </span>
          <h1>{info?.name}</h1>
          <p className="waiting-big serif">{t("screen.waitingTitle")}</p>
          <p className="waiting-sub">{t("screen.waitingSub")}</p>
          <div className="waiting-qrs single">
            <div className="qrcard large">
              <QrCode value={share.value} size={240} label={t("screen.uploadQrLabel", { label: shareLabel })} />
              <p>{t("screen.scanUpload", { label: shareLabel })}</p>
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-small" onClick={goBack}>
            {t("common.backToEvent")}
          </button>
          <LanguageSwitcher className="screen-lang" />
        </div>
      ) : (
        <div className={`screen-top ${uiHidden ? "hidden" : ""}`}>
          <div className="screen-title">
            <div className="t">
              {info?.name}
              <small>{t("screen.subtitle")}</small>
            </div>
          </div>
          <div className="screen-qrs single">
            <div className="qrcard">
              <QrCode value={share.value} size={190} label={t("screen.uploadQrLabel", { label: shareLabel })} />
              <p>{t("screen.qrCaption", { label: shareLabel })}</p>
            </div>
          </div>
        </div>
      )}

      {hasSlide && current.isNew && showNewTag ? (
        <div className={`newtag ${showNewTag ? "show" : ""}`}>
          {t("screen.newPhoto")}
        </div>
      ) : null}

      {!playing && hasSlide ? (
        <div className={`screen-paused-badge ${uiHidden ? "hidden" : ""}`}>{t("screen.pausedBadge")}</div>
      ) : null}

      {offline ? (
        <div className="screen-offline" role="status">
          {t("screen.offline")}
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
                <span>{t("common.uploadedAt", { time: formatShortTime(displayTime(currentUpload), true, locale) })}</span>
              </div>
              <span className="screen-likes" aria-label={t("guest.likeCountAria", { count: currentUpload.like_count || 0 })}>
                <IconHeart filled={Boolean(currentUpload.like_count)} width="15" height="15" />
                {currentUpload.like_count || 0}
              </span>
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
            aria-label={t("common.backToEvent")}
          >
            <IconPrev width="16" height="16" />
            {t("screen.back")}
          </button>
          <button
            type="button"
            className="ctl"
            onClick={() => setPlaying((value) => !value)}
            aria-label={playing ? t("screen.pauseSlideshow") : t("screen.resumeSlideshow")}
          >
            {playing ? <IconPause width="16" height="16" /> : <IconPlay width="16" height="16" />}
            {playing ? t("screen.pause") : t("screen.resume")}
          </button>
          <button type="button" className="ctl" onClick={() => step(-1)} aria-label={t("screen.prev")}>
            <IconPrev width="16" height="16" />
            {t("screen.prev")}
          </button>
          <button type="button" className="ctl" onClick={advance} aria-label={t("screen.next")}>
            <IconNext width="16" height="16" />
            {t("screen.next")}
          </button>
          <button
            type="button"
            className={`ctl ${danmakuOn ? "on" : ""}`}
            aria-pressed={danmakuOn}
            onClick={() => setDanmakuOn((value) => !value)}
          >
            {danmakuOn ? t("screen.danmakuOn") : t("screen.danmakuOff")}
          </button>
          {info?.bgm_enabled !== false ? (
            <ThemeMusicPlayer eventId={eventId} className="ctl" />
          ) : null}
          <button
            type="button"
            className="ctl"
            onClick={() => setUiHidden(true)}
            aria-label={t("screen.hideUi")}
          >
            <IconEyeOff width="16" height="16" />
            {t("screen.hideUi")}
          </button>
          <button
            type="button"
            className="ctl"
            onClick={toggleFullscreen}
            aria-label={isFullscreen ? t("lightbox.exitFullscreen") : t("lightbox.fullscreen")}
          >
            <IconExpand width="16" height="16" />
            {isFullscreen ? t("lightbox.exitFullscreen") : t("lightbox.fullscreen")}
          </button>
          <LanguageSwitcher />
          <span className="screen-hint">{t("screen.hint")}</span>
          </div>
        </div>
      ) : null}
    </div>
  );
}
