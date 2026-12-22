# Afterglow 部署指南

[English](DEPLOYMENT.md) | 简体中文

Afterglow 的运维细节：反向代理、备份与恢复、升级与回滚、故障排查、配置参考与部署验证范围。快速开始见 [README.zh-CN.md](README.zh-CN.md)。

## 反向代理（HTTPS）

在反向代理处终止 TLS，只转发应用端口。在 `.env` 中设置 `PUBLIC_BASE_URL=https://afterglow.example.com`（不要带尾部斜杠），然后用 `docker compose -f docker-compose.hub.yml up -d` 重启（本地构建用 `docker compose up -d`）。`LAN_BASE_URL` 可保持局域网 HTTP 地址。

**Caddy**（`Caddyfile`；自动 HTTPS 与代理头）：

```caddyfile
afterglow.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

**Nginx**（`/etc/nginx/conf.d/afterglow.conf`；证书来自你的 ACME 客户端）：

```nginx
server {
    listen 443 ssl http2;
    server_name afterglow.example.com;

    ssl_certificate     /etc/letsencrypt/live/afterglow.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/afterglow.example.com/privkey.pem;

    client_max_body_size 16m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_request_buffering off;
        proxy_buffering off;
    }
}
```

**`X-Forwarded-For` 与限速：** 应用的按 IP 限速（主持人登录 5 次/分钟、宾客解锁 10 次/分钟、宾客留言 10 次/分钟）仅在 TCP 对端地址落在 `TRUSTED_PROXY_CIDRS`（逗号分隔 CIDR，缺省空＝永不信任转发头）内时，才采用 `X-Forwarded-For` 的第一个逗号分隔跳。把变量设为反向代理的地址/网段：例如 Lucky（或其他反代）与应用同机部署时可填 `TRUSTED_PROXY_CIDRS=127.0.0.1/32`（按实际拓扑填真实代理 IP/CIDR）。代理必须覆写 `X-Forwarded-For` 为客户端地址，而不是追加透传客户端自带的头；局域网直连部署留空即可。请保持 8000 端口不对不可信网络开放。若 Nginx 前面还有 CDN/代理，请配置可信 real-IP 处理，使第一跳为真实客户端。应用本身不终止 TLS；HTTPS 由代理终止。

## 备份与恢复

两个目录即完整的自托管状态：

- `config/afterglow.db` —— SQLite 数据库（活动、上传、变体、任务、会话、留言）。
- `config/afterglow.env` —— 可选的 `KEY=VALUE` 配置文件；环境变量优先。文件缺失时跳过。
- `data/<YYYY-MM-DD>-<活动名>/` —— v2 活动目录（名称已清洗，同名加 `-2`、`-3`）。包含：
  - `.event.json` —— 布局版本与活动清单（不含口令与密钥）；
  - `<原图文件>` —— 原图平铺在活动目录根下、保留访客原名（重名加 `-2`、`-3`）；实况动态源同目录同主名 `<原图主名>_motion.mp4`；
  - `.published/<upload_id>/...` —— 派生变体（`publish`/`large`/`medium`/`thumb`；视频 `preview`/`poster`/`poster_thumb`；实况静态四档 + `preview`）。**`.published` 是可再生缓存，可删除**；启动清扫会按原图重建；
  - `.partial/<session_id>/...` —— 未完成分片。
  - `.legacy/...` —— 仅在旧布局迁移发现数据库未引用的文件时生成（保留其在旧活动目录中的相对路径）；媒体服务、清扫与 ZIP 均不读取，复核后可手动清理。
- 旧 `data/events/<event_id>/...` 布局在启动时自动迁移（原图平铺改名、`published` → `.published`、`partial` → `.partial`）；`.event.json` 存在表示该活动迁移完成。

旧布局兼容：只设置 `DATA_DIR` 时保持旧单目录布局（数据库与上传同目录、不迁移）。新布局启动时，若 `UPLOAD_DIR/afterglow.db` 存在而 `CONFIG_DIR/afterglow.db` 不存在，数据库（连同 `-wal`/`-shm`）会自动移入 `CONFIG_DIR` 并在日志打印两个路径；原文件留在原地。若两个数据库都存在，启动会拒绝并在错误中给出两个路径、两者都不覆盖。

### 在线备份（推荐；服务不中断）

在项目目录执行：

```bash
bash scripts/backup.sh ./config ./data ./backups
```

脚本对源目录只读、不停服务。它做一致的 SQLite 在线备份（`sqlite3 .backup`，带 Python 标准库兜底），复制配置文件（`afterglow.env` 等）、原文件与已发布变体，并写出带时间戳的归档与 SHA-256 校验和：

```text
backups/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz
backups/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz.sha256
```

每个新归档在根部包含 `layout.txt`（布局清单）、`config/` 与 `data/`。请同时保留归档与校验和；定期把它们复制到主机之外。旧单目录（仅 `DATA_DIR`）部署仍可运行 `bash scripts/backup.sh ./data ./backups`；归档为 `layout=single-dir`，含 `config/afterglow.db` 与 `data/events/...`。

### 恢复

停止容器、校验校验和、替换两个目录后重新启动（双目录布局）：

```bash
docker compose -f docker-compose.hub.yml stop afterglow
BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
(cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
rm -rf config data && mkdir -p config data
tar -xzf "$BACKUP" -C .
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

恢复后，确认 `/healthz` 返回 `status: ok` 且 `ffmpeg`/`libx264` 为 true，再登录 `/admin` 确认活动、照片、视频、留言与 ZIP 导出都在。本地构建部署请把命令中的 `docker compose -f docker-compose.hub.yml` 换成 `docker compose`。

**旧单目录布局恢复：** 停止容器后，对根部含 `afterglow.db` 与 `events/` 的 T6 之前备份，解压到 `data/`（旧 DATA_DIR 根）；对 `layout=single-dir` 的 v0.10 备份，把 `config/` 与 `data/` 合并进同一个 `data/` 目录：

```bash
docker compose -f docker-compose.hub.yml stop afterglow
BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
(cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
rm -rf data && mkdir -p data
# T6 之前的单目录归档（根部有 afterglow.db + events/）：
tar -xzf "$BACKUP" -C data
# 或 layout=single-dir 的 v0.10 归档：
# TMP=$(mktemp -d); tar -xzf "$BACKUP" -C "$TMP"
# cp -a "$TMP/config/." data/; cp -a "$TMP/data/." data/
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

旧单目录容器覆盖配置：设置 `DATA_DIR=/app/data` 并只保留 `./data:/app/data` 挂载（新默认 Compose 使用 `CONFIG_DIR=/app/config` + `UPLOAD_DIR=/app/data`）。

### 迁移到另一台机器

1. 在旧主机运行备份命令。
2. 在新主机按快速开始第 1 步准备项目与 `.env`（克隆、`cd afterglow`、`mkdir -p config data`、创建 `.env`）。按新机器修改 `.env`：设置 `ADMIN_PASSWORD`、`LAN_BASE_URL` 为其局域网地址、如经反向代理则设置 `PUBLIC_BASE_URL` 为其公网地址，并按需调整 `PORT`/`AFTERGLOW_UID`/`AFTERGLOW_GID`。先不要启动服务。
3. 把 `backups/afterglow-backup-*.tar.gz` 与其对应的 `.sha256` 复制到新主机项目目录的同一 `backups/` 目录。
4. 校验最新归档并把 `config/` 与 `data/` 解压进项目目录（仍不启动服务）：

   ```bash
   BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
   (cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
   rm -rf config data && mkdir -p config data
   tar -xzf "$BACKUP" -C .
   ```

5. 启动服务（`docker compose -f docker-compose.hub.yml up -d` 或 `docker compose up -d`），确认 `/healthz` 返回 `status: ok` 且 `ffmpeg`/`libx264` 为 true，并在 `/admin` 验证一个活动、一张照片与一条留言完好。

## 升级与回滚

**Cookie 升级说明：** Cookie 已改为带到期时间的签名 v2 形态。升级后旧 v1 Cookie 一律失效，主持人需在 `/admin` 重新登录一次，宾客也需重新解锁一次口令活动。

先备份，再拉取新版本：

```bash
bash scripts/backup.sh ./config ./data ./backups
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

数据库在启动时就地迁移且幂等：只新增表/列；既有行与文件保留。结构演进只增不减（无自动降级迁移）：

- T2a 新增 `uploads.sha256/status/media_token/width/height/taken_at/pipeline_version` 与 `variants`。
- T2b 新增 `uploads.kind/duration_s/video_codec/task_state`、`tasks`、`upload_sessions`。
- T4 新增 `events.archived`、`uploads.featured`、`messages`。
- T6 新增 `events.strip_metadata`（存量活动默认 1）与 `uploads.ready_at`（存量 active 行回填为 `created_at`）/ `motion_path`；缺失的 `large` 变体在启动时入队为后台任务。旧单目录 `DATA_DIR` 卷首次启动时自动升级为双目录布局（数据库移入 `config/`、原文件留在 `data/`）。

回滚到更早的镜像标签：在 `.env` 中固定标签并重建容器：

```bash
# 示例：固定上一个发布标签，然后 pull/up
sed -i 's/^AFTERGLOW_TAG=.*/AFTERGLOW_TAG=0.10.0/' .env
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
```

若 `.env` 中没有 `AFTERGLOW_TAG`，追加一行（`AFTERGLOW_TAG=0.10.0`）。旧镜像不理解 T4/T6 数据（留言/归档/精选、strip_metadata/ready_at/live/motion_path）；降级在反方向不兼容结构。若旧镜像无法在新数据库上运行，用上面的恢复步骤恢复升级前备份。务必保留升级前做的备份。

## 故障排查

- **检查健康与媒体工具：**

  ```bash
  curl -fsS http://127.0.0.1:8000/healthz
  ```

  `ffmpeg` 仅在 `ffmpeg`、`ffprobe` 与 libx264 全部可用时为 `true`；`libx264` 单独标识编码器。任一为 `false` 时照片上传仍可工作，视频 init/complete 回 `503 ffmpeg_unavailable`，界面显示视频降级横幅。请在镜像中安装带 libx264 的 ffmpeg，或使用提供的 Docker 镜像。

- **数据卷权限：** 容器以 `AFTERGLOW_UID:AFTERGLOW_GID` 运行（所附 Compose 文件默认 `10001:10001`，即镜像内置用户；若挂载目录属于你本人，改为你的宿主 uid/gid）。若上传或启动因权限错误失败，把 `./config` 与 `./data` 都改为该 uid/gid 所有，或把 `.env` 中的 `AFTERGLOW_UID`/`AFTERGLOW_GID` 设为主机所有者的 `id -u`/`id -g` 并重建容器。在使用 ACL 存储的 NAS 上，确保同一 uid/gid 对两个挂载目录都有写权限。

- **端口已被占用：** 用 `ss -ltnp | grep ':8000'` 检查，在 `.env` 中改 `PORT`（主机端口），并用 `docker compose -f docker-compose.hub.yml up -d`（或 `docker compose up -d`）重建。

- **上传失败：** 主持人后台会显示该上传 `failure_code` 的本地化原因（`image_decode_failed`、`image_processing_failed`、`video_transcode_failed`、`video_poster_failed`、`validation_failed`、`storage_unavailable`、`unknown`）；在后台网格中使用重试或下载原文件。查看日志：

  ```bash
  docker compose -f docker-compose.hub.yml logs -f --tail=200 afterglow
  ```

  本地构建使用 `docker compose logs -f --tail=200 afterglow`。

- **日志中的 ffmpeg/视频错误：** 查找 `ffmpeg`、`libx264` 或 `ffmpeg_unavailable`；照片不依赖 ffmpeg。

- **反向代理回 404 或链接错误：** 确认 `.env` 中的 `PUBLIC_BASE_URL`/`LAN_BASE_URL`，重启容器，并确认代理透传 `Host` 与 `X-Forwarded-For`。

## 配置

| 变量 | 必填 | 含义 |
| --- | --- | --- |
| `ADMIN_PASSWORD` | 是 | 主持人管理员密码（单一共享口令；请随机生成）。 |
| `LAN_BASE_URL` | 否 | 现场二维码的局域网基址（不带尾部斜杠）。缺省回退到请求 Host。 |
| `PUBLIC_BASE_URL` | 否 | 公网 HTTPS 基址；设置后，当前访问 host 与其一致时二维码标「公网」，否则标「局域网」。 |
| `TRUSTED_PROXY_CIDRS` | 否 | 可信反代的 CIDR 列表（逗号分隔）；仅来自这些对端的 `X-Forwarded-For` 用于限速，空＝永不信任；同机 Lucky 反代可填 `127.0.0.1/32`。 |
| `ADMIN_SESSION_DAYS` | 否 | 主持人与活动 Cookie 有效期天数（默认 `30`）。 |
| `COOKIE_SECURE` | 否 | `auto`（默认：`PUBLIC_BASE_URL` 为 https 时加 Secure）、`true` 或 `false`，两类 Cookie 同规则。 |
| `MAX_OPEN_SESSIONS_PER_EVENT` | 否 | 每活动未完成上传会话数上限（默认 `32`）。 |
| `MAX_INFLIGHT_MB_PER_EVENT` | 否 | 每活动在途声明总量上限 MB（默认 `2048`）。 |
| `PORT` | 否 | Compose 中的主机监听端口（默认 `8000`）。数值非法/越界或 `MAX_VIDEO_MB < MAX_UPLOAD_MB` 时启动即报错并点名变量与值。 |
| `MAX_UPLOAD_MB` | 否 | 单张照片上传上限（MB，默认 `25`）。 |
| `MAX_VIDEO_MB` | 否 | 单个视频上传上限（MB，默认 `500`）；时长不限。 |
| `CONFIG_DIR` | 否 | 配置根目录（默认 `./config`，Docker 中为 `/app/config`）：SQLite 数据库 + 可选 `afterglow.env`。 |
| `UPLOAD_DIR` | 否 | 上传根目录（默认 `./data`，Docker 中为 `/app/data`）：原文件、变体、未完成分片。 |
| `DATA_DIR` | 否 | 旧单目录覆盖：单独设置时配置与上传共用该目录（旧布局、不迁移）。 |
| `AFTERGLOW_UID` | 否 | 容器运行的主机 uid（Compose 默认 `10001`；挂载目录属于你本人时设为 `$(id -u)`）。 |
| `AFTERGLOW_GID` | 否 | 容器运行的主机 gid（Compose 默认 `10001`）。 |
| `AFTERGLOW_IMAGE` | 否 | Docker Hub 镜像仓库覆盖（默认 `docker.io/zangle/afterglow`）。 |
| `AFTERGLOW_TAG` | 否 | Hub Compose 的镜像标签（默认 `latest`；可固定如 `0.10.0`）。 |

## 部署验证

- **多阶段 Docker 镜像**：T5 v0.9.0 镜像在 NAS Docker 主机上以 `docker buildx build --platform linux/amd64 --load` 构建；注入的 OCI 标签（`version=0.9.0`、标题、许可证、源码）已核查，镜像在隔离容器中以回环端口启动，`/healthz` 返回 `{"status":"ok","ffmpeg":true,"libx264":true}`。同一 Dockerfile 的多阶段 Node + Python/ffmpeg 构建在该主机 T3/T4 部署期间也通过了 Compose 健康检查与局域网上传冒烟；发布流水线重建同一 Dockerfile。T6 把 Compose 卷/环境改为双目录布局并更新应用代码；v0.10.0 镜像的 NAS 滚动验证记录在 T6 复验/部署中。
- **arm64**：v0.10.0 的 Docker Hub 镜像以双架构清单发布（linux/amd64 + linux/arm64）；arm64 镜像已构建并推送、清单经核验，amd64 镜像已匿名拉取起容器冒烟通过。arm64 镜像尚未在真实 ARM 硬件上运行验证（我们没有可测的 ARM 设备）；若你在树莓派等 ARM 设备上运行追忆，欢迎到 GitHub issues 反馈。GitHub Actions 发布流水线以 `docker/setup-qemu-action` + `docker/build-push-action` 重建同一双架构清单。
- 开发主机没有 Docker daemon，因此本地验证覆盖 Python 测试套件、Vite 构建/静态一致性、快速开始的环境/命令、备份/恢复演练与隐私守卫。
