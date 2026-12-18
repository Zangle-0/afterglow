import { useCallback, useEffect, useRef, useState } from "react";
import {
  adminDeleteThemeMusic,
  adminListThemeMusic,
  adminUploadThemeMusic,
} from "../api.js";
import { formatBytes, formatDuration, errorMessage } from "../utils.js";
import { useI18n } from "../i18n/index.jsx";

export default function ThemeMusicControl({ theme, onChanged }) {
  const { t } = useI18n();
  const [statuses, setStatuses] = useState({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await adminListThemeMusic();
      setStatuses(data.themes || {});
      setError("");
    } catch (err) {
      setError(errorMessage(t, err));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    load();
  }, [load]);

  const music = statuses[theme] || null;

  const handleUpload = async (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const updated = await adminUploadThemeMusic(theme, file);
      setStatuses((previous) => ({ ...previous, [theme]: updated }));
      onChanged?.();
    } catch (err) {
      setError(errorMessage(t, err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    setError("");
    try {
      await adminDeleteThemeMusic(theme);
      setStatuses((previous) => ({ ...previous, [theme]: null }));
      onChanged?.();
    } catch (err) {
      setError(errorMessage(t, err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="theme-music-control" data-theme-music={theme}>
      <div className="theme-music-status">
        <span className="theme-music-label">{t("themeMusic.label")}</span>
        {loading ? (
          <span className="muted small-note">{t("common.loading")}</span>
        ) : music ? (
          <span className="theme-music-file">
            {music.original_name} · {formatDuration(music.duration_sec)} · {formatBytes(music.size_bytes)}
          </span>
        ) : (
          <span className="muted">{t("themeMusic.unset")}</span>
        )}
      </div>
      <div className="theme-music-actions">
        <label className={`btn btn-ghost btn-small theme-music-upload ${busy ? "disabled" : ""}`}>
          <input
            ref={inputRef}
            type="file"
            accept=".mp3,.m4a,audio/mpeg,audio/mp4"
            onChange={handleUpload}
            disabled={busy}
          />
          {busy
            ? t("themeMusic.working")
            : music
              ? t("themeMusic.replace")
              : t("themeMusic.upload")}
        </label>
        {music ? (
          <button
            type="button"
            className="btn btn-ghost btn-small theme-music-remove"
            onClick={handleDelete}
            disabled={busy}
          >
            {t("themeMusic.remove")}
          </button>
        ) : null}
      </div>
      <p className="small-note theme-music-note">
        {t("themeMusic.globalNote")} · {t("themeMusic.copyrightNote")}
      </p>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
    </div>
  );
}
