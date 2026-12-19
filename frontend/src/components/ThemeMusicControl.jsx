import { useCallback, useEffect, useState } from "react";
import {
  adminDeleteThemeMusic,
  adminListThemeMusic,
  adminUploadThemeMusic,
} from "../api.js";
import { formatBytes, formatDuration, errorMessage } from "../utils.js";
import { useI18n } from "../i18n/index.jsx";
import { THEME_LABEL_KEYS, normalizeTheme } from "../themes.js";

export default function ThemeMusicControl({ theme, onChanged }) {
  const { t } = useI18n();
  const activeTheme = normalizeTheme(theme);
  const [statuses, setStatuses] = useState({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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

  const music = statuses[activeTheme] || null;
  const themeName = t(THEME_LABEL_KEYS[activeTheme]);
  const statusText = loading
    ? t("common.loading")
    : music
      ? `${music.original_name} · ${formatDuration(music.duration_sec)} · ${formatBytes(music.size_bytes)}`
      : t("themeMusic.unset");

  const handleUpload = async (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const updated = await adminUploadThemeMusic(activeTheme, file);
      setStatuses((previous) => ({ ...previous, [activeTheme]: updated }));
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
      await adminDeleteThemeMusic(activeTheme);
      setStatuses((previous) => ({ ...previous, [activeTheme]: null }));
      onChanged?.();
    } catch (err) {
      setError(errorMessage(t, err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="theme-music-control" data-theme-music={activeTheme}>
      <div className="theme-music-row">
        <div className="theme-music-info">
          <div className="theme-music-title">
            {t("themeMusic.forTheme", { theme: themeName })}
            {" · "}
            <span className={music ? "theme-music-file" : "theme-music-unset"}>
              {statusText}
            </span>
          </div>
          <div className="theme-music-note">
            {t("themeMusic.applyNote")} · {t("themeMusic.copyrightNote")}
          </div>
        </div>
        <div className="theme-music-actions">
          <label className={`btn btn-ghost btn-small theme-music-upload ${busy ? "disabled" : ""}`}>
            <input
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
      </div>
      {error ? <p className="form-error theme-music-error" role="alert">{error}</p> : null}
    </div>
  );
}
