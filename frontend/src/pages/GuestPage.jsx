import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  guestGetAllGallery,
  guestGetAllMessages,
  guestGetEvent,
  guestGetGallerySince,
  guestGetMessagesSince,
  guestPostMessage,
  guestToggleLike,
  guestUnlock,
  healthz,
} from "../api.js";
import Brand from "../components/Brand.jsx";
import DanmakuLayer from "../components/DanmakuLayer.jsx";
import HealthBanner from "../components/HealthBanner.jsx";
import Lightbox from "../components/Lightbox.jsx";
import ThemeMusicPlayer from "../components/ThemeMusicPlayer.jsx";
import UploadPanel from "../components/UploadPanel.jsx";
import { LanguageSwitcher, useI18n } from "../i18n/index.jsx";
import { IconHeart, IconImage, IconLink, IconLock, IconPlay, IconRetry, IconScreen, IconShield, IconVideo } from "../icons.jsx";
import { useRouter, Link } from "../router.jsx";
import { useToast } from "../components/Toast.jsx";
import { applyTheme } from "../themes.js";
import {
  RECONCILE_MS,
  nextReconcileDelay,
  reconcileGallery,
} from "../reconcile.js";
import {
  aspectRatio,
  avatarColor,
  copyText,
  displayTime,
  errorMessage,
  formatDuration,
  formatShortTime,
  gridImageSrcSet,
  gridImageUrl,
  initials,
  isRecentUpload,
  mediaFor,
} from "../utils.js";

function scrollToId(id) {
  const target = document.getElementById(id);
  if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
}

function GuestGate({ info, passcode, setPasscode, onSubmit, unlocking, error }) {
  const { t } = useI18n();
  return (
    <div className="gate">
      <div className="gate-card">
        <div className="gate-icon">
          <IconLock width="26" height="26" />
        </div>
        <h1>{info.name}</h1>
        <p className="pd">{t("guest.gateBody")}</p>
        <form onSubmit={onSubmit} className="gate-form">
          <label htmlFor="passcode">{t("guest.passcodeLabel")}</label>
          <input
            id="passcode"
            type="password"
            value={passcode}
            onChange={(event) => setPasscode(event.target.value)}
            placeholder={t("guest.passcodePlaceholder")}
            autoComplete="current-password"
            autoFocus
            maxLength={64}
          />
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button type="submit" className="btn btn-main" disabled={unlocking}>
            {unlocking ? t("guest.verifying") : t("guest.enterEvent")}
          </button>
        </form>
      </div>
    </div>
  );
}

export default function GuestPage({ eventId }) {
  const { locale, t } = useI18n();
  const showToast = useToast();
  const { navigate } = useRouter();
  const [info, setInfo] = useState(null);
  const [loadState, setLoadState] = useState("loading");
  const [loadError, setLoadError] = useState("");
  const [passcode, setPasscode] = useState("");
  const [unlocking, setUnlocking] = useState(false);
  const [unlockError, setUnlockError] = useState("");
  const [gallery, setGallery] = useState([]);
  const [galleryState, setGalleryState] = useState("idle");
  const [galleryError, setGalleryError] = useState("");
  const [newIds, setNewIds] = useState(() => new Set());
  const [pendingNew, setPendingNew] = useState([]);
  const [uploaderCounts, setUploaderCounts] = useState({});
  const [eventStats, setEventStats] = useState({ photos: 0, videos: 0, uploaders: 0 });
  const [heroCurrentUrl, setHeroCurrentUrl] = useState(null);
  const [heroPreviousUrl, setHeroPreviousUrl] = useState(null);
  const [heroInView, setHeroInView] = useState(true);
  const [pageVisible, setPageVisible] = useState(
    () => typeof document === "undefined" || document.visibilityState !== "hidden"
  );
  const [reducedMotion, setReducedMotion] = useState(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });
  const heroRef = useRef(null);
  const heroUrlsRef = useRef([]);
  const heroCurrentRef = useRef(null);
  const [liveWarning, setLiveWarning] = useState(false);
  const [filterType, setFilterType] = useState("all");
  const [sortMode, setSortMode] = useState("new");
  const [filterUploader, setFilterUploader] = useState("all");
  const [uploaderSearch, setUploaderSearch] = useState("");
  const [lightboxIndex, setLightboxIndex] = useState(null);
  const [health, setHealth] = useState(null);
  const [pendingLocateId, setPendingLocateId] = useState(null);
  const [nickname, setNickname] = useState(() => {
    try {
      return window.localStorage.getItem("pa_nickname") || "";
    } catch {
      return "";
    }
  });
  const [onlyFeatured, setOnlyFeatured] = useState(false);
  const [messages, setMessages] = useState([]);
  const [messagesState, setMessagesState] = useState("idle");
  const [danmakuOn, setDanmakuOn] = useState(true);
  const [messageBody, setMessageBody] = useState("");
  const [postingMessage, setPostingMessage] = useState(false);
  const [messageError, setMessageError] = useState("");
  const [justPostedId, setJustPostedId] = useState(null);
  const [pendingUploads, setPendingUploads] = useState([]);

  const mountedRef = useRef(true);
  const sortModeRef = useRef("new");
  const likeBusyRef = useRef(new Set());
  const maxIdRef = useRef(0);
  const sinceCursorRef = useRef("1970-01-01T00:00:00Z|0");
  const ownPendingIdsRef = useRef(new Set());
  const maxMessageIdRef = useRef(0);
  const pollingRef = useRef(false);
  const messagesPollingRef = useRef(false);
  const flashTimersRef = useRef(new Map());
  const pendingNewRef = useRef([]);
  const galleryRef = useRef([]);
  const lightboxIdRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const timer of flashTimersRef.current.values()) clearTimeout(timer);
      flashTimersRef.current.clear();
    };
  }, []);

  useEffect(() => {
    applyTheme(info?.theme || "afterglow");
  }, [info?.theme]);

  useEffect(() => {
    sortModeRef.current = sortMode;
  }, [sortMode]);

  const loadGallery = useCallback(
    async (uploader = "all", sort = "new") => {
      setGalleryState("loading");
      setGalleryError("");
      pendingNewRef.current = [];
      setPendingNew([]);
      for (const timer of flashTimersRef.current.values()) clearTimeout(timer);
      flashTimersRef.current.clear();
      setNewIds(new Set());
      try {
        const page = await guestGetAllGallery(eventId, {
          uploader: uploader === "all" ? undefined : uploader,
          sort,
        });
        const rows = Array.isArray(page) ? page : page.uploads || [];
        if (!mountedRef.current) return;
        if (!Array.isArray(page) && page.next_since) {
          sinceCursorRef.current = page.next_since;
        }
        const sorted = [...rows].sort((a, b) =>
          sort === "hot"
            ? (Number(b.like_count) || 0) - (Number(a.like_count) || 0) || b.id - a.id
            : b.id - a.id
        );
        maxIdRef.current = sorted.reduce(
          (max, row) => Math.max(max, row.id),
          maxIdRef.current
        );
        setGallery(sorted);
        if (uploader === "all") {
          const counts = {};
          for (const upload of sorted) {
            const name = upload.uploader_label || "guest";
            counts[name] = (counts[name] || 0) + 1;
          }
          setUploaderCounts(counts);
        } else {
          setUploaderCounts((previous) => {
            const next = { ...previous };
            for (const upload of sorted) {
              const name = upload.uploader_label || "guest";
              if (!(name in next)) next[name] = 0;
            }
            return next;
          });
        }
        setGalleryState("ready");
      } catch (err) {
        if (!mountedRef.current) return;
        if (err && err.status === 404) {
          setGalleryError(t("guest.galleryPasscodeChanged"));
        } else {
          setGalleryError(errorMessage(t, err));
        }
        setGalleryState("error");
      }
    },
    [eventId, t]
  );

  const loadMessages = useCallback(async () => {
    setMessagesState("loading");
    setMessageError("");
    try {
      const rows = await guestGetAllMessages(eventId);
      if (!mountedRef.current) return;
      const sorted = [...rows].sort((a, b) => {
        const ta = new Date(a.created_at).getTime() || 0;
        const tb = new Date(b.created_at).getTime() || 0;
        return tb - ta || b.id - a.id;
      });
      maxMessageIdRef.current = sorted.reduce(
        (max, row) => Math.max(max, row.id),
        maxMessageIdRef.current
      );
      setMessages(sorted);
      setMessagesState("ready");
    } catch (err) {
      if (!mountedRef.current) return;
      setMessageError(errorMessage(t, err));
      setMessagesState("ready");
    }
  }, [eventId, t]);

  const loadEvent = useCallback(async () => {
    setLoadState("loading");
    setLoadError("");
    try {
      const data = await guestGetEvent(eventId);
      if (!mountedRef.current) return;
      setInfo(data);
      setLoadState("ready");
      if (data.unlocked || !data.requires_passcode) {
        loadGallery("all");
        loadMessages();
      } else {
        setGalleryState("idle");
        setMessagesState("idle");
      }
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "not_found") {
        setLoadState("not_found");
      } else {
        setLoadError(errorMessage(t, err));
        setLoadState("error");
      }
    }
  }, [eventId, loadGallery, loadMessages, t]);

  useEffect(() => {
    loadEvent();
  }, [loadEvent]);

  useEffect(() => {
    let cancelled = false;
    healthz()
      .then((data) => {
        if (!cancelled) setHealth(data);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (pendingLocateId == null || galleryState !== "ready") return;
    const target = document.querySelector(
      `[data-upload-id="${pendingLocateId}"]`
    );
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    setNewIds((previous) => {
      if (previous.has(pendingLocateId)) return previous;
      const next = new Set(previous);
      next.add(pendingLocateId);
      return next;
    });
    const timer = setTimeout(() => {
      setNewIds((previous) => {
        if (!previous.has(pendingLocateId)) return previous;
        const next = new Set(previous);
        next.delete(pendingLocateId);
        return next;
      });
    }, 4500);
    flashTimersRef.current.set(pendingLocateId, timer);
    setPendingLocateId(null);
  }, [galleryState, gallery, pendingLocateId]);

  const refreshInfoQuietly = useCallback(async () => {
    try {
      const data = await guestGetEvent(eventId);
      if (mountedRef.current) setInfo(data);
    } catch {
      // Keep the last known state; polling/banner will recover.
    }
  }, [eventId]);

  const flashRows = useCallback((rows) => {
    setNewIds((previous) => {
      const next = new Set(previous);
      rows.forEach((row) => next.add(row.id));
      return next;
    });
    for (const row of rows) {
      const existing = flashTimersRef.current.get(row.id);
      if (existing) clearTimeout(existing);
      const timer = setTimeout(() => {
        if (!mountedRef.current) return;
        setNewIds((previous) => {
          if (!previous.has(row.id)) return previous;
          const next = new Set(previous);
          next.delete(row.id);
          return next;
        });
        flashTimersRef.current.delete(row.id);
      }, 4500);
      flashTimersRef.current.set(row.id, timer);
    }
  }, []);

  const appendGalleryRows = useCallback(
    (rows) => {
      const sortedNew = [...rows].sort((a, b) => b.id - a.id);
      setGallery((previous) => {
        const known = new Set(previous.map((row) => row.id));
        const additions = sortedNew.filter((row) => !known.has(row.id));
        if (!additions.length) return previous;
        return [...additions, ...previous].sort((a, b) =>
          sortModeRef.current === "hot"
            ? (Number(b.like_count) || 0) - (Number(a.like_count) || 0) || b.id - a.id
            : b.id - a.id
        );
      });
      flashRows(sortedNew);
      setUploaderCounts((previous) => {
        const next = { ...previous };
        for (const row of sortedNew) {
          const name = row.uploader_label || "guest";
          next[name] = (next[name] || 0) + 1;
        }
        return next;
      });
    },
    [flashRows]
  );

  const addPendingRows = useCallback((rows) => {
    const merged = new Map(pendingNewRef.current.map((row) => [row.id, row]));
    for (const row of rows) merged.set(row.id, row);
    const list = Array.from(merged.values()).sort((a, b) => b.id - a.id);
    pendingNewRef.current = list;
    setPendingNew(list);
  }, []);

  const flushPending = useCallback(() => {
    const rows = pendingNewRef.current;
    if (!rows.length) return;
    pendingNewRef.current = [];
    setPendingNew([]);
    appendGalleryRows(rows);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [appendGalleryRows]);

  const pollNew = useCallback(async () => {
    if (pollingRef.current) return;
    pollingRef.current = true;
    try {
      const page = await guestGetGallerySince(
        eventId,
        sinceCursorRef.current,
        filterUploader === "all" ? undefined : filterUploader
      );
      const rows = Array.isArray(page) ? page : page.uploads || [];
      if (!Array.isArray(page) && page.next_since) {
        sinceCursorRef.current = page.next_since;
      }
      if (!mountedRef.current) return;
      if (rows.length) {
        const sortedNew = [...rows].sort((a, b) => b.id - a.id);
        maxIdRef.current = Math.max(
          maxIdRef.current,
          ...sortedNew.map((row) => row.id)
        );
        const ownReady = sortedNew.filter((row) =>
          ownPendingIdsRef.current.has(row.id)
        );
        if (ownReady.length) {
          for (const row of ownReady) ownPendingIdsRef.current.delete(row.id);
          const readyIds = new Set(ownReady.map((row) => row.id));
          setPendingUploads((previous) =>
            previous.filter((entry) => !readyIds.has(entry.upload.id))
          );
          appendGalleryRows(ownReady);
        }
        const others = sortedNew.filter(
          (row) => !ownPendingIdsRef.current.has(row.id) && !ownReady.some((own) => own.id === row.id)
        );
        if (others.length) {
          // v1.2 merge rule: insert in place only when the guest is near the
          // top; while scrolled down keep their reading position and offer a
          // floating "有新照片" button.
          if (typeof window === "undefined" || window.scrollY <= 120) {
            appendGalleryRows(others);
          } else {
            addPendingRows(others);
          }
        }
      }
      setLiveWarning(false);
    } catch {
      if (mountedRef.current) setLiveWarning(true);
    } finally {
      pollingRef.current = false;
    }
  }, [eventId, filterUploader, appendGalleryRows, addPendingRows]);

  const pollMessages = useCallback(async () => {
    if (messagesPollingRef.current) return;
    messagesPollingRef.current = true;
    try {
      const since = maxMessageIdRef.current;
      const [freshRows, activeRows] = await Promise.all([
        guestGetMessagesSince(eventId, since),
        guestGetAllMessages(eventId).catch(() => null),
      ]);
      if (!mountedRef.current) return;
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
        setInfo((previous) =>
          previous ? { ...previous, message_count: sorted.length } : previous
        );
      } else if (freshRows && freshRows.length) {
        const sorted = [...freshRows].sort((a, b) => b.id - a.id);
        maxMessageIdRef.current = Math.max(
          maxMessageIdRef.current,
          ...sorted.map((row) => row.id)
        );
        setMessages((previous) => {
          const known = new Set(previous.map((row) => row.id));
          const additions = sorted.filter((row) => !known.has(row.id));
          if (!additions.length) return previous;
          return [...additions, ...previous];
        });
        setInfo((previous) =>
          previous
            ? {
                ...previous,
                message_count: (previous.message_count || 0) + sorted.length,
              }
            : previous
        );
      }
    } catch {
      // Keep the current timeline; the next poll retries.
    } finally {
      messagesPollingRef.current = false;
    }
  }, [eventId]);

  const unlocked = Boolean(info && (info.unlocked || !info.requires_passcode));
  const writable = Boolean(info && info.upload_open && !info.archived);

  useEffect(() => {
    if (!unlocked || galleryState !== "ready") return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") pollNew();
    }, 3000);
    return () => clearInterval(timer);
  }, [unlocked, galleryState, pollNew]);

  useEffect(() => {
    if (!unlocked || messagesState !== "ready") return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") pollMessages();
    }, 3000);
    return () => clearInterval(timer);
  }, [unlocked, messagesState, pollMessages]);

  // Keep uploaded-photo nickname and guestbook nickname in sync.
  const updateNickname = useCallback((value) => {
    setNickname(value);
    try {
      window.localStorage.setItem("pa_nickname", value.trim());
    } catch {
      // Ignore blocked storage.
    }
  }, []);

  const handlePostMessage = async (event) => {
    event.preventDefault();
    const raw = messageBody;
    if (!raw.trim()) {
      setMessageError(t("guest.messageEmpty"));
      return;
    }
    if (raw.replace(/[\u0000-\u001f\u007f]/g, "").trim().length > 500) {
      setMessageError(t("guest.messageTooLong"));
      return;
    }
    setPostingMessage(true);
    setMessageError("");
    try {
      const created = await guestPostMessage(eventId, {
        nickname,
        body: raw,
      });
      if (!mountedRef.current) return;
      const createdTs = new Date(created.created_at).getTime() || 0;
      maxMessageIdRef.current = Math.max(maxMessageIdRef.current, created.id);
      setMessages((previous) => {
        const known = new Set(previous.map((row) => row.id));
        if (known.has(created.id)) return previous;
        return [created, ...previous].sort((a, b) => {
          const ta = new Date(a.created_at).getTime() || 0;
          const tb = new Date(b.created_at).getTime() || 0;
          return tb - ta || b.id - a.id;
        });
      });
      setJustPostedId(created.id);
      setTimeout(() => {
        if (mountedRef.current) {
          setJustPostedId((current) => (current === created.id ? null : current));
        }
      }, 4500);
      setMessageBody("");
      setInfo((previous) =>
        previous
          ? { ...previous, message_count: (previous.message_count || 0) + 1 }
          : previous
      );
      showToast(t("guest.messagePosted"));
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "event_closed") {
        setMessageError(t("guest.eventEnded"));
        refreshInfoQuietly();
      } else if (err && err.code === "rate_limited") {
        setMessageError(errorMessage(t, err));
      } else {
        setMessageError(errorMessage(t, err));
      }
    } finally {
      if (mountedRef.current) setPostingMessage(false);
    }
  };

  const handleUnlock = async (event) => {
    event.preventDefault();
    if (!passcode.trim()) {
      setUnlockError(t("guest.passcodeRequired"));
      return;
    }
    setUnlocking(true);
    setUnlockError("");
    try {
      await guestUnlock(eventId, passcode);
      const data = await guestGetEvent(eventId);
      if (!mountedRef.current) return;
      setInfo(data);
      setPasscode("");
      loadGallery("all");
      loadMessages();
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.status === 404) setUnlockError(t("guest.eventNotFound"));
      else setUnlockError(errorMessage(t, err));
    } finally {
      if (mountedRef.current) setUnlocking(false);
    }
  };

  const focusNickname = useCallback(() => {
    scrollToId("upload");
    window.setTimeout(() => {
      const input = document.getElementById("nickname");
      if (input) input.focus();
    }, 200);
  }, []);

  const handleUploadStarted = useCallback((upload, { previewUrl } = {}) => {
    if (!upload || upload.id == null) return;
    ownPendingIdsRef.current.add(upload.id);
    setPendingUploads((previous) => {
      if (previous.some((entry) => entry.upload.id === upload.id)) return previous;
      return [
        ...previous,
        { upload, previewUrl: previewUrl || null, failed: false },
      ];
    });
  }, []);

  const handleUploadFailed = useCallback((uploadId) => {
    setPendingUploads((previous) =>
      previous.map((entry) =>
        entry.upload.id === uploadId ? { ...entry, failed: true } : entry
      )
    );
  }, []);

  const dismissPendingUpload = useCallback((uploadId) => {
    ownPendingIdsRef.current.delete(uploadId);
    setPendingUploads((previous) =>
      previous.filter((entry) => entry.upload.id !== uploadId)
    );
  }, []);

  const patchGalleryUpload = useCallback((uploadId, patch) => {
    setGallery((previous) =>
      previous.map((row) => (row.id === uploadId ? { ...row, ...patch } : row))
    );
  }, []);

  const handleLike = useCallback(
    async (upload) => {
      if (!upload || likeBusyRef.current.has(upload.id)) return;
      likeBusyRef.current.add(upload.id);
      const previousLiked = Boolean(upload.liked);
      const previousCount = Number(upload.like_count) || 0;
      patchGalleryUpload(upload.id, {
        liked: !previousLiked,
        like_count: Math.max(0, previousCount + (previousLiked ? -1 : 1)),
      });
      try {
        const result = await guestToggleLike(eventId, upload.id);
        if (!mountedRef.current) return;
        patchGalleryUpload(upload.id, {
          liked: Boolean(result.liked),
          like_count: Number(result.like_count) || 0,
        });
      } catch (err) {
        if (!mountedRef.current) return;
        patchGalleryUpload(upload.id, {
          liked: previousLiked,
          like_count: previousCount,
        });
        showToast(errorMessage(t, err));
      } finally {
        likeBusyRef.current.delete(upload.id);
      }
    },
    [eventId, patchGalleryUpload, showToast, t]
  );

  const handleCopyShareLink = async () => {
    try {
      const activityUrl = `${window.location.origin}/e/${encodeURIComponent(eventId)}`;
      await copyText(activityUrl);
      showToast(
        info && info.requires_passcode
          ? t("guest.linkCopiedPasscode")
          : t("guest.linkCopied")
      );
    } catch {
      showToast(t("guest.copyFailed"));
    }
  };

  const uploaders = useMemo(() => {
    const counts = { ...uploaderCounts };
    if (filterUploader !== "all" && !(filterUploader in counts)) {
      counts[filterUploader] = 0;
    }
    return Object.entries(counts).sort(
      (a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "zh-CN")
    );
  }, [uploaderCounts, filterUploader]);

  const chipUploaders = useMemo(() => {
    const query = uploaderSearch.trim().toLowerCase();
    return uploaders.filter(([name]) => {
      if (filterUploader === name) return true;
      return !query || name.toLowerCase().includes(query);
    });
  }, [uploaders, uploaderSearch, filterUploader]);

  const filtered = useMemo(
    () =>
      gallery.filter((upload) => {
        const typeMatch =
          filterType === "all" ||
          (filterType === "photo" &&
            (upload.kind === "photo" || upload.kind === "live")) ||
          upload.kind === filterType;
        return typeMatch && (!onlyFeatured || upload.featured);
      }),
    [gallery, filterType, onlyFeatured]
  );

  useEffect(() => {
    galleryRef.current = gallery;
  }, [gallery]);

  useEffect(() => {
    lightboxIdRef.current =
      lightboxIndex != null && filtered[lightboxIndex]
        ? filtered[lightboxIndex].id
        : null;
  }, [filtered, lightboxIndex]);

  // Low-frequency full-gallery reconcile (mirrors the screen's message
  // reconcile): deletions never arrive through the incremental cursor, so a
  // full fetch every RECONCILE_MS removes host-deleted rows. Failures keep the
  // current gallery and back off; the since cursor is left untouched.
  useEffect(() => {
    if (!unlocked || galleryState !== "ready") return undefined;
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
      // Snapshot at request time: rows that arrive while this request is in
      // flight are newer than the response and must never be removed.
      const snapshot = new Set([
        ...galleryRef.current.map((row) => row.id),
        ...pendingNewRef.current.map((row) => row.id),
      ]);
      try {
        const page = await guestGetAllGallery(eventId, {
          uploader: filterUploader === "all" ? undefined : filterUploader,
          sort: sortModeRef.current === "hot" ? "hot" : undefined,
        });
        if (cancelled || !mountedRef.current) return;
        const rows = Array.isArray(page) ? page : page.uploads || [];
        const serverIds = new Set(rows.map((row) => row.id));
        const removedRows = galleryRef.current.filter(
          (row) => snapshot.has(row.id) && !serverIds.has(row.id)
        );
        const result = reconcileGallery(galleryRef.current, rows, snapshot);
        if (result.removedIds.length || result.updated) {
          galleryRef.current = result.uploads;
          setGallery(result.uploads);
        }
        if (removedRows.length) {
          const removed = new Set(removedRows.map((row) => row.id));
          setUploaderCounts((previous) => {
            const next = { ...previous };
            for (const row of removedRows) {
              const name = row.uploader_label || "guest";
              if (name in next) next[name] = Math.max(0, next[name] - 1);
            }
            return next;
          });
          if (
            lightboxIdRef.current != null &&
            removed.has(lightboxIdRef.current)
          ) {
            setLightboxIndex(null);
          }
        }
        const keptPending = pendingNewRef.current.filter(
          (row) => !(snapshot.has(row.id) && !serverIds.has(row.id))
        );
        if (keptPending.length !== pendingNewRef.current.length) {
          pendingNewRef.current = keptPending;
          setPendingNew(keptPending);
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
  }, [unlocked, galleryState, eventId, filterUploader]);

  const heroPhotos = useMemo(() => {
    const merged = new Map();
    for (const row of gallery) merged.set(row.id, row);
    for (const row of pendingNew) {
      if (!merged.has(row.id)) merged.set(row.id, row);
    }
    return [...merged.values()]
      .filter((row) => row.kind !== "video")
      .map((row) => ({
        id: row.id,
        featured: Boolean(row.featured),
        url: mediaFor(row, "medium"),
      }))
      .filter((row) => Boolean(row.url))
      .sort(
        (a, b) => Number(b.featured) - Number(a.featured) || b.id - a.id
      );
  }, [gallery, pendingNew]);

  const heroUrls = useMemo(
    () => heroPhotos.map((photo) => photo.url),
    [heroPhotos]
  );

  useEffect(() => {
    heroUrlsRef.current = heroUrls;
    if (!heroUrls.length) {
      heroCurrentRef.current = null;
      setHeroCurrentUrl(null);
      setHeroPreviousUrl(null);
      return;
    }
    const existing = heroCurrentRef.current;
    if (!existing || !heroUrls.includes(existing)) {
      heroCurrentRef.current = heroUrls[0];
      setHeroCurrentUrl(heroUrls[0]);
      setHeroPreviousUrl(null);
    }
  }, [heroUrls]);

  useEffect(() => {
    if (!heroCurrentUrl) return undefined;
    const timer = setTimeout(() => setHeroPreviousUrl(null), 1000);
    return () => clearTimeout(timer);
  }, [heroCurrentUrl]);

  useEffect(() => {
    if (!heroRef.current || typeof IntersectionObserver === "undefined") {
      return undefined;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        setHeroInView(Boolean(entry && entry.isIntersecting));
      },
      { threshold: 0.02 }
    );
    observer.observe(heroRef.current);
    return () => observer.disconnect();
  }, [loadState, unlocked]);

  useEffect(() => {
    const onVisibility = () => {
      setPageVisible(document.visibilityState !== "hidden");
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = (event) => setReducedMotion(event.matches);
    if (media.addEventListener) media.addEventListener("change", onChange);
    else if (media.addListener) media.addListener(onChange);
    return () => {
      if (media.removeEventListener) media.removeEventListener("change", onChange);
      else if (media.removeListener) media.removeListener(onChange);
    };
  }, []);

  useEffect(() => {
    if (
      !heroCurrentUrl ||
      heroUrls.length <= 1 ||
      !heroInView ||
      !pageVisible ||
      reducedMotion
    ) {
      return undefined;
    }
    const timer = setInterval(() => {
      if (document.visibilityState === "hidden") return;
      const list = heroUrlsRef.current;
      const current = heroCurrentRef.current;
      if (list.length <= 1) return;
      const index = list.indexOf(current);
      const next = list[(index + 1) % list.length];
      if (next === current) return;
      setHeroPreviousUrl(current);
      heroCurrentRef.current = next;
      setHeroCurrentUrl(next);
    }, 6000);
    return () => clearInterval(timer);
  }, [heroCurrentUrl, heroUrls.length, heroInView, pageVisible, reducedMotion]);

  useEffect(() => {
    if (!heroCurrentUrl || heroUrls.length <= 1) return;
    const index = heroUrls.indexOf(heroCurrentUrl);
    const next = heroUrls[(index + 1) % heroUrls.length];
    if (!next || next === heroCurrentUrl) return;
    const image = new Image();
    image.src = next;
  }, [heroCurrentUrl, heroUrls]);

  const timeline = useMemo(() => {
    const uploadItems = filtered.map((upload, index) => ({
      kind: "upload",
      key: `u-${upload.id}`,
      upload,
      lightboxIndex: index,
      createdAt: upload.created_at,
      orderId: upload.id,
      featured: Boolean(upload.featured),
    }));
    const visiblePending = pendingUploads
      .filter(
        (entry) =>
          !gallery.some((row) => row.id === entry.upload.id) &&
          !(onlyFeatured && !entry.upload.featured) &&
          (filterType === "all" ||
            (filterType === "photo" && entry.upload.kind !== "video") ||
            entry.upload.kind === filterType) &&
          (filterUploader === "all" ||
            (entry.upload.uploader_label || "guest") === filterUploader)
      )
      .map((entry) => ({
        kind: "pending",
        key: `p-${entry.upload.id}`,
        pending: entry,
        createdAt: entry.upload.created_at,
        orderId: entry.upload.id,
        featured: false,
      }));
    const includeMessages = filterType === "all" && !onlyFeatured;
    const messageItems = includeMessages
      ? messages
          .filter(
            (message) =>
              filterUploader === "all" ||
              message.author_label === filterUploader
          )
          .map((message) => ({
            kind: "message",
            key: `m-${message.id}`,
            message,
            createdAt: message.created_at,
            orderId: message.id,
            featured: false,
          }))
      : [];
    return [...uploadItems, ...messageItems, ...visiblePending].sort((a, b) => {
      if (sortMode === "hot" && a.kind === "upload" && b.kind === "upload") {
        const likes =
          (Number(b.upload.like_count) || 0) - (Number(a.upload.like_count) || 0);
        if (likes !== 0) return likes;
        return b.upload.id - a.upload.id;
      }
      if (a.featured !== b.featured) return a.featured ? -1 : 1;
      const ta = new Date(a.createdAt).getTime() || 0;
      const tb = new Date(b.createdAt).getTime() || 0;
      if (tb !== ta) return tb - ta;
      return (b.orderId || 0) - (a.orderId || 0);
    });
  }, [filtered, messages, filterType, onlyFeatured, filterUploader, pendingUploads, gallery, sortMode]);

  const selectUploader = useCallback(
    (name) => {
      setLightboxIndex(null);
      if (name === filterUploader) return;
      setFilterUploader(name);
      loadGallery(name);
    },
    [filterUploader, loadGallery]
  );

  useEffect(() => {
    if (lightboxIndex !== null && lightboxIndex >= filtered.length) {
      setLightboxIndex(null);
    }
  }, [filtered.length, lightboxIndex]);

  useEffect(() => {
    if (filterUploader !== "all" || galleryState !== "ready") return;
    setEventStats({
      photos: gallery.filter((item) => item.kind !== "video").length,
      videos: gallery.filter((item) => item.kind === "video").length,
      uploaders: new Set(gallery.map((item) => item.uploader_label || "guest"))
        .size,
    });
  }, [gallery, filterUploader, galleryState]);

  if (loadState === "loading") {
    return (
      <div className="state-page">
        <div className="state-top">
          <Brand />
        </div>
        <div className="state-card">
          <div className="spinner" aria-hidden="true" />
          <p>{t("guest.loading")}</p>
        </div>
      </div>
    );
  }

  if (loadState === "not_found") {
    return (
      <div className="state-page">
        <div className="state-top">
          <Brand />
        </div>
        <div className="state-card">
          <h1>{t("guest.eventNotFound")}</h1>
          <p className="pd">{t("guest.notFoundBody")}</p>
          <button type="button" className="btn btn-ghost" onClick={() => navigate("/")}>
            {t("common.backHome")}
          </button>
        </div>
      </div>
    );
  }

  if (loadState === "error") {
    return (
      <div className="state-page">
        <div className="state-top">
          <Brand />
        </div>
        <div className="state-card">
          <h1>{t("guest.loadErrorTitle")}</h1>
          <p className="pd">{loadError}</p>
          <button type="button" className="btn btn-main" onClick={loadEvent}>
            <IconRetry width="16" height="16" />
            {t("common.retry")}
          </button>
        </div>
      </div>
    );
  }

  if (!unlocked) {
    return (
      <div className="guest-page gate-page">
        <header className="guest-nav">
          <Brand tag={t("app.guestTag")} />
          <div className="guest-nav-actions">
            <span className="lock-hint">
              <IconLock width="14" height="14" />
              {t("guest.passcodeProtected")}
            </span>
            <LanguageSwitcher />
          </div>
        </header>
        <GuestGate
          info={info}
          passcode={passcode}
          setPasscode={setPasscode}
          onSubmit={handleUnlock}
          unlocking={unlocking}
          error={unlockError}
        />
      </div>
    );
  }

  return (
    <div className="guest-page">
      <header className="guest-nav">
        <Link to={`/e/${eventId}`} className="brand-link" aria-label={t("guest.homeAria")}>
          <Brand />
        </Link>
        <div className="guest-nav-actions">
          <LanguageSwitcher />
          <button type="button" className="btn btn-ghost btn-small" onClick={handleCopyShareLink}>
            <IconLink width="15" height="15" />
            {t("common.copyLink")}
          </button>
          <Link to={`/e/${eventId}/screen`} className="btn btn-ghost btn-small">
            <IconScreen width="15" height="15" />
            {t("app.screenTag")}
          </Link>
        </div>
      </header>

      <header ref={heroRef} className={`hero ${heroCurrentUrl ? "" : "no-bg"}`}>
        {heroCurrentUrl ? (
          <>
            {heroPreviousUrl && heroPreviousUrl !== heroCurrentUrl ? (
              <div
                className="hero-bg hero-bg-prev"
                style={{ backgroundImage: `url("${heroPreviousUrl}")` }}
                aria-hidden="true"
              />
            ) : null}
            <div
              key={heroCurrentUrl}
              className="hero-bg hero-bg-current"
              style={{ backgroundImage: `url("${heroCurrentUrl}")` }}
              aria-hidden="true"
            />
          </>
        ) : (
          <div className="hero-watermark" aria-hidden="true">
            <span>追忆</span>
            <em>Afterglow</em>
          </div>
        )}
        <div className="hero-in">
          <div className="hero-meta-row">
            <span className={`live ${liveWarning ? "warning" : ""}`}>
              <i />
              {info.archived
                ? t("guest.statusArchived")
                : !info.upload_open
                  ? t("guest.statusClosed")
                  : liveWarning
                    ? t("guest.statusReconnect")
                    : t("guest.statusLive")}
            </span>
            <button
              type="button"
              className={`danmaku-toggle ${danmakuOn ? "on" : ""}`}
              aria-pressed={danmakuOn}
              onClick={() => setDanmakuOn((value) => !value)}
            >
              {danmakuOn ? t("screen.danmakuOn") : t("screen.danmakuOff")}
            </button>
            {info.bgm_enabled !== false ? (
              <ThemeMusicPlayer
                eventId={eventId}
                persistKey={`pa_bgm_${eventId}`}
              />
            ) : null}
          </div>
          <h1>{info.name}</h1>
          <p className="sub">
            {info.archived
              ? t("guest.archivedSub")
              : info.upload_open
                ? t("guest.openSub")
                : t("guest.closedSub")}
          </p>
          <div className="hero-cta">
            {writable ? (
              <button type="button" className="btn btn-main" onClick={() => scrollToId("upload")}>
                {t("guest.uploadCta")}
              </button>
            ) : null}
            <Link to={`/e/${eventId}/screen`} className="btn btn-ghost">
              {t("guest.viewScreenCta")}
            </Link>
          </div>
          <div className="hero-stats">
            <div>
              <b>{eventStats.photos}</b>
              <span>{t("guest.statPhotos")}</span>
            </div>
            <div>
              <b>{eventStats.videos}</b>
              <span>{t("guest.statVideos")}</span>
            </div>
            <div>
              <b>{eventStats.uploaders}</b>
              <span>{t("guest.statUploaders")}</span>
            </div>
            {info.message_count ? (
              <div>
                <b>{info.message_count}</b>
                <span>{t("guest.statMessages")}</span>
              </div>
            ) : null}
          </div>
        </div>
        <DanmakuLayer
          messages={messages}
          paused={!heroInView || !pageVisible}
          enabled={danmakuOn}
          variant="hero"
        />
      </header>

      <main className="wrap guest-content">
        <HealthBanner health={health} />
        <UploadPanel
          eventId={eventId}
          uploadOpen={writable}
          stripMetadata={info.strip_metadata !== false}
          nickname={nickname}
          onNicknameChange={updateNickname}
          onUploadStarted={handleUploadStarted}
          onUploadFailed={handleUploadFailed}
          onUploaded={() => {
            // Keep the placeholder id until pollNew sees the active row and
            // replaces the pending card in place (never the floating button).
            if (galleryState === "ready") pollNew();
          }}
          onViewMine={(label, uploadId) => {
            setFilterType("all");
            setOnlyFeatured(false);
            setUploaderSearch("");
            setLightboxIndex(null);
            setFilterUploader(label);
            setPendingLocateId(uploadId || null);
            loadGallery(label);
            scrollToId("gallery");
          }}
          onUploadsClosed={refreshInfoQuietly}
        />

        <section className="gallery-section" id="gallery" aria-busy={galleryState === "loading"}>
          <div className="gallery-head">
            <div>
              <h2>{t("guest.galleryTitle")}</h2>
              <p className="lead">
                {t("guest.galleryLead")}
                {info.strip_metadata !== false
                  ? t("guest.privacyStrippedNote")
                  : t("guest.privacyRawNote")}
              </p>
            </div>
            <span className="secure-chip">
              <IconShield width="14" height="14" />
              {info.strip_metadata !== false ? t("guest.privacyChipStripped") : t("guest.privacyChipRaw")}
            </span>
          </div>

          {!info.archived ? (
            <form className={`message-composer ${writable ? "" : "readonly"}`} onSubmit={handlePostMessage}>
              <div className="composer-head">
                <h3>{t("guest.messageWallTitle")}</h3>
                <span className="muted small-note">{t("guest.messageWallNote")}</span>
              </div>
              {writable ? (
                <div className="composer-identity">
                  <span>{t("guest.composingAs", { name: nickname.trim() || "guest" })}</span>
                  <button type="button" className="mini-link" onClick={focusNickname}>
                    {t("guest.edit")}
                  </button>
                </div>
              ) : null}
              <div className="composer-row">
                {!writable ? (
                  <div className="field composer-nick">
                    <label htmlFor="message-nickname">{t("upload.nicknameLabel")}</label>
                    <input
                      id="message-nickname"
                      type="text"
                      maxLength={40}
                      value={nickname}
                      onChange={(event) => updateNickname(event.target.value)}
                      placeholder="guest"
                      autoComplete="off"
                    />
                  </div>
                ) : null}
                <div className="field composer-body">
                  <label htmlFor="message-body">{t("guest.messageLabel")}</label>
                  <textarea
                    id="message-body"
                    rows={2}
                    maxLength={500}
                    value={messageBody}
                    disabled={!writable}
                    onChange={(event) => {
                      setMessageBody(event.target.value);
                      if (messageError) setMessageError("");
                    }}
                    placeholder={writable ? t("guest.messagePlaceholder") : t("guest.messagePlaceholderClosed")}
                  />
                </div>
                <button
                  type="submit"
                  className="btn btn-main composer-send"
                  disabled={postingMessage || !writable}
                >
                  {postingMessage ? t("guest.sending") : t("guest.send")}
                </button>
              </div>
              {messageError ? (
                <p className="form-error" role="alert">{messageError}</p>
              ) : null}
            </form>
          ) : (
            <div className="event-ended-notice" role="status">
              {t("guest.endedNotice")}
            </div>
          )}

          <div className="filters" id="gallery-filters">
            <div className="filter-row">
              <button
                type="button"
                className={`chip ${filterType === "all" ? "on" : ""}`}
                onClick={() => {
                  setFilterType("all");
                  setLightboxIndex(null);
                }}
              >
                {t("guest.filterAll")}
              </button>
              <button
                type="button"
                className={`chip ${filterType === "photo" ? "on" : ""}`}
                onClick={() => {
                  setFilterType("photo");
                  setLightboxIndex(null);
                }}
              >
                {t("guest.filterPhoto")}
              </button>
              <button
                type="button"
                className={`chip ${filterType === "video" ? "on" : ""}`}
                onClick={() => {
                  setFilterType("video");
                  setLightboxIndex(null);
                }}
              >
                {t("guest.filterVideo")}
              </button>
              <button
                type="button"
                className={`chip ${sortMode === "new" ? "on" : ""}`}
                aria-pressed={sortMode === "new"}
                onClick={() => {
                  if (sortMode === "new") return;
                  setSortMode("new");
                  setLightboxIndex(null);
                  loadGallery(filterUploader, "new");
                }}
              >
                {t("guest.sortNew")}
              </button>
              <button
                type="button"
                className={`chip ${sortMode === "hot" ? "on" : ""}`}
                aria-pressed={sortMode === "hot"}
                onClick={() => {
                  if (sortMode === "hot") return;
                  setSortMode("hot");
                  setLightboxIndex(null);
                  loadGallery(filterUploader, "hot");
                }}
              >
                {t("guest.sortHot")}
              </button>
              <button
                type="button"
                className={`chip featured-chip ${onlyFeatured ? "on" : ""}`}
                aria-pressed={onlyFeatured}
                onClick={() => {
                  setOnlyFeatured((value) => !value);
                  setLightboxIndex(null);
                }}
              >
                {t("guest.filterFeatured")}
              </button>
            </div>
            {uploaders.length ? (
              <>
                <span className="filters-sep" aria-hidden="true" />
                <div className="filter-row uploader-row">
                  <span className="who">{t("guest.byFriend")}</span>
                  <button
                    type="button"
                    className={`chip ${filterUploader === "all" ? "on" : ""}`}
                    onClick={() => selectUploader("all")}
                  >
                    {t("guest.allPeople")}
                  </button>
                  {chipUploaders.map(([name]) => (
                    <button
                      type="button"
                      key={name}
                      className={`chip ${filterUploader === name ? "on" : ""}`}
                      onClick={() => selectUploader(name)}
                    >
                      {name}
                    </button>
                  ))}
                </div>
              </>
            ) : null}
            {uploaders.length > 5 ? (
              <div className="uploader-search">
                <label htmlFor="uploader-search">{t("guest.searchUploader")}</label>
                <input
                  id="uploader-search"
                  type="search"
                  value={uploaderSearch}
                  onChange={(event) => setUploaderSearch(event.target.value)}
                  placeholder={t("guest.searchPlaceholder")}
                />
              </div>
            ) : null}
          </div>

          {galleryState === "loading" ? (
            <div className="gallery-loading" role="status">
              <div className="spinner" aria-hidden="true" />
              <p>{t("guest.loadingGallery")}</p>
            </div>
          ) : galleryState === "error" ? (
            <div className="state-box">
              <p>{galleryError || t("guest.galleryLoadFailed")}</p>
              <button
                type="button"
                className="btn btn-main btn-small"
                onClick={() => loadGallery(filterUploader)}
              >
                <IconRetry width="15" height="15" />
                {t("common.reload")}
              </button>
            </div>
          ) : timeline.length ? (
            <div className="masonry">
              {timeline.map((item) => {
                if (item.kind === "pending") {
                  const entry = item.pending;
                  const pendingUpload = entry.upload;
                  return (
                    <article
                      key={item.key}
                      data-pending-upload-id={pendingUpload.id}
                      className={`card pending-card ${entry.failed ? "failed" : ""}`}
                    >
                      <div className="card-media pending-media">
                        {entry.previewUrl ? (
                          <img src={entry.previewUrl} alt={t("guest.pendingProcessingAlt")} />
                        ) : (
                          <div className="card-placeholder">
                            <IconImage width="30" height="30" />
                          </div>
                        )}
                        <span className="pending-status">
                          {entry.failed ? t("guest.pendingFailed") : t("guest.pendingUploading")}
                        </span>
                        {entry.failed ? (
                          <button
                            type="button"
                            className="pending-close"
                            aria-label={t("guest.closeFailedPlaceholder")}
                            onClick={() => dismissPendingUpload(pendingUpload.id)}
                          >
                            {t("common.close")}
                          </button>
                        ) : null}
                      </div>
                      <div className="meta">
                        <span className="by">{pendingUpload.uploader_label || "guest"}</span>
                        <span className="tm">{entry.failed ? t("guest.canReupload") : t("guest.autoWall")}</span>
                      </div>
                    </article>
                  );
                }
                if (item.kind === "message") {
                  const message = item.message;
                  const author = message.author_label || "guest";
                  return (
                    <article
                      key={item.key}
                      data-message-id={message.id}
                      className={`card msgcard ${justPostedId === message.id ? "newflash" : ""}`}
                    >
                      <p className="q">{message.body}</p>
                      <div className="who2">
                        <span
                          className="ava"
                          style={{ background: avatarColor(author) }}
                        >
                          {initials(author)}
                        </span>
                        <b>{author}</b>
                        <span className="tm">
                          {formatShortTime(message.created_at, true, locale)}
                        </span>
                      </div>
                    </article>
                  );
                }
                const upload = item.upload;
                const index = item.lightboxIndex;
                const uploader = upload.uploader_label || "guest";
                const isVideo = upload.kind === "video";
                const isLive = upload.kind === "live";
                const imageUrl = gridImageUrl(upload);
                const imageSrcSet = gridImageSrcSet(upload);
                const isNew = newIds.has(upload.id);
                const showRecent = isNew || isRecentUpload(upload);
                return (
                  <article
                    key={item.key}
                    data-upload-id={upload.id}
                    className={`card ${isNew ? "newflash" : ""}`}
                    tabIndex={0}
                    role="button"
                    aria-label={
                      isVideo
                        ? t("guest.viewUploaderVideo", { name: uploader })
                        : t("guest.viewUploaderPhoto", { name: uploader })
                    }
                    onClick={() => setLightboxIndex(index)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        setLightboxIndex(index);
                      }
                    }}
                  >
                    <div className="card-media" style={{ aspectRatio: aspectRatio(upload) }}>
                      {imageUrl ? (
                        <img
                          src={imageUrl}
                          srcSet={imageSrcSet || undefined}
                          sizes="(max-width: 640px) 45vw, (max-width: 1000px) 30vw, 280px"
                          alt={
                            isVideo
                              ? t("guest.altVideoPoster", { name: uploader })
                              : isLive
                                ? t("lightbox.altLive", { uploader })
                                : t("lightbox.altPhoto", { uploader })
                          }
                          loading="lazy"
                        />
                      ) : (
                        <div className="card-placeholder">
                          {isVideo ? <IconVideo width="30" height="30" /> : <IconImage width="30" height="30" />}
                        </div>
                      )}
                      {upload.featured ? (
                        <span className="badge featured-badge">{t("guest.featured")}</span>
                      ) : null}
                      {isLive ? (
                        <span className="badge live-badge">{t("guest.live")}</span>
                      ) : null}
                      {showRecent ? (
                        <span className={`badge new-badge ${upload.featured ? "with-featured" : ""}`}>
                          {t("guest.justPosted")}
                        </span>
                      ) : null}
                      {isVideo ? (
                        <>
                          {upload.duration_s ? (
                            <span className="dur">{formatDuration(upload.duration_s)}</span>
                          ) : null}
                          <div className="play">
                            <span>
                              <IconPlay width="20" height="20" />
                            </span>
                          </div>
                        </>
                      ) : null}
                    </div>
                    <div className="meta">
                      <span className="ava" style={{ background: avatarColor(uploader) }}>
                        {initials(uploader)}
                      </span>
                      <span className="by">{uploader}</span>
                      <span className="tm">{formatShortTime(displayTime(upload), true, locale)}</span>
                      <button
                        type="button"
                        className={`card-like ${upload.liked ? "on" : ""}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          handleLike(upload);
                        }}
                        aria-label={
                          upload.liked
                            ? t("guest.unlikeAria")
                            : t("guest.likeAria")
                        }
                        aria-pressed={Boolean(upload.liked)}
                      >
                        <IconHeart filled={Boolean(upload.liked)} width="14" height="14" />
                        <span>{upload.like_count || 0}</span>
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          ) : gallery.length || messages.length ? (
            <div className="empty-gallery">
              <p>{t("guest.emptyFilter")}</p>
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => {
                  setFilterType("all");
                  setOnlyFeatured(false);
                  setUploaderSearch("");
                  if (filterUploader !== "all") selectUploader("all");
                }}
              >
                {t("guest.viewAll")}
              </button>
            </div>
          ) : (
            <div className="empty-gallery">
              <div className="empty-icon">
                <IconImage width="30" height="30" />
              </div>
              <h3>{t("guest.emptyTitle")}</h3>
              <p>
                {writable ? t("guest.emptyOpenBody") : t("guest.emptyClosedBody")}
              </p>
              {writable ? (
                <button type="button" className="btn btn-main btn-small" onClick={() => scrollToId("upload")}>
                  <IconLink width="15" height="15" />
                  {t("guest.uploadFirst")}
                </button>
              ) : null}
            </div>
          )}
        </section>
      </main>

      <footer className="guest-foot">
        <div className="fzh">{t("app.guestFooterBrand")}</div>
        <p>
          {info.strip_metadata !== false
            ? t("guest.privacyFooterStripped")
            : t("guest.privacyFooterRaw")}
        </p>
      </footer>

      {pendingNew.length ? (
        <button
          type="button"
          className="new-photo-float"
          onClick={flushPending}
        >
          {t("guest.newPhotosFloat", { count: pendingNew.length })}
        </button>
      ) : null}

      <Lightbox
        uploads={filtered}
        index={lightboxIndex}
        stripMetadata={info.strip_metadata !== false}
        onIndexChange={setLightboxIndex}
        onClose={() => setLightboxIndex(null)}
        onLike={handleLike}
      />
    </div>
  );
}
