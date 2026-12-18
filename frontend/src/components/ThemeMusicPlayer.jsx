import { useEffect, useRef, useState } from "react";
import { guestThemeMusicUrl } from "../api.js";
import { useI18n } from "../i18n/index.jsx";

function readCookie(name) {
  if (typeof document === "undefined") return "";
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const item = part.trim();
    if (item.startsWith(prefix)) return decodeURIComponent(item.slice(prefix.length));
  }
  return "";
}

function writeCookie(name, value) {
  if (typeof document === "undefined") return;
  document.cookie = `${name}=${encodeURIComponent(value)}; path=/; max-age=2592000; SameSite=Lax`;
}

export default function ThemeMusicPlayer({ eventId, persistKey = "", className = "" }) {
  const { t } = useI18n();
  const [url, setUrl] = useState(null);
  const [playing, setPlaying] = useState(() =>
    Boolean(persistKey && readCookie(persistKey) === "1")
  );
  const audioRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    const endpoint = guestThemeMusicUrl(eventId);
    fetch(endpoint, {
      credentials: "same-origin",
      headers: { Range: "bytes=0-0" },
    })
      .then((response) => {
        if (!cancelled && (response.ok || response.status === 206)) setUrl(endpoint);
        else if (!cancelled) setUrl(null);
      })
      .catch(() => {
        if (!cancelled) setUrl(null);
      });
    return () => {
      cancelled = true;
    };
  }, [eventId]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    if (playing && url) {
      audio.play().catch(() => {});
    } else {
      audio.pause();
    }
  }, [playing, url]);

  if (!url) return null;

  const toggle = () => {
    const next = !playing;
    setPlaying(next);
    if (persistKey) writeCookie(persistKey, next ? "1" : "0");
  };

  return (
    <>
      <button
        type="button"
        className={`btn btn-ghost btn-small theme-music-toggle ${className} ${playing ? "on" : ""}`}
        aria-pressed={playing}
        onClick={toggle}
      >
        {playing ? t("music.on") : t("music.off")}
      </button>
      <audio ref={audioRef} src={url} loop preload="none" hidden />
    </>
  );
}
