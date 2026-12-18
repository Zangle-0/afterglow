<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-lockup-dark.png">
    <img src="assets/logo-lockup-light.png" alt="追忆 Afterglow" width="420">
  </picture>
</p>

# 追忆 Afterglow

[English](README.md) | 简体中文

为聚会而生的自托管扫码照片收集与实时墙：主持人创建活动、出示二维码，宾客扫码后用自己的手机上传照片和视频——无需账号、无需安装 App。照片落在你自己的服务器上，按活动、按宾客整理，经过元数据安全处理后出现在画廊与大屏上。

> *追忆 Afterglow —— 大家的照片，一份共同的回忆。*

## 状态：v0.10.0 —— T6 真机打磨（双目录存储、实况照片、1MB 抗停滞上传、large/缓存、大屏打磨）

全链路已跑通：**创建活动 → 出示一个按访问方式自动适配的二维码 → 1MB 分片断点续传 → 后台处理 → large/medium/thumb 画廊 → 大屏轮播（照片、实况静态帧与留言卡片）**，并支持按活动配置的元数据剥离（默认开启、严格白名单）、Android Motion Photo / iPhone Live Photo 配对、活动归档、精选、流式 ZIP 打包导出、主持人审核与原文件下载；前端为 React 19 + Vite 单页应用，由 FastAPI 提供服务。

多阶段 Docker 镜像（Node 构建前端 + 带 ffmpeg 的 Python 运行时）已在 NAS 部署环境验证；确切的验证范围与架构说明见[部署验证](#部署验证)。发布渠道为 Docker Hub 镜像（`zangle/afterglow`，amd64 + arm64）与本仓库的 compose 文件（不提供 PyPI 或 npm 包）。

## 截图

以下四张截图取自本地实例，全部使用合成演示数据（无真实宾客或个人照片）。

![宾客画廊（手机宽）](assets/screenshots/guest-gallery-mobile.png)
*宾客画廊（手机宽）：瀑布流照片/实况照片、留言卡片、上传者筛选与精选/实况徽标（合成演示数据）。*

![上传队列](assets/screenshots/upload-queue.png)
*宾客上传队列：两个并发文件、逐文件进度、处理状态与重试（合成演示数据）。*

![大屏轮播](assets/screenshots/big-screen.png)
*大屏轮播：精选照片/实况静态帧与留言卡片交错、单个按访问方式适配的二维码角标、进度条与控制按钮（合成演示数据）。*

![主持人后台](assets/screenshots/host-admin.png)
*主持人后台：单个按访问方式适配的二维码、创建时定的元数据剥离状态、归档开关、统计、精选缩略图、留言审核与 ZIP 打包导出（合成演示数据）。*

## 现已实现

- **前端 SPA**（React 19 + Vite，源码在 `frontend/`，构建产物跟踪在 `afterglow/static/`，Docker 多阶段构建时也会重新构建）：
  - `/admin` —— 密码登录、活动列表（照片/视频/留言/失败计数、最近上传时间、上传开关、已归档徽标）、创建活动（可选口令与仅创建时可设的「剥离照片 GPS 与设备元数据」开关，默认开启、之后不可更改）、单个按访问方式适配的二维码（当前 origin + 宾客路径，host 与 `PUBLIC_BASE_URL` 一致时标「公网」，否则标「局域网」）、复制链接、只读的元数据剥离状态、上传开关、归档/取消归档开关、1:1 缩略图网格（上传者/时间/状态）、精选星标开关、可撤销的删除、失败重试、本地化的 `failure_code` 原因、仅主持人可用的原文件下载、六格统计、留言审核、按上传者分文件夹的流式「打包下载」ZIP 导出。
  - `/e/<event_id>` —— 需要时显示口令门、上传区一个照片与留言共用的昵称输入（存于 localStorage 的 `pa_nickname`）、多文件上传队列（2 个并发文件、XHR 字节进度、20 秒停滞检测、5 次自动重试（1/2/4/8/16 秒退避）、重试前先同步会话状态、旧 4MB 会话续传、单文件重试）、自己上传的处理中占位卡（就绪后原地变成照片卡）、上传关闭时的留言编辑器及其昵称兜底、留言编辑器（1–500 字纯文本、直接上墙）、带 `srcset` 的瀑布流画廊（thumb 480w / medium 1280w）、实况照片徽标（「实况」）、按活动 `strip_metadata` 标志切换的隐私文案、3 秒一次的不透明 `next_since` 增量轮询（新照片在顶部淡入，否则显示浮动「有新照片」按钮）。
  - 灯箱 —— 先显 medium、再渐进替换为 `large`（2048），带方向滑入/淡入切换与触摸跟随阈值，双指捏合 1–4 倍缩放（可平移、双击复位），全屏按钮（沉浸式兜底），实况照片静音自动播放一遍、点按重播，仅主持人可下载原文件，关闭按钮文字为「关闭」，横屏悬浮布局。
  - `/e/<event_id>/screen` —— 只播照片、实况静态帧与留言卡片（视频永不进入轮播或优先队列），6 秒墙钟截止计时（图片 `onLoad` 后才起算），visibility/pageshow/focus 回前台补切（最多补一张），暂停冻结剩余时长，单张照片循环重播，6 秒 Ken Burns 与计时对齐，进度条共用同一切换截止，触摸左右滑动切换（48px/快速滑动阈值），单个按访问方式适配的二维码，暂停/上一张/下一张/隐藏/全屏/返回控制，空活动或只有视频时显示带二维码与返回的等待态，口令锁定页带二维码与返回。
  - 视觉语言遵循「余晖」UI 方向：暮色墨（#171009）、余晖橙点缀（#e8833a / #f2b25c）、米纸色文字、衬线标题与无衬线正文，只用本地/系统字体栈（无外部 CDN）。
- **API**：契约 `/api/v1`（v1.4）覆盖主持人登录/登出/活动/详情/开关/上传列表/删除/恢复/重试/精选、归档/取消归档、export.zip、留言审核与统计；宾客活动信息/解锁/画廊（id 降序游标、不透明 `(ready_at,id)` 的 `since`/`next_since` 增量、上传者筛选、featured_first）与留言（1–500 字校验直接发布、每 IP 每分钟 10 条限速、只读 active、审核删除/恢复），以及断点续传分片协议（1MB 分片；旧会话按其自身存储的 chunk_size 完成）。活动视图含 `strip_metadata`；计数只统计 active（`photo_count` 含 live，`video_count` 不含 live）；Upload 增加 `ready_at`、`kind=live`、`large` 媒体键；主持人登录（5 次/分钟）、宾客解锁（10 次/分钟）与宾客留言（10 次/分钟）按 X-Forwarded-For 首跳或对端地址限速，超限回 429 `rate_limited`；分片请求体在缓冲前先限长。ZIP 导出经有界队列流式输出（live 含静态原文件与 `_motion` 动态源）。SPA 只对非 `/api/`、非 `/media/`、非 `/healthz` 的 GET 回退 `index.html`，存储形状路径保持 404；未知的 `/api/` 路径回统一 JSON 404。
- **媒体管线**（`PIPELINE_VERSION = 2`）：
  - 照片：严格默认模式先保留 Fussel 容器白名单，再在 `afterglow/metadata.py` 中重建 EXIF，只保留方向、分辨率、色彩空间、DateTimeOriginal/Digitized 与 Artist/Copyright（GPS、Make/Model/Software/镜头/序列号/MakerNote 与曝光参数全部去除）；JPEG/PNG 图像数据不重新编码（APP1/eXIf 拼接），HEIC 解码为 JPEG q92、永不以 HEIC 对外发布。按活动设置 `strip_metadata=false` 时保留标准 EXIF 全集（含 GPS、设备、镜头、拍摄参数）与 XMP/ICC，只去除 MakerNote 与内嵌缩略图 IFD；缩放变体携带同一套 EXIF（Orientation=1、尺寸更新）。变体：publish（全尺寸）、large（2048 q82）、medium（1280 q80）、thumb（480 q80）。存量 active 照片缺失的 large 变体在启动时入队为后台任务（不阻塞启动）。
  - 视频：ffmpeg 转码 720p H.264/AAC 预览（应用旋转并去除旋转标记），并生成 `poster` 与 `poster_thumb`；严格模式清空元数据，保留模式只携带 `creation_time` 与 `location`；海报图永不带 EXIF/GPS。校验/转码失败的上传标记为 `publish_failed`，原文件保留给主持人、永不对外提供。ffmpeg/ffprobe 或 libx264 缺失时照片照常工作；视频 init/complete 回 503 `ffmpeg_unavailable`，`/healthz` 报告 `"ffmpeg"` / `"libx264"` 标志。
  - 实况照片：Android Motion Photo 从 JPEG XMP 提取尾部 MP4（`GCamera:MotionPhoto` + `MicroVideoOffset`，校验 ftyp 魔数；失败按普通照片处理）；iPhone Live Photo 在同一活动内按主文件名相同且创建时间相差 10 分钟内配对（两种到达顺序均可），照片行转为 `live`，临时视频行删除、其原 MOV 复用为动态源。live 变体为静态 publish/large/medium/thumb + 动态 preview。
  - 断点续传分片上传使用 1MB 分片（`1048576`），分片数/长度校验按每个会话自身存储的 chunk_size 计算（旧 4MB 会话仍可完成），会话状态支持续传，24 小时过期，关闭上传/归档时中止，超大请求体在缓冲前拒绝，并有基于 SQLite 的持久任务队列（自动重试 3 次）与主持人手动重试。
- **媒体鉴权与缓存**：变体只经 `GET /media/<event>/<token>/<kind>` 提供，逐请求做主持人/活动 cookie 鉴权；任何不符都回完全相同的 404。变体响应使用 `Cache-Control: private, max-age=3600, must-revalidate`、强 sha256 ETag 与 Last-Modified；If-None-Match/If-Modified-Since 命中回 304 无 body；视频/live 预览支持 Range 206。`original`（仅主持人，含 `publish_failed`）与 `export.zip` 保持 `Cache-Control: private`；已删除媒体回 404 且不带缓存头。
- **默认隐私**：原文件永不以静态方式提供；活动默认严格剥离元数据（去除 GPS 与设备元数据），仅创建时可设的按活动开关允许关闭剥离，不设修改端点、不加警告弹窗。

## 快速开始

要求：带 Docker Engine 与 Compose v2 的 Linux 主机、`git`、`openssl`（或用任意密码管理器生成密码），以及可写的 `config/`（SQLite 数据库 + 可选 `afterglow.env`）与 `data/`（原文件、变体、未完成分片）目录。备份脚本还需主机上有 `sqlite3` 或 `python3`（标准库 `sqlite3` 模块）。示例使用端口 `8000` 与文档局域网地址 `192.168.1.10`；请把 `192.168.1.10` 换成你服务器的局域网 IP。

### 1. 获取项目并创建 `.env`

以下命令在任意 Linux shell 中均可执行：

```bash
git clone https://github.com/Zangle-0/afterglow.git
cd afterglow
mkdir -p config data
cat > .env <<EOF
ADMIN_PASSWORD=$(openssl rand -hex 24)
LAN_BASE_URL=http://192.168.1.10:8000
PUBLIC_BASE_URL=
PORT=8000
AFTERGLOW_UID=$(id -u)
AFTERGLOW_GID=$(id -g)
EOF
chmod 600 .env
```

- `ADMIN_PASSWORD` 在上面随机生成；请保管好 `.env`、不要外泄。
- `LAN_BASE_URL` 是现场二维码指向的地址。如与示例不同，把 `192.168.1.10` 换成主机的局域网地址。
- `PUBLIC_BASE_URL` 在仅局域网模式下留空；使用反向代理时设为你的 HTTPS 公网地址（见下文）。
- `AFTERGLOW_UID` / `AFTERGLOW_GID` 让容器以你的主机用户运行，`./config` 与 `./data` 无需 `sudo` 即可写（默认 `10001`）。

### 2. 启动服务 —— 二选一

**方式 A —— Docker Hub 镜像（推荐，无需本地构建）：**

```bash
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
```

**方式 B —— 从源码本地构建：**

```bash
docker compose up -d --build
```

验证运行中的容器与健康端点：

```bash
docker compose -f docker-compose.hub.yml ps
curl -fsS http://127.0.0.1:8000/healthz
```

方式 B 请把 `ps` 命令换成 `docker compose ps`；健康检查地址相同。健康响应为：

```json
{"status":"ok","ffmpeg":true,"libx264":true}
```

在浏览器打开 `http://<你的主机>:8000/admin`，用 `.env` 中的 `ADMIN_PASSWORD` 登录，创建活动并出示二维码。宾客打开 `/e/<event_id>`（二维码目标）；大屏地址为 `/e/<event_id>/screen`。数据持久化在主机的 `./config`（SQLite 数据库与可选的 `afterglow.env` 配置文件，环境变量优先）与 `./data`（上传/变体/分片）中。

如需固定版本而非 `latest`，在 `.env` 中加 `AFTERGLOW_TAG=0.10.0`；发布流水线会同时发布版本标签与 `latest`。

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

**`X-Forwarded-For` 与限速：** 应用的按 IP 限速（主持人登录 5 次/分钟、宾客解锁 10 次/分钟、宾客留言 10 次/分钟）使用 `X-Forwarded-For` 的第一个逗号分隔跳（当它是合法 IP 时），否则使用 TCP 对端地址。这只在代理覆写/透传该头、且应用端口**不**直接暴露公网时才可信。请在防火墙关闭 8000 端口（或绑回环/让代理成为唯一公网入口）。若 Nginx 前面还有 CDN/代理，请配置可信 real-IP 处理，使第一跳为真实客户端。应用本身不终止 TLS；HTTPS 由代理终止。

## 备份与恢复

两个目录即完整的自托管状态：

- `config/afterglow.db` —— SQLite 数据库（活动、上传、变体、任务、会话、留言）。
- `config/afterglow.env` —— 可选的 `KEY=VALUE` 配置文件；环境变量优先。文件缺失时跳过。
- `data/events/<event_id>/uploads/<uploader>/...` —— 上传原文件（仅主持人下载），以及 live 动态源（`*_motion.*`）。
- `data/events/<event_id>/published/<upload_id>/...` —— 已发布变体（`publish`/`large`/`medium`/`thumb`；视频 `preview`/`poster`/`poster_thumb`；live 静态四档 + `preview`）。
- `data/events/<event_id>/partial/<session_id>/...` —— 未完成分片。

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

- **数据卷权限：** 容器以 `AFTERGLOW_UID:AFTERGLOW_GID` 运行（默认 `10001:10001`）。若上传或启动因权限错误失败，把 `./config` 与 `./data` 都改为该 uid/gid 所有，或把 `.env` 中的 `AFTERGLOW_UID`/`AFTERGLOW_GID` 设为主机所有者的 `id -u`/`id -g` 并重建容器。在使用 ACL 存储的 NAS 上，确保同一 uid/gid 对两个挂载目录都有写权限。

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
| `PORT` | 否 | Compose 中的主机监听端口（默认 `8000`）。 |
| `MAX_UPLOAD_MB` | 否 | 单张照片上传上限（MB，默认 `25`）。 |
| `MAX_VIDEO_MB` | 否 | 单个视频上传上限（MB，默认 `500`）；时长不限。 |
| `CONFIG_DIR` | 否 | 配置根目录（默认 `./config`，Docker 中为 `/app/config`）：SQLite 数据库 + 可选 `afterglow.env`。 |
| `UPLOAD_DIR` | 否 | 上传根目录（默认 `./data`，Docker 中为 `/app/data`）：原文件、变体、未完成分片。 |
| `DATA_DIR` | 否 | 旧单目录覆盖：单独设置时配置与上传共用该目录（旧布局、不迁移）。 |
| `AFTERGLOW_UID` | 否 | 容器运行的主机 uid（默认 `10001`；快速开始中设为 `$(id -u)`）。 |
| `AFTERGLOW_GID` | 否 | 容器运行的主机 gid（默认 `10001`）。 |
| `AFTERGLOW_IMAGE` | 否 | Docker Hub 镜像仓库覆盖（默认 `docker.io/zangle/afterglow`）。 |
| `AFTERGLOW_TAG` | 否 | Hub Compose 的镜像标签（默认 `latest`；可固定如 `0.10.0`）。 |

## 部署验证

- **多阶段 Docker 镜像**：T5 v0.9.0 镜像在 NAS Docker 主机上以 `docker buildx build --platform linux/amd64 --load` 构建；注入的 OCI 标签（`version=0.9.0`、标题、许可证、源码）已核查，镜像在隔离容器中以回环端口启动，`/healthz` 返回 `{"status":"ok","ffmpeg":true,"libx264":true}`。同一 Dockerfile 的多阶段 Node + Python/ffmpeg 构建在该主机 T3/T4 部署期间也通过了 Compose 健康检查与局域网上传冒烟；发布流水线重建同一 Dockerfile。T6 把 Compose 卷/环境改为双目录布局并更新应用代码；v0.10.0 镜像的 NAS 滚动验证记录在 T6 复验/部署中。
- **arm64**：v0.10.0 的 Docker Hub 镜像以双架构清单发布（linux/amd64 + linux/arm64）；arm64 镜像已构建并推送、清单经核验，amd64 镜像已匿名拉取起容器冒烟通过。arm64 容器运行验证（真机或模拟）仍待补；GitHub Actions 发布流水线以 `docker/setup-qemu-action` + `docker/build-push-action` 重建同一双架构清单。
- 开发主机没有 Docker daemon，因此本地验证覆盖 Python 测试套件、Vite 构建/静态一致性、快速开始的环境/命令、备份/恢复演练与隐私守卫。

## 已知限制（设计如此）

- **HDR 视频**（HLG/PQ）转 SDR 预览在 v0.10.0 中可能显得发灰；尚未实现色调映射。
- **实况照片**支持 Android Motion Photo（带 XMP 标记的尾部 MP4）与同主名/10 分钟内的 HEIC/JPEG+MOV 配对；iPhone 真机样本验证仍是设备冒烟项。
- **单一共享管理员密码**：管理员面应留在局域网内或反向代理/TLS 之后；没有按用户的账号。
- **限速为单容器进程内内存计数**（主持人登录 5 次/分钟、解锁 10 次/分钟、宾客留言 10 次/分钟）。这是单容器部署的尽力而为防滥用，不是跨副本的分布式配额；公网入口请用反向代理/防火墙。
- **分发只有 Docker（Docker Hub/GHCR）+ Compose**（无 PyPI/npm 包）；ZIP 导出为单条归档流（不分卷），备份为手动/脚本（无内置调度）。

## 开发

要求 Python 3.12+、Node 20+、`PATH` 上的 `ffmpeg`/`ffprobe`（带 libx264），以及可编辑安装以便导入 vendored 的 Fussel 隐私包。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[test]"
(cd frontend && npm ci && npm run build)
ADMIN_PASSWORD=dev-password uvicorn afterglow.main:app --reload
```

在另一个终端运行测试套件与隐私检查：

```bash
. .venv/bin/activate
pytest -q
bash scripts/privacy_guard.sh
```

`afterglow/static/` 被跟踪，因此干净检出即可提供 SPA 并立即运行测试。修改 `frontend/src/` 下任何内容后，运行 `(cd frontend && npm ci && npm run build)` 并提交更新后的 `afterglow/static/`；CI 会重建前端，若跟踪产物与新构建不一致则失败。前端只调用相对的 `/api/v1` 与 API 返回的 `/media` 地址，并在本地生成二维码（无外部 CDN 或在线二维码服务）。契约细节见 `docs/2026-12-16-接口契约.md`（v1.4）。

## 许可证

本项目自有代码为 Apache-2.0（见 `LICENSE`）。源自 [Fussel](https://github.com/cbenning/fussel) 的部分保持 MIT License（见 `LICENSE-MIT` 与 `NOTICE`）；Fussel 隐私包 vendored 于 `third-party/fussel/` —— 钉版提交与映射见 `third-party/fussel/UPSTREAM.md`。
