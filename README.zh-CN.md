<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-lockup-dark.png">
    <img src="assets/logo-lockup-light.png" alt="追忆 Afterglow" width="420">
  </picture>
</p>

# 追忆 Afterglow

<p align="center"><strong>追忆 —— 让每个人的瞬间，汇聚成共同的回忆。</strong></p>

[English](README.md) | 简体中文

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Zangle-0/afterglow)](https://github.com/Zangle-0/afterglow/releases)
[![Docker Pulls](https://img.shields.io/docker/pulls/zangle/afterglow)](https://hub.docker.com/r/zangle/afterglow)
[![CI](https://github.com/Zangle-0/afterglow/actions/workflows/ci.yml/badge.svg)](https://github.com/Zangle-0/afterglow/actions/workflows/ci.yml)

为聚会而生的自托管扫码照片收集与实时墙：主持人创建活动、出示二维码，宾客扫码后用自己的手机上传照片和视频——无需账号、无需安装 App。照片落在你自己的服务器上，按活动、按宾客整理，经过元数据安全处理后出现在画廊与大屏上。


> [!IMPORTANT]
> 追忆把宾客的照片存在你自己的服务器上——它不是备份。请自己保留副本；备份脚本与恢复步骤见 [DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md#备份与恢复)。

## 状态：v0.14.1 —— 删除的照片会在数秒内从宾客画廊与大屏消失、大图库启动更快、ZIP 导出文件名对 Windows 安全、发版流水线校验（v0.14.0 为全仓代码审查的正确性与性能修复；v0.13.4 为可靠性与安全硬化：SQLite WAL 模式、安全响应头、按 IP 上传限流；v0.13.3 为竖屏照片、视频与实况照片在大图查看中完整显示；v0.13.2 为首次真实活动修复：HDR 视频、弱信号上传、主题大屏二维码、弹幕轨道；v0.13.0 含点赞、五套主题与主题音乐、存储看板、创建面板改版）

全链路已跑通：创建活动 → 扫码上传 → 分片断点续传 → 后台处理 → 画廊、大屏轮播与留言墙。发布渠道为 Docker Hub（`zangle/afterglow`，amd64 + arm64）与 GHCR 镜像，以及本仓库的 compose 文件。运维细节（反向代理、备份、升级、故障排查、验证范围）见 [DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md)。

## 截图

取自本地实例，全部使用合成演示数据。

![宾客流程 — 扫码、上传、浏览照片墙](assets/guest-flow.gif)
*宾客全流程：扫码进入、选照片上传、照片实时上墙。免注册、免装 App。*

![宾客画廊（手机宽）](assets/screenshots/guest-gallery-mobile.png)
*宾客画廊：瀑布流照片与点赞、留言卡、上传者筛选。*

![上传队列](assets/screenshots/upload-queue.png)
*上传队列：逐文件进度、处理状态与重试。*

![大屏轮播](assets/screenshots/big-screen.png)
*大屏轮播：弹幕留言、二维码角标、点赞数与控制按钮。*

![主持人后台](assets/screenshots/host-admin.png)
*主持人后台：邀请二维码、主题与音乐设置、审核与 ZIP 打包导出。*

![创建活动](assets/screenshots/create-event.png)
*创建活动：分组面板、主题色卡与按主题绑定的音乐。*

## 功能

- **扫码上传、免账号** —— 宾客扫码、填昵称即可上传；单个二维码按访问方式（局域网/公网）自动适配。
- **断点续传** —— 256 KB 分片、字节进度、停滞检测与自动重试；处理中占位卡就绪后原地变成照片，新照片实时上墙不用刷新。
- **画廊与大图** —— 顶部主图轮播、瀑布流网格、大图渐进加载、滑动切换、双指缩放与全屏，实况照片打开自动播放一遍。
- **大屏轮播** —— 照片轮播带进度条与滑动切换，视频只在画廊里看；留言以弹幕飘过大屏（默认开启，可关闭）。
- **实况照片** —— Android Motion Photo（含新版 Container 格式）可在画廊播放，已用 Pixel 真机文件验证。iPhone Live Photo 配对为实验性功能：iOS 网页选图只发送静帧，宾客须在「文件」App 中把照片与同名 MOV 一起上传；配对按同主名、拍摄时间相差 10 秒内匹配，任意到达顺序均可。真机 MOV 终验尚未完成——iPhone 动效请按尽力而为理解，Android 为正式支持路径。
- **默认隐私** —— 原文件永不静态暴露；发布图默认剥离 GPS 与设备元数据（严格白名单），活动创建时可关、创建后不可改。HEIC 转 JPEG，视频转 720p 预览。存储布局 v2 使用可读的 `<日期>-<活动名>/` 目录，含 `.event.json`、平铺原图与可删的 `.published` 缓存 / `.partial` 目录；旧布局启动时自动迁移。
- **主持人工具** —— 审核删除/恢复（可撤销）、精选、归档、按上传者打包 ZIP、原文件下载、统计。
- **双语界面** —— 英文与简体中文，跟随浏览器语言，取不到时默认英文。
- **自托管单容器** —— FastAPI + SQLite + React 单页前端打进一个 Docker 镜像，配置与上传分两个宿主目录。

## 快速开始

预构建的多架构镜像（amd64 + arm64）已发布在 Docker Hub：
[`zangle/afterglow`](https://hub.docker.com/r/zangle/afterglow)。
只需 Docker Engine 与 Compose v2，不用克隆、不用构建。

建一个目录，把下面这段存为 `docker-compose.yml`：

```yaml
services:
  afterglow:
    image: docker.io/zangle/afterglow:latest
    # 以你自己的用户运行，挂载目录才可写。10001 是镜像内置用户；
    # 若 `id -u` 输出不同，按实际值设 AFTERGLOW_UID/GID。
    user: "${AFTERGLOW_UID:-10001}:${AFTERGLOW_GID:-10001}"
    restart: unless-stopped
    ports:
      - "8000:8000"
    environment:
      ADMIN_PASSWORD: "change-me-please"
      # 可选：现场二维码用的局域网地址
      # LAN_BASE_URL: "http://192.168.1.10:8000"
      # 可选：公网可达时填公网地址
      # PUBLIC_BASE_URL: "https://photos.example.com"
    volumes:
      - ./config:/app/config
      - ./data:/app/data
```

然后建两个数据目录并启动：

```bash
mkdir -p config data
docker compose up -d
curl -fsS http://127.0.0.1:8000/healthz
```

健康响应为 `{"status":"ok","ffmpeg":true,"libx264":true}`。打开
`http://<你的主机>:8000/admin`，用 `ADMIN_PASSWORD` 登录，建活动、
展示二维码。宾客页在 `/e/<event_id>`，大屏在 `/e/<event_id>/screen`。

想锁定版本就把 `latest` 换成版本标签，如
`docker.io/zangle/afterglow:0.12.0`。数据在 `./config`（数据库）与
`./data`（上传文件）。想从源码构建：克隆本仓库后
`docker compose up -d --build`。HTTPS 反向代理、备份恢复与升级见
[DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md)。

## 配置

| 变量 | 必填 | 含义 |
| --- | --- | --- |
| `ADMIN_PASSWORD` | 是 | 主持人后台口令（请随机生成）。 |
| `LAN_BASE_URL` | 否 | 现场二维码指向的局域网地址。 |
| `PUBLIC_BASE_URL` | 否 | 公网 HTTPS 地址；当前访问域名与它一致时二维码标「公网」。 |
| `TRUSTED_PROXY_CIDRS` | 否 | 可信反代的 CIDR 列表（逗号分隔）；空＝永不信任 `X-Forwarded-For`；同机 Lucky 反代可填 `127.0.0.1/32`。 |
| `ADMIN_SESSION_DAYS` | 否 | 主持人与活动 Cookie 有效期天数（默认 `30`）；v2 签名 Cookie 到期自动失效。 |
| `COOKIE_SECURE` | 否 | `auto`（默认：`PUBLIC_BASE_URL` 为 https 时加 Secure）、`true` 或 `false`，管理员与活动 Cookie 同规则。 |
| `MAX_OPEN_SESSIONS_PER_EVENT` | 否 | 每活动未完成上传会话数上限（默认 `32`），超限回 429 `too_many_uploads`。 |
| `MAX_INFLIGHT_MB_PER_EVENT` | 否 | 每活动未完成会话声明总量上限 MB（默认 `2048`）。 |
| `PORT` | 否 | Compose 宿主监听端口（默认 `8000`）；数值非法或越界时启动即报错并点名变量与值。 |
| `MAX_UPLOAD_MB` | 否 | 单张照片上限 MB（默认 `25`）。 |
| `MAX_VIDEO_MB` | 否 | 单个视频上限 MB（默认 `500`）。 |
| `CONFIG_DIR` / `UPLOAD_DIR` | 否 | 配置目录（数据库 + `afterglow.env`）/ 上传目录，默认 `./config`、`./data`。 |
| `AFTERGLOW_UID` / `AFTERGLOW_GID` | 否 | 容器运行的宿主 uid/gid（Compose 默认 `10001`，即镜像内置用户；若挂载目录属于你本人，改为你的宿主 uid/gid）。 |
| `AFTERGLOW_TAG` | 否 | Hub 镜像标签（默认 `latest`）。 |

完整参考（含旧 `DATA_DIR` 兼容行为）见 [DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md#配置)。

## 已知限制

- HDR（HLG/PQ）视频的 SDR 预览可能发灰。
- 单一共享的主持人口令；`/admin` 请放在局域网或 TLS 之后。
- 限速为进程内尽力而为，面向单容器部署。
- 仅 Docker/Compose 分发；ZIP 导出为单个压缩包。

## 开发

Python 3.12+、Node 20+、带 libx264 的 ffmpeg。

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
(cd frontend && npm ci && npm run build)
pytest -q
```

`afterglow/static/` 已入仓跟踪，前端改动后须重建并提交（CI 会校验）。接口契约见工作区 `docs/`（v1.6）。

## 许可证

本项目自有代码为 Apache-2.0（见 `LICENSE`）。源自 [Fussel](https://github.com/cbenning/fussel) 的部分保留 MIT 许可（见 `LICENSE-MIT` 与 `NOTICE`）。

---

追忆 Afterglow 是 [Zangle Lab](https://lab.zangle.fun/) 的项目——小软件，诚实标注。
