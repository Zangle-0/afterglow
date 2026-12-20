import { useEffect, useState } from "react";
import QRCode from "qrcode";

import { useI18n } from "../i18n/index.jsx";

export default function QrCode({ value, size = 220, label, className = "" }) {
  const { t } = useI18n();
  const ariaLabel = label || t("qr.defaultLabel");
  const [src, setSrc] = useState("");

  useEffect(() => {
    let cancelled = false;
    if (!value) {
      setSrc("");
      return undefined;
    }
    const rootStyle = getComputedStyle(document.documentElement);
    const dark = rootStyle.getPropertyValue("--qr-dark").trim();
    const light = rootStyle.getPropertyValue("--qr-light").trim();
    const options = {
      width: size,
      margin: 1,
      errorCorrectionLevel: "M",
    };
    if (dark && light) options.color = { dark, light };
    QRCode.toDataURL(value, options)
      .catch(() =>
        // Theme colors the qrcode lib rejects (e.g. rgb() syntax) must
        // never blank the QR: fall back to default black on white.
        QRCode.toDataURL(value, {
          width: size,
          margin: 1,
          errorCorrectionLevel: "M",
        })
      )
      .then((dataUrl) => {
        if (!cancelled) setSrc(dataUrl);
      })
      .catch(() => {
        if (!cancelled) setSrc("");
      });
    return () => {
      cancelled = true;
    };
  }, [value, size]);

  if (!src) {
    return <div className={`qr-placeholder ${className}`} aria-label={ariaLabel} />;
  }
  return <img className={className} src={src} alt={ariaLabel} width={size} height={size} />;
}
