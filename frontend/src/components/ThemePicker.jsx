import { useRef } from "react";
import {
  THEME_DESC_KEYS,
  THEME_IDS,
  THEME_LABEL_KEYS,
  normalizeTheme,
} from "../themes.js";
import { useI18n } from "../i18n/index.jsx";

export default function ThemePicker({ value, onChange, disabled = false }) {
  const { t } = useI18n();
  const selected = normalizeTheme(value);
  const buttonsRef = useRef([]);

  const handleKeyDown = (event, index) => {
    const keys = ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"];
    if (keys.includes(event.key)) {
      event.preventDefault();
      const delta = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
      const next = (index + delta + THEME_IDS.length) % THEME_IDS.length;
      if (disabled) return;
      onChange(THEME_IDS[next]);
      requestAnimationFrame(() => {
        buttonsRef.current[next]?.focus();
      });
    } else if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      if (!disabled) onChange(THEME_IDS[index]);
    }
  };

  return (
    <div
      className="theme-picker"
      role="radiogroup"
      aria-label={t("admin.themeLabel")}
    >
      {THEME_IDS.map((id, index) => {
        const checked = selected === id;
        return (
          <button
            key={id}
            ref={(element) => {
              buttonsRef.current[index] = element;
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            tabIndex={checked ? 0 : -1}
            data-theme={id}
            className={`theme-card ${checked ? "on" : ""}`}
            disabled={disabled}
            onClick={() => {
              if (!disabled) onChange(id);
            }}
            onKeyDown={(event) => handleKeyDown(event, index)}
          >
            <span className="theme-dot" aria-hidden="true" />
            <span className="theme-name">{t(THEME_LABEL_KEYS[id])}</span>
            <span className="theme-desc">{t(THEME_DESC_KEYS[id])}</span>
          </button>
        );
      })}
    </div>
  );
}
