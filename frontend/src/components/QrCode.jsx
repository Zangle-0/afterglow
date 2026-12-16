import { useEffect, useState } from "react";
import QRCode from "qrcode";

export default function QrCode({ value, size = 220, label = "二维码", className = "" }) {
  const [src, setSrc] = useState("");

  useEffect(() => {
    let cancelled = false;
    if (!value) {
      setSrc("");
      return undefined;
    }
    QRCode.toDataURL(value, {
      width: size,
      margin: 1,
      errorCorrectionLevel: "M",
      color: { dark: "#2b1a0c", light: "#fbf6ea" },
    })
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
    return <div className={`qr-placeholder ${className}`} aria-label={label} />;
  }
  return <img className={className} src={src} alt={label} width={size} height={size} />;
}
