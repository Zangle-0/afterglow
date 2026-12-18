import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  guestGetAllGallery,
  guestGetAllMessages,
  guestGetEvent,
  guestGetGallerySince,
  guestGetMessagesSince,
  guestPostMessage,
  guestUnlock,
  healthz,
} from "../api.js";
import Brand from "../components/Brand.jsx";
import DanmakuLayer from "../components/DanmakuLayer.jsx";
import HealthBanner from "../components/HealthBanner.jsx";
import Lightbox from "../components/Lightbox.jsx";
import UploadPanel from "../components/UploadPanel.jsx";
import { IconImage, IconLink, IconLock, IconPlay, IconRetry, IconScreen, IconShield, IconVideo } from "../icons.jsx";
import { useRouter, Link } from "../router.jsx";
import { useToast } from "../components/Toast.jsx";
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
  return (
    <div className="gate">
      <div className="gate-card">
        <div className="gate-icon">
          <IconLock width="26" height="26" />
        </div>
        <h1>{info.name}</h1>
        <p className="pd">这是一场口令保护的活动，输入口令后即可上传和浏览照片墙。</p>
        <form onSubmit={onSubmit} className="gate-form">
          <label htmlFor="passcode">活动口令</label>
          <input
            id="passcode"
            type="password"
            value={passcode}
            onChange={(event) => setPasscode(event.target.value)}
            placeholder="请输入主持人分享的口令"
            autoComplete="current-password"
            autoFocus
            maxLength={64}
          />
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button type="submit" className="btn btn-main" disabled={unlocking}>
            {unlocking ? "验证中…" : "进入活动"}
          </button>
        </form>
      </div>
    </div>
  );
}

export default function GuestPage({ eventId }) {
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
  const maxIdRef = useRef(0);
  const sinceCursorRef = useRef("1970-01-01T00:00:00Z|0");
  const ownPendingIdsRef = useRef(new Set());
  const maxMessageIdRef = useRef(0);
  const pollingRef = useRef(false);
  const messagesPollingRef = useRef(false);
  const flashTimersRef = useRef(new Map());
  const pendingNewRef = useRef([]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const timer of flashTimersRef.current.values()) clearTimeout(timer);
      flashTimersRef.current.clear();
    };
  }, []);

  const loadGallery = useCallback(
    async (uploader = "all") => {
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
        });
        const rows = Array.isArray(page) ? page : page.uploads || [];
        if (!mountedRef.current) return;
        if (!Array.isArray(page) && page.next_since) {
          sinceCursorRef.current = page.next_since;
        }
        const sorted = [...rows].sort((a, b) => b.id - a.id);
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
          setGalleryError("活动可能已更换口令，请刷新页面重新解锁。");
        } else {
          setGalleryError(errorMessage(err));
        }
        setGalleryState("error");
      }
    },
    [eventId]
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
      setMessageError(errorMessage(err));
      setMessagesState("ready");
    }
  }, [eventId]);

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
        setLoadError(errorMessage(err));
        setLoadState("error");
      }
    }
  }, [eventId, loadGallery, loadMessages]);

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
        return [...additions, ...previous].sort((a, b) => b.id - a.id);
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
      setMessageError("留言不能为空");
      return;
    }
    if (raw.replace(/[\u0000-\u001f\u007f]/g, "").trim().length > 500) {
      setMessageError("留言不能超过 500 字");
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
      showToast("留言已上墙");
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.code === "event_closed") {
        setMessageError("活动已结束");
        refreshInfoQuietly();
      } else if (err && err.code === "rate_limited") {
        setMessageError(errorMessage(err));
      } else {
        setMessageError(errorMessage(err));
      }
    } finally {
      if (mountedRef.current) setPostingMessage(false);
    }
  };

  const handleUnlock = async (event) => {
    event.preventDefault();
    if (!passcode.trim()) {
      setUnlockError("请输入活动口令");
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
      if (err && err.status === 404) setUnlockError("活动不存在");
      else setUnlockError(errorMessage(err));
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

  const handleCopyShareLink = async () => {
    try {
      const activityUrl = `${window.location.origin}/e/${encodeURIComponent(eventId)}`;
      await copyText(activityUrl);
      showToast(
        info && info.requires_passcode
          ? "活动链接已复制（口令请单独告知朋友）"
          : "活动链接已复制，发给朋友一起上墙吧"
      );
    } catch {
      showToast("复制失败，请手动复制地址栏链接");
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
      if (a.featured !== b.featured) return a.featured ? -1 : 1;
      const ta = new Date(a.createdAt).getTime() || 0;
      const tb = new Date(b.createdAt).getTime() || 0;
      if (tb !== ta) return tb - ta;
      return (b.orderId || 0) - (a.orderId || 0);
    });
  }, [filtered, messages, filterType, onlyFeatured, filterUploader, pendingUploads, gallery]);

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
          <p>正在打开活动…</p>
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
          <h1>活动不存在</h1>
          <p className="pd">这个活动链接可能已失效，请向主持人确认二维码或链接。</p>
          <button type="button" className="btn btn-ghost" onClick={() => navigate("/")}>
            返回首页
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
          <h1>暂时无法打开活动</h1>
          <p className="pd">{loadError}</p>
          <button type="button" className="btn btn-main" onClick={loadEvent}>
            <IconRetry width="16" height="16" />
            重试
          </button>
        </div>
      </div>
    );
  }

  if (!unlocked) {
    return (
      <div className="guest-page gate-page">
        <header className="guest-nav">
          <Brand tag="宾客入口" />
          <div className="guest-nav-actions">
            <span className="lock-hint">
              <IconLock width="14" height="14" />
              口令保护
            </span>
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
        <Link to={`/e/${eventId}`} className="brand-link" aria-label="追忆 Afterglow 活动首页">
          <Brand />
        </Link>
        <div className="guest-nav-actions">
          <button type="button" className="btn btn-ghost btn-small" onClick={handleCopyShareLink}>
            <IconLink width="15" height="15" />
            复制链接
          </button>
          <Link to={`/e/${eventId}/screen`} className="btn btn-ghost btn-small">
            <IconScreen width="15" height="15" />
            大屏轮播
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
                ? "活动已结束 · 仍可浏览"
                : !info.upload_open
                  ? "上传已截止 · 画廊仍可浏览"
                  : liveWarning
                    ? "实时更新暂时中断 · 正在重连…"
                    : "正在上墙 · 新照片实时出现"}
            </span>
            <button
              type="button"
              className={`danmaku-toggle ${danmakuOn ? "on" : ""}`}
              aria-pressed={danmakuOn}
              onClick={() => setDanmakuOn((value) => !value)}
            >
              {danmakuOn ? "弹幕 开" : "弹幕 关"}
            </button>
          </div>
          <h1>{info.name}</h1>
          <p className="sub">
            {info.archived
              ? "活动已归档，照片与留言仍可继续浏览"
              : info.upload_open
                ? "现场的照片和视频都在这里，上传后立刻上墙"
                : "感谢参与，今晚的照片和视频都在这里"}
          </p>
          <div className="hero-cta">
            {writable ? (
              <button type="button" className="btn btn-main" onClick={() => scrollToId("upload")}>
                上传我的照片
              </button>
            ) : null}
            <Link to={`/e/${eventId}/screen`} className="btn btn-ghost">
              看大屏轮播
            </Link>
          </div>
          <div className="hero-stats">
            <div>
              <b>{eventStats.photos}</b>
              <span>照片</span>
            </div>
            <div>
              <b>{eventStats.videos}</b>
              <span>视频</span>
            </div>
            <div>
              <b>{eventStats.uploaders}</b>
              <span>位朋友已上传</span>
            </div>
            {info.message_count ? (
              <div>
                <b>{info.message_count}</b>
                <span>条留言</span>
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
              <h2>活动画廊</h2>
              <p className="lead">
                每张照片与大屏同步上墙，留言也在这里直接上墙；点击可看大图或播放视频预览。
                {info.strip_metadata !== false
                  ? "我们已在发布前剥离 GPS 与设备元数据。"
                  : "照片按上传原样发布。"}
              </p>
            </div>
            <span className="secure-chip">
              <IconShield width="14" height="14" />
              {info.strip_metadata !== false ? "隐私默认剥离" : "照片按原样发布"}
            </span>
          </div>

          {!info.archived ? (
            <form className={`message-composer ${writable ? "" : "readonly"}`} onSubmit={handlePostMessage}>
              <div className="composer-head">
                <h3>留言墙</h3>
                <span className="muted small-note">直接上墙 · 主持人事后可整理</span>
              </div>
              {writable ? (
                <div className="composer-identity">
                  <span>以「{nickname.trim() || "guest"}」留言</span>
                  <button type="button" className="mini-link" onClick={focusNickname}>
                    修改
                  </button>
                </div>
              ) : null}
              <div className="composer-row">
                {!writable ? (
                  <div className="field composer-nick">
                    <label htmlFor="message-nickname">你的昵称（照片和留言都用它）</label>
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
                  <label htmlFor="message-body">写一句留言</label>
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
                    placeholder={writable ? "想对大家说的话…（1–500 字）" : "上传已截止，留言暂不可发送"}
                  />
                </div>
                <button
                  type="submit"
                  className="btn btn-main composer-send"
                  disabled={postingMessage || !writable}
                >
                  {postingMessage ? "发送中…" : "发送留言"}
                </button>
              </div>
              {messageError ? (
                <p className="form-error" role="alert">{messageError}</p>
              ) : null}
            </form>
          ) : (
            <div className="event-ended-notice" role="status">
              活动已结束 · 留言入口已关闭，照片与留言仍可浏览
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
                全部
              </button>
              <button
                type="button"
                className={`chip ${filterType === "photo" ? "on" : ""}`}
                onClick={() => {
                  setFilterType("photo");
                  setLightboxIndex(null);
                }}
              >
                照片
              </button>
              <button
                type="button"
                className={`chip ${filterType === "video" ? "on" : ""}`}
                onClick={() => {
                  setFilterType("video");
                  setLightboxIndex(null);
                }}
              >
                视频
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
                只看精选
              </button>
            </div>
            {uploaders.length ? (
              <>
                <span className="filters-sep" aria-hidden="true" />
                <div className="filter-row uploader-row">
                  <span className="who">按朋友看：</span>
                  <button
                    type="button"
                    className={`chip ${filterUploader === "all" ? "on" : ""}`}
                    onClick={() => selectUploader("all")}
                  >
                    所有人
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
                <label htmlFor="uploader-search">搜索上传者</label>
                <input
                  id="uploader-search"
                  type="search"
                  value={uploaderSearch}
                  onChange={(event) => setUploaderSearch(event.target.value)}
                  placeholder="输入昵称筛选…"
                />
              </div>
            ) : null}
          </div>

          {galleryState === "loading" ? (
            <div className="gallery-loading" role="status">
              <div className="spinner" aria-hidden="true" />
              <p>正在加载画廊…</p>
            </div>
          ) : galleryState === "error" ? (
            <div className="state-box">
              <p>{galleryError || "画廊加载失败"}</p>
              <button
                type="button"
                className="btn btn-main btn-small"
                onClick={() => loadGallery(filterUploader)}
              >
                <IconRetry width="15" height="15" />
                重新加载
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
                          <img src={entry.previewUrl} alt="上传处理中" />
                        ) : (
                          <div className="card-placeholder">
                            <IconImage width="30" height="30" />
                          </div>
                        )}
                        <span className="pending-status">
                          {entry.failed ? "处理失败" : "上传处理中…"}
                        </span>
                        {entry.failed ? (
                          <button
                            type="button"
                            className="pending-close"
                            aria-label="关闭失败占位"
                            onClick={() => dismissPendingUpload(pendingUpload.id)}
                          >
                            关闭
                          </button>
                        ) : null}
                      </div>
                      <div className="meta">
                        <span className="by">{pendingUpload.uploader_label || "guest"}</span>
                        <span className="tm">{entry.failed ? "可重新上传" : "就绪后自动上墙"}</span>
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
                          {formatShortTime(message.created_at, true)}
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
                    aria-label={`查看 ${uploader} 的${isVideo ? "视频" : "照片"}`}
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
                          alt={`${uploader} 上传的${isVideo ? "视频封面" : isLive ? "实况照片" : "照片"}`}
                          loading="lazy"
                        />
                      ) : (
                        <div className="card-placeholder">
                          {isVideo ? <IconVideo width="30" height="30" /> : <IconImage width="30" height="30" />}
                        </div>
                      )}
                      {upload.featured ? (
                        <span className="badge featured-badge">精选</span>
                      ) : null}
                      {isLive ? (
                        <span className="badge live-badge">实况</span>
                      ) : null}
                      {showRecent ? (
                        <span className={`badge new-badge ${upload.featured ? "with-featured" : ""}`}>
                          刚刚上墙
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
                      <span className="tm">{formatShortTime(displayTime(upload), true)}</span>
                    </div>
                  </article>
                );
              })}
            </div>
          ) : gallery.length || messages.length ? (
            <div className="empty-gallery">
              <p>这个筛选下还没有内容。</p>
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
                查看全部
              </button>
            </div>
          ) : (
            <div className="empty-gallery">
              <div className="empty-icon">
                <IconImage width="30" height="30" />
              </div>
              <h3>第一张照片还在路上</h3>
              <p>
                {writable
                  ? "选几张现场的照片或视频，处理完成后会立刻出现在这里。"
                  : "本次活动还没有可展示的照片，感谢参与。"}
              </p>
              {writable ? (
                <button type="button" className="btn btn-main btn-small" onClick={() => scrollToId("upload")}>
                  <IconLink width="15" height="15" />
                  去上传第一张
                </button>
              ) : null}
            </div>
          )}
        </section>
      </main>

      <footer className="guest-foot">
        <div className="fzh">追 忆 · A F T E R G L O W</div>
        <p>
          {info.strip_metadata !== false
            ? "自托管 · 照片发布前自动剥离 GPS 与设备元数据 · 原文件仅主持人可下载"
            : "自托管 · 照片按原样发布 · 原文件仅主持人可下载"}
        </p>
      </footer>

      {pendingNew.length ? (
        <button
          type="button"
          className="new-photo-float"
          onClick={flushPending}
        >
          有新照片 · {pendingNew.length} 张 · 回到顶部查看
        </button>
      ) : null}

      <Lightbox
        uploads={filtered}
        index={lightboxIndex}
        stripMetadata={info.strip_metadata !== false}
        onIndexChange={setLightboxIndex}
        onClose={() => setLightboxIndex(null)}
      />
    </div>
  );
}
