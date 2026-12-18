<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-lockup-dark.png">
    <img src="assets/logo-lockup-light.png" alt="追忆 Afterglow" width="420">
  </picture>
</p>

# 追忆 Afterglow

[English](README.md) | 简体中文

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Zangle-0/afterglow)](https://github.com/Zangle-0/afterglow/releases)
[![Docker Pulls](https://img.shields.io/docker/pulls/zangle/afterglow)](https://hub.docker.com/r/zangle/afterglow)
[![CI](https://github.com/Zangle-0/afterglow/actions/workflows/ci.yml/badge.svg)](https://github.com/Zangle-0/afterglow/actions/workflows/ci.yml)

为聚会而生的自托管扫码照片收集与实时墙：主持人创建活动、出示二维码，宾客扫码后用自己的手机上传照片和视频——无需账号、无需安装 App。照片落在你自己的服务器上，按活动、按宾客整理，经过元数据安全处理后出现在画廊与大屏上。

> *追忆 Afterglow —— 大家的照片，一份共同的回忆。*

> [!IMPORTANT]
> 追忆把宾客的照片存在你自己的服务器上——它不是备份。请自己保留副本；备份脚本与恢复步骤见 [DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md#备份与恢复)。

## 状态：v0.10.0 —— 首个公开版本

全链路已跑通：创建活动 → 扫码上传 → 分片断点续传 → 后台处理 → 画廊、大屏轮播与留言墙。发布渠道为 Docker Hub（`zangle/afterglow`，amd64 + arm64）与 GHCR 镜像，以及本仓库的 compose 文件。运维细节（反向代理、备份、升级、故障排查、验证范围）见 [DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md)。

## 截图

取自本地实例，全部使用合成演示数据。

![宾客画廊（手机宽）](assets/screenshots/guest-gallery-mobile.png)
*宾客画廊：瀑布流照片/实况照片、留言、上传者筛选。*

![上传队列](assets/screenshots/upload-queue.png)
*上传队列：逐文件进度、处理状态与重试。*

![大屏轮播](assets/screenshots/big-screen.png)
*大屏轮播：二维码角标、进度条与控制按钮。*

![主持人后台](assets/screenshots/host-admin.png)
*主持人后台：二维码、统计、审核与 ZIP 打包导出。*

## 功能

- **扫码上传、免账号** —— 宾客扫码、填昵称即可上传；单个二维码按访问方式（局域网/公网）自动适配。
- **断点续传** —— 1MB 分片、字节进度、停滞检测与自动重试；处理中占位卡就绪后原地变成照片，新照片实时上墙不用刷新。
- **画廊与大图** —— 瀑布流网格、大图渐进加载、滑动切换、双指缩放与全屏，实况照片打开自动播放一遍。
- **大屏轮播** —— 照片轮播带进度条与滑动切换，视频只在画廊里看；留言一并上屏。
- **实况照片** —— 支持 Android Motion Photo 与 iPhone Live Photo 配对（同名、10 分钟内、两种到达顺序）。
- **默认隐私** —— 原文件永不静态暴露；发布图默认剥离 GPS 与设备元数据（严格白名单），活动创建时可关、创建后不可改。HEIC 转 JPEG，视频转 720p 预览。
- **主持人工具** —— 审核删除/恢复（可撤销）、精选、归档、按上传者打包 ZIP、原文件下载、统计。
- **自托管单容器** —— FastAPI + SQLite + React 单页前端打进一个 Docker 镜像，配置与上传分两个宿主目录。

## 快速开始

需要 Docker Engine（含 Compose v2）与 `git`。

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
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

把 `192.168.1.10` 换成你服务器的局域网地址。健康响应为 `{"status":"ok","ffmpeg":true,"libx264":true}`。打开 `http://<你的主机>:8000/admin`，用 `ADMIN_PASSWORD` 登录、创建活动、出示二维码。宾客入口是 `/e/<event_id>`，大屏是 `/e/<event_id>/screen`。

不想拉 Hub 镜像、从源码构建：`docker compose up -d --build`。锁定版本：在 `.env` 加 `AFTERGLOW_TAG=0.10.0`。数据在 `./config`（数据库）与 `./data`（上传）。HTTPS 反向代理、备份恢复与升级见 [DEPLOYMENT.zh-CN.md](DEPLOYMENT.zh-CN.md)。

## 配置

| 变量 | 必填 | 含义 |
| --- | --- | --- |
| `ADMIN_PASSWORD` | 是 | 主持人后台口令（请随机生成）。 |
| `LAN_BASE_URL` | 否 | 现场二维码指向的局域网地址。 |
| `PUBLIC_BASE_URL` | 否 | 公网 HTTPS 地址；当前访问域名与它一致时二维码标「公网」。 |
| `PORT` | 否 | Compose 宿主监听端口（默认 `8000`）。 |
| `MAX_UPLOAD_MB` | 否 | 单张照片上限 MB（默认 `25`）。 |
| `MAX_VIDEO_MB` | 否 | 单个视频上限 MB（默认 `500`）。 |
| `CONFIG_DIR` / `UPLOAD_DIR` | 否 | 配置目录（数据库 + `afterglow.env`）/ 上传目录，默认 `./config`、`./data`。 |
| `AFTERGLOW_UID` / `AFTERGLOW_GID` | 否 | 容器运行的宿主 uid/gid（默认 `10001`）。 |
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

`afterglow/static/` 已入仓跟踪，前端改动后须重建并提交（CI 会校验）。接口契约见工作区 `docs/`（v1.4）。

## 许可证

本项目自有代码为 Apache-2.0（见 `LICENSE`）。源自 [Fussel](https://github.com/cbenning/fussel) 的部分保留 MIT 许可（见 `LICENSE-MIT` 与 `NOTICE`）。
