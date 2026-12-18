import { useI18n } from "../i18n/index.jsx";

export default function HealthBanner({ health }) {
  const { t } = useI18n();
  if (!health) return null;
  if (health.ffmpeg !== false && health.libx264 !== false) return null;
  let reason;
  if (health.ffmpeg === false && health.libx264 === false) {
    reason = t("health.reasonBoth");
  } else if (health.ffmpeg === false) {
    reason = t("health.reasonFfmpeg");
  } else {
    reason = t("health.reasonX264");
  }
  return (
    <div className="warning-banner" role="status">
      <strong>{t("health.unavailableTitle")}</strong>
      <span>
        {reason}
        {t("health.suffix")}
      </span>
    </div>
  );
}
