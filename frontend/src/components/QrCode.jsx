import { useEffect, useState } from "react";
import QRCode from "qrcode";

import { useI18n } from "../i18n/index.jsx";

export default function QrCode({ value, size = 220, label, className = "" }) {
  const { t } = useI18n();
  const ariaLabel = label || t("qr.defaultLabel");
  const [src, setSrc] = useState("");
  const [themeFallback, setThemeFallback] = useState(false);
  const [themeKey, setThemeKey] = useState(
    () => (typeof document !== "undefined" ? document.documentElement.dataset.theme || "" : "")
  );

  useEffect(() => {
    if (typeof document === "undefined" || typeof MutationObserver === "undefined") {
      return undefined;
    }
    const root = document.documentElement;
    const syncTheme = () => setThemeKey(root.dataset.theme || "");
    syncTheme();
    const observer = new MutationObserver(syncTheme);
    observer.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let cancelled = false;
    if (!value) {
      setSrc("");
      setThemeFallback(false);
      return undefined;
    }
    const rootStyle = getComputedStyle(document.documentElement);
    const dark = rootStyle.getPropertyValue("--qr-dark").trim();
    const light = rootStyle.getPropertyValue("--qr-light").trim();
    const baseOptions = {
      width: size,
      margin: 1,
      errorCorrectionLevel: "M",
    };
    const options =
      dark && light
        ? { ...baseOptions, color: { dark, light } }
        : baseOptions;

    async function generate() {
      try {
        const dataUrl = await QRCode.toDataURL(value, options);
        if (!cancelled) {
          setSrc(dataUrl);
          setThemeFallback(false);
        }
      } catch (error) {
        if (!options.color) {
          console.warn("[QrCode] failed to generate QR code:", error);
          if (!cancelled) setSrc("");
          return;
        }
        // Theme colors the qrcode lib rejects (e.g. rgb() syntax) must
        // never blank the QR: warn with the reason, fall back to default
        // black on white and tell the user via a small note.
        console.warn(
          `[QrCode] invalid theme QR colors (dark=${dark}, light=${light}); using default colors:`,
          error
        );
        try {
          const dataUrl = await QRCode.toDataURL(value, baseOptions);
          if (!cancelled) {
            setSrc(dataUrl);
            setThemeFallback(true);
          }
        } catch (fallbackError) {
          console.warn("[QrCode] fallback QR generation failed:", fallbackError);
          if (!cancelled) {
            setSrc("");
            setThemeFallback(false);
          }
        }
      }
    }

    generate();
    return () => {
      cancelled = true;
    };
  }, [value, size, themeKey]);

  if (!src) {
    return <div className={`qr-placeholder ${className}`} aria-label={ariaLabel} />;
  }
  const image = (
    <img className={className} src={src} alt={ariaLabel} width={size} height={size} />
  );
  if (!themeFallback) return image;
  return (
    <>
      {image}
      <small
        className="qr-theme-warning"
        role="status"
        style={{
          display: "block",
          marginTop: "4px",
          fontSize: "11px",
          lineHeight: 1.35,
          color: "var(--bad)",
        }}
      >
        {t("qr.themeFallback")}
      </small>
    </>
  );
}
