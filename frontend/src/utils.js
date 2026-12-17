export function formatBytes(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes))) return "—";
  const value = Number(bytes);
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function parseDate(value) {
  if (!value) return null;
  // Contract timestamps are UTC ISO strings (created_at ends in Z); taken_at
  // is a raw camera string without timezone, so local parsing is acceptable
  // for display only and never used for auth or ordering.
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDateTime(value) {
  if (!value) return "—";
  const date = parseDate(value);
  if (!date) return String(value).replace("T", " ").slice(0, 16);
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatShortTime(value, withDate = false) {
  if (!value) return "—";
  const date = parseDate(value);
  if (!date) return String(value).replace("T", " ").slice(5, 16);
  const options = withDate
    ? { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }
    : { hour: "2-digit", minute: "2-digit", hour12: false };
  return new Intl.DateTimeFormat("zh-CN", options).format(date);
}

export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return "";
  const total = Math.max(0, Math.round(Number(seconds)));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function initials(name) {
  const text = (name || "?").trim();
  return text ? Array.from(text)[0].toUpperCase() : "?";
}

const AVATAR_COLORS = [
  "#c95f26",
  "#7a6a3f",
  "#a34a6b",
  "#4f6d5a",
  "#b07d2b",
  "#8a5aa0",
  "#3f6d8a",
  "#8a6b42",
];

export const FAILURE_CODE_LABELS = {
  image_decode_failed: "图片解码失败",
  image_processing_failed: "图片处理失败",
  video_transcode_failed: "视频转码失败",
  video_poster_failed: "视频封面生成失败",
  validation_failed: "文件校验未通过",
  storage_unavailable: "存储暂时不可用",
  unknown: "处理失败",
};

export function failureCodeLabel(code) {
  return FAILURE_CODE_LABELS[code] || FAILURE_CODE_LABELS.unknown;
}

export function isRecentUpload(upload, windowMs = 5 * 60 * 1000) {
  if (!upload || !upload.created_at) return false;
  const created = new Date(upload.created_at).getTime();
  if (Number.isNaN(created)) return false;
  return Date.now() - created >= 0 && Date.now() - created <= windowMs;
}

export function avatarColor(name) {
  const text = String(name || "");
  let hash = 0;
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
  }
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

export function mediaFor(upload, kind) {
  return upload && upload.media ? upload.media[kind] || null : null;
}

export function gridImageUrl(upload) {
  if (!upload) return null;
  // Gallery grid: thumb for photos/live, poster_thumb for videos + play badge.
  if (upload.kind === "video") {
    return mediaFor(upload, "poster_thumb") || mediaFor(upload, "poster") || null;
  }
  return mediaFor(upload, "thumb") || mediaFor(upload, "medium") || null;
}

export function gridImageSrcSet(upload) {
  if (!upload) return null;
  if (upload.kind === "video") {
    const thumb = mediaFor(upload, "poster_thumb");
    const poster = mediaFor(upload, "poster");
    if (thumb && poster) return `${thumb} 480w, ${poster} 1280w`;
    return null;
  }
  const thumb = mediaFor(upload, "thumb");
  const medium = mediaFor(upload, "medium");
  if (thumb && medium) return `${thumb} 480w, ${medium} 1280w`;
  return null;
}

export function hostThumbUrl(upload) {
  if (!upload) return null;
  // Host admin list: small thumbnails to keep the list light.
  if (upload.kind === "video") {
    return mediaFor(upload, "poster_thumb") || mediaFor(upload, "poster") || null;
  }
  return mediaFor(upload, "thumb") || mediaFor(upload, "medium") || null;
}

export function lightboxPlaceholderUrl(upload) {
  if (!upload) return null;
  if (upload.kind === "video") {
    return mediaFor(upload, "poster") || mediaFor(upload, "poster_thumb") || null;
  }
  return mediaFor(upload, "medium") || mediaFor(upload, "large") || mediaFor(upload, "thumb") || null;
}

export function lightboxFullUrl(upload) {
  if (!upload) return null;
  if (upload.kind === "video") {
    return mediaFor(upload, "poster") || mediaFor(upload, "poster_thumb") || null;
  }
  return mediaFor(upload, "large") || mediaFor(upload, "medium") || mediaFor(upload, "thumb") || null;
}

export function lightboxImageUrl(upload) {
  return lightboxPlaceholderUrl(upload);
}

export function screenImageUrl(upload) {
  if (!upload) return null;
  return mediaFor(upload, "large") || mediaFor(upload, "medium") || mediaFor(upload, "thumb") || null;
}

export function guestShareInfo(eventId, guestUrls, origin = window.location.origin) {
  const base = (origin || "").replace(/\/+$/, "");
  const value = `${base}/e/${encodeURIComponent(eventId)}`;
  let label = "局域网";
  const publicUrl = guestUrls && guestUrls.public ? guestUrls.public : "";
  if (publicUrl) {
    try {
      if (new URL(publicUrl).host === new URL(base).host) label = "公网";
    } catch {
      // malformed public URL falls back to LAN label
    }
  }
  return { value, label };
}

export function aspectRatio(upload) {
  if (upload && upload.width && upload.height) {
    const ratio = upload.width / upload.height;
    if (ratio > 0.35 && ratio < 3.5) return `${upload.width} / ${upload.height}`;
  }
  return upload && upload.kind === "video" ? "16 / 10" : "4 / 5";
}

export function displayTime(upload) {
  return upload.taken_at || upload.created_at;
}

export function errorMessage(err) {
  if (!err) return "操作失败，请重试";
  switch (err.code) {
    case "invalid_password":
      return "口令不正确，请重试";
    case "invalid_passcode":
      return "活动口令不正确，请重试";
    case "unauthorized":
      return "登录已失效，请重新登录";
    case "passcode_required":
      return "该活动需要口令，请先解锁";
    case "uploads_closed":
      return "上传已截止";
    case "event_closed":
      return "活动已结束，当前不可上传或发留言";
    case "rate_limited":
      return "尝试过于频繁，请稍后再试";
    case "file_too_large":
      return "文件超过大小上限";
    case "unsupported_type":
      return "不支持的文件类型（仅支持 JPG / PNG / HEIC / MP4 / MOV）";
    case "empty_file":
      return "文件是空的";
    case "session_closed":
      return "上传会话已过期，请重新上传";
    case "ffmpeg_unavailable":
      return "服务器视频处理组件不可用，暂时无法上传视频";
    case "storage_unavailable":
      return "服务器存储暂时不可用，请稍后重试";
    case "invalid_name":
      return "请填写活动名称";
    case "invalid_state":
      return "当前状态无法执行此操作";
    case "not_found":
      return "内容不存在或无权访问";
    case "network_error":
      return "网络连接失败，请检查网络后重试";
    case "admin_unconfigured":
      return "未配置主持人密码（ADMIN_PASSWORD）";
    default:
      return err.message && !/^[A-Za-z0-9 _.,:;()/-]+$/.test(err.message)
        ? err.message
        : err.message || "操作失败，请重试";
  }
}

export function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
  }
  return Promise.resolve(fallbackCopy(text));
}

function fallbackCopy(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  area.remove();
  if (!ok) throw new Error("copy failed");
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
