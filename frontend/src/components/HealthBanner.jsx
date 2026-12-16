export default function HealthBanner({ health }) {
  if (!health) return null;
  if (health.ffmpeg !== false && health.libx264 !== false) return null;
  let reason;
  if (health.ffmpeg === false && health.libx264 === false) {
    reason = "服务器缺少 ffmpeg/ffprobe 或 libx264 编码器";
  } else if (health.ffmpeg === false) {
    reason = "服务器缺少 ffmpeg/ffprobe";
  } else {
    reason = "服务器缺少 libx264 编码器";
  }
  return (
    <div className="warning-banner" role="status">
      <strong>视频上传暂不可用，照片可正常上传</strong>
      <span>{reason}；照片上传与画廊正常。</span>
    </div>
  );
}
