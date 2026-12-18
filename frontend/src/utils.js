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

function dateLocale(locale) {
  return locale === "zh-CN" ? "zh-CN" : "en-US";
}

export function formatDateTime(value, locale = "en") {
  if (!value) return "—";
  const date = parseDate(value);
  if (!date) return String(value).replace("T", " ").slice(0, 16);
  return new Intl.DateTimeFormat(dateLocale(locale), {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatShortTime(value, withDate = false, locale = "en") {
  if (!value) return "—";
  const date = parseDate(value);
  if (!date) return String(value).replace("T", " ").slice(5, 16);
  const options = withDate
    ? { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }
    : { hour: "2-digit", minute: "2-digit", hour12: false };
  return new Intl.DateTimeFormat(dateLocale(locale), options).format(date);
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
  "var(--avatar-1)",
  "var(--avatar-2)",
  "var(--avatar-3)",
  "var(--avatar-4)",
  "var(--avatar-5)",
  "var(--avatar-6)",
  "var(--avatar-7)",
  "var(--avatar-8)",
];

export const FAILURE_CODE_KEYS = {
  image_decode_failed: "failure.image_decode_failed",
  image_processing_failed: "failure.image_processing_failed",
  video_transcode_failed: "failure.video_transcode_failed",
  video_poster_failed: "failure.video_poster_failed",
  validation_failed: "failure.validation_failed",
  storage_unavailable: "failure.storage_unavailable",
  unknown: "failure.unknown",
};

export function failureCodeLabel(code, t) {
  return t(FAILURE_CODE_KEYS[code] || FAILURE_CODE_KEYS.unknown);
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
  let labelKey = "share.lan";
  const publicUrl = guestUrls && guestUrls.public ? guestUrls.public : "";
  if (publicUrl) {
    try {
      if (new URL(publicUrl).host === new URL(base).host) labelKey = "share.public";
    } catch {
      // malformed public URL falls back to LAN label
    }
  }
  return { value, labelKey, label: labelKey === "share.public" ? "Public" : "LAN" };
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

const ERROR_CODE_KEYS = {
  invalid_password: "errors.invalid_password",
  invalid_passcode: "errors.invalid_passcode",
  unauthorized: "errors.unauthorized",
  passcode_required: "errors.passcode_required",
  uploads_closed: "errors.uploads_closed",
  event_closed: "errors.event_closed",
  rate_limited: "errors.rate_limited",
  file_too_large: "errors.file_too_large",
  unsupported_type: "errors.unsupported_type",
  empty_file: "errors.empty_file",
  session_closed: "errors.session_closed",
  chunks_missing: "errors.chunks_missing",
  too_many_uploads: "errors.too_many_uploads",
  session_busy: "errors.session_busy",
  ffmpeg_unavailable: "errors.ffmpeg_unavailable",
  storage_unavailable: "errors.storage_unavailable",
  invalid_name: "errors.invalid_name",
  invalid_theme: "errors.invalid_theme",
  invalid_audio: "errors.invalid_audio",
  invalid_state: "errors.invalid_state",
  not_found: "errors.not_found",
  network_error: "errors.network_error",
  admin_unconfigured: "errors.admin_unconfigured",
  request_failed: "errors.request_failed",
};

// Messages are always derived from the stable error code; backend message
// text is never rendered (contract v1.5).
export function errorMessage(t, err) {
  if (!err) return t("errors.generic");
  const key = ERROR_CODE_KEYS[err.code] || "errors.generic";
  return t(key);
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
