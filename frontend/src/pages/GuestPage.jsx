import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  guestGetAllGallery,
  guestGetEvent,
  guestGetGallerySince,
  guestUnlock,
} from "../api.js";
import Brand from "../components/Brand.jsx";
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
  const [liveWarning, setLiveWarning] = useState(false);
  const [filterType, setFilterType] = useState("all");
  const [filterUploader, setFilterUploader] = useState("all");
  const [uploaderSearch, setUploaderSearch] = useState("");
  const [lightboxIndex, setLightboxIndex] = useState(null);

  const mountedRef = useRef(true);
  const maxIdRef = useRef(0);
  const pollingRef = useRef(false);
  const flashTimersRef = useRef(new Map());

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const timer of flashTimersRef.current.values()) clearTimeout(timer);
      flashTimersRef.current.clear();
    };
  }, []);

  const loadGallery = useCallback(async () => {
    setGalleryState("loading");
    setGalleryError("");
    try {
      const rows = await guestGetAllGallery(eventId);
      if (!mountedRef.current) return;
      const sorted = [...rows].sort((a, b) => b.id - a.id);
      maxIdRef.current = sorted.reduce((max, row) => Math.max(max, row.id), 0);
      setGallery(sorted);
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
        loadGallery();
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

  const refreshInfoQuietly = useCallback(async () => {
    try {
      const data = await guestGetEvent(eventId);
      if (mountedRef.current) setInfo(data);
    } catch {
      // Keep the last known state; polling/banner will recover.
    }
  }, [eventId]);

  const pollNew = useCallback(async () => {
    if (pollingRef.current) return;
    pollingRef.current = true;
    try {
      const since = maxIdRef.current;
      const rows = await guestGetGallerySince(eventId, since);
      if (!mountedRef.current) return;
      if (rows.length) {
        const sortedNew = [...rows].sort((a, b) => b.id - a.id);
        const highest = sortedNew.reduce((max, row) => Math.max(max, row.id), since);
        maxIdRef.current = highest;
        setGallery((previous) => {
          const known = new Set(previous.map((row) => row.id));
          const additions = sortedNew.filter((row) => !known.has(row.id));
          if (!additions.length) return previous;
          return [...additions, ...previous].sort((a, b) => b.id - a.id);
        });
        setNewIds((previous) => {
          const next = new Set(previous);
          sortedNew.forEach((row) => next.add(row.id));
          return next;
        });
        for (const row of sortedNew) {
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
      }
      setLiveWarning(false);
    } catch {
      if (mountedRef.current) setLiveWarning(true);
    } finally {
      pollingRef.current = false;
    }
  }, [eventId]);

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
      loadGallery();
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
      await copyText(window.location.href);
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
    const counts = new Map();
    for (const upload of gallery) {
      const name = upload.uploader_label || "guest";
      counts.set(name, (counts.get(name) || 0) + 1);
    }
    if (filterUploader !== "all" && !counts.has(filterUploader)) {
      counts.set(filterUploader, 0);
    }
    return Array.from(counts.entries()).sort(
      (a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "zh-CN")
    );
  }, [gallery, filterUploader]);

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
        if (filterType !== "all" && upload.kind !== filterType) return false;
        if (
          filterUploader !== "all" &&
          (upload.uploader_label || "guest") !== filterUploader
        ) {
          return false;
        }
        return true;
      }),
    [gallery, filterType, filterUploader]
  );

  useEffect(() => {
    if (lightboxIndex !== null && lightboxIndex >= filtered.length) {
      setLightboxIndex(null);
    }
  }, [filtered.length, lightboxIndex]);

  const photoCount = gallery.filter((item) => item.kind !== "video").length;
  const videoCount = gallery.filter((item) => item.kind === "video").length;
  const uploaderCount = new Set(gallery.map((item) => item.uploader_label || "guest")).size;
  const heroUpload =
    gallery.find((item) => item.kind === "photo" && mediaFor(item, "medium")) ||
    gallery.find((item) => mediaFor(item, "poster")) ||
    null;
  const heroBg = heroUpload
    ? mediaFor(heroUpload, "medium") || mediaFor(heroUpload, "poster")
    : null;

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

      <header className="hero">
        <div
          className="hero-bg"
          style={heroBg ? { backgroundImage: `url("${heroBg}")` } : undefined}
          aria-hidden="true"
        />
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
            {info.requires_passcode ? " · 本活动已解锁" : ""}
          </p>
          <div className="hero-cta">
            <button type="button" className="btn btn-main" onClick={() => scrollToId("upload")}>
              上传我的照片
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => scrollToId("gallery")}>
              浏览画廊
            </button>
            <Link to={`/e/${eventId}/screen`} className="btn btn-ghost">
              看大屏轮播
            </Link>
          </div>
          <div className="hero-stats">
            <div>
              <b>{photoCount}</b>
              <span>照片</span>
            </div>
            <div>
              <b>{videoCount}</b>
              <span>视频</span>
            </div>
            <div>
              <b>{uploaderCount}</b>
              <span>位朋友已上传</span>
            </div>
          </div>
        </div>
      </header>

      <main className="wrap guest-content">
        <UploadPanel
          eventId={eventId}
          uploadOpen={info.upload_open}
          onUploaded={() => {
            if (galleryState === "ready") pollNew();
          }}
          onViewMine={(label) => {
            setFilterType("all");
            setFilterUploader(label);
            setUploaderSearch("");
            setLightboxIndex(null);
            scrollToId("gallery");
            if (galleryState === "ready") pollNew();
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
              <div className="filter-row uploader-row">
                <span className="who">按朋友看：</span>
                <button
                  type="button"
                  className={`chip ${filterUploader === "all" ? "on" : ""}`}
                  onClick={() => {
                    setFilterUploader("all");
                    setLightboxIndex(null);
                  }}
                >
                  所有人
                </button>
                {chipUploaders.map(([name]) => (
                  <button
                    type="button"
                    key={name}
                    className={`chip ${filterUploader === name ? "on" : ""}`}
                    onClick={() => {
                      setFilterUploader(name);
                      setLightboxIndex(null);
                    }}
                  >
                    {name}
                  </button>
                ))}
              </div>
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
              <button type="button" className="btn btn-main btn-small" onClick={loadGallery}>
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
                return (
                  <article
                    key={upload.id}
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
                      {isNew ? <span className="badge new-badge">刚刚上墙</span> : null}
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
                  setFilterUploader("all");
                  setUploaderSearch("");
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

      <Lightbox
        uploads={filtered}
        index={lightboxIndex}
        onIndexChange={setLightboxIndex}
        onClose={() => setLightboxIndex(null)}
      />
    </div>
  );
}
