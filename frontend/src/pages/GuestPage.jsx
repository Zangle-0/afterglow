import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  guestGetAllGallery,
  guestGetEvent,
  guestGetGallerySince,
  guestUnlock,
  healthz,
} from "../api.js";
import Brand from "../components/Brand.jsx";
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
  const [heroBgUrl, setHeroBgUrl] = useState(null);
  const [liveWarning, setLiveWarning] = useState(false);
  const [filterType, setFilterType] = useState("all");
  const [filterUploader, setFilterUploader] = useState("all");
  const [uploaderSearch, setUploaderSearch] = useState("");
  const [lightboxIndex, setLightboxIndex] = useState(null);
  const [health, setHealth] = useState(null);
  const [pendingLocateId, setPendingLocateId] = useState(null);

  const mountedRef = useRef(true);
  const maxIdRef = useRef(0);
  const pollingRef = useRef(false);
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
        const rows = await guestGetAllGallery(eventId, {
          uploader: uploader === "all" ? undefined : uploader,
        });
        if (!mountedRef.current) return;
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
          const heroUpload =
            sorted.find(
              (item) => item.kind !== "video" && mediaFor(item, "medium")
            ) ||
            sorted.find((item) => mediaFor(item, "poster")) ||
            null;
          setHeroBgUrl(
            heroUpload
              ? mediaFor(heroUpload, "medium") || mediaFor(heroUpload, "poster")
              : null
          );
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
      } else {
        setGalleryState("idle");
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
  }, [eventId, loadGallery]);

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
      const since = maxIdRef.current;
      const rows = await guestGetGallerySince(
        eventId,
        since,
        filterUploader === "all" ? undefined : filterUploader
      );
      if (!mountedRef.current) return;
      if (rows.length) {
        const sortedNew = [...rows].sort((a, b) => b.id - a.id);
        maxIdRef.current = Math.max(
          maxIdRef.current,
          ...sortedNew.map((row) => row.id)
        );
        // v1.2 merge rule: insert in place only when the guest is near the
        // top; while scrolled down keep their reading position and offer a
        // floating "有新照片" button.
        if (typeof window === "undefined" || window.scrollY <= 120) {
          appendGalleryRows(sortedNew);
        } else {
          addPendingRows(sortedNew);
        }
      }
      setLiveWarning(false);
    } catch {
      if (mountedRef.current) setLiveWarning(true);
    } finally {
      pollingRef.current = false;
    }
  }, [eventId, filterUploader, appendGalleryRows, addPendingRows]);

  const unlocked = Boolean(info && (info.unlocked || !info.requires_passcode));

  useEffect(() => {
    if (!unlocked || galleryState !== "ready") return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") pollNew();
    }, 3000);
    return () => clearInterval(timer);
  }, [unlocked, galleryState, pollNew]);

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
    } catch (err) {
      if (!mountedRef.current) return;
      if (err && err.status === 404) setUnlockError("活动不存在");
      else setUnlockError(errorMessage(err));
    } finally {
      if (mountedRef.current) setUnlocking(false);
    }
  };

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
      gallery.filter(
        (upload) => filterType === "all" || upload.kind === filterType
      ),
    [gallery, filterType]
  );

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

      <header className={`hero ${heroBgUrl ? "" : "no-bg"}`}>
        {heroBgUrl ? (
          <div
            className="hero-bg"
            style={{ backgroundImage: `url("${heroBgUrl}")` }}
            aria-hidden="true"
          />
        ) : (
          <div className="hero-watermark" aria-hidden="true">
            <span>追忆</span>
            <em>Afterglow</em>
          </div>
        )}
        <div className="hero-in">
          <span className={`live ${liveWarning ? "warning" : ""}`}>
            <i />
            {!info.upload_open
              ? "上传已截止 · 画廊仍可浏览"
              : liveWarning
                ? "实时更新暂时中断 · 正在重连…"
                : "正在上墙 · 新照片实时出现"}
          </span>
          <h1>{info.name}</h1>
          <p className="sub">
            {info.upload_open
              ? "现场的照片和视频都在这里，上传后立刻上墙"
              : "感谢参与，今晚的照片和视频都在这里"}
          </p>
          <div className="hero-cta">
            <button type="button" className="btn btn-main" onClick={() => scrollToId("upload")}>
              上传我的照片
            </button>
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
          </div>
        </div>
      </header>

      <main className="wrap guest-content">
        <HealthBanner health={health} />
        <UploadPanel
          eventId={eventId}
          uploadOpen={info.upload_open}
          onUploaded={() => {
            if (galleryState === "ready") pollNew();
          }}
          onViewMine={(label, uploadId) => {
            setFilterType("all");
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
                每张照片与大屏同步上墙，点击可看大图或播放视频预览。
                我们已在发布前剥离 GPS 与设备元数据。
              </p>
            </div>
            <span className="secure-chip">
              <IconShield width="14" height="14" />
              隐私默认剥离
            </span>
          </div>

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
          ) : filtered.length ? (
            <div className="masonry">
              {filtered.map((upload, index) => {
                const uploader = upload.uploader_label || "guest";
                const isVideo = upload.kind === "video";
                const imageUrl = gridImageUrl(upload);
                const isNew = newIds.has(upload.id);
                const showRecent = isNew || isRecentUpload(upload);
                return (
                  <article
                    key={upload.id}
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
                          alt={`${uploader} 上传的${isVideo ? "视频封面" : "照片"}`}
                          loading="lazy"
                        />
                      ) : (
                        <div className="card-placeholder">
                          {isVideo ? <IconVideo width="30" height="30" /> : <IconImage width="30" height="30" />}
                        </div>
                      )}
                      {showRecent ? <span className="badge new-badge">刚刚上墙</span> : null}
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
          ) : gallery.length ? (
            <div className="empty-gallery">
              <p>这个筛选下还没有内容。</p>
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => {
                  setFilterType("all");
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
                {info.upload_open
                  ? "选几张现场的照片或视频，处理完成后会立刻出现在这里。"
                  : "本次活动还没有可展示的照片，感谢参与。"}
              </p>
              {info.upload_open ? (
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
        <p>自托管 · 照片发布前自动剥离 GPS 与设备元数据 · 原文件仅主持人可下载</p>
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
        onIndexChange={setLightboxIndex}
        onClose={() => setLightboxIndex(null)}
      />
    </div>
  );
}
