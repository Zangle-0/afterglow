# syntax=docker/dockerfile:1

FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

# Compile only the ffmpeg/ffprobe surface used by afterglow.video. The
# builder stays on the same Debian release as the runtime image so the
# resulting dynamic libc link matches. Sources, objects, and installs
# live in a BuildKit cache mount; the pin hashes are verified on every
# build before compilation.
FROM python:3.12-slim AS ffmpeg-builder

ARG TARGETARCH
ARG FFMPEG_VERSION=8.1.2
ARG FFMPEG_SHA256=464beb5e7bf0c311e68b45ae2f04e9cc2af88851abb4082231742a74d97b524c
ARG FFMPEG_URL=https://ffmpeg.org/releases/ffmpeg-8.1.2.tar.xz
ARG X264_COMMIT=b35605ace3ddf7c1a5d67a2eb553f034aef41d55
ARG X264_SHA256=6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224
ARG X264_URL=https://code.videolan.org/videolan/x264/-/archive/b35605ace3ddf7c1a5d67a2eb553f034aef41d55/x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.bz2

ENV DEBIAN_FRONTEND=noninteractive

RUN set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        bzip2 ca-certificates curl gcc g++ libc6-dev make pkg-config xz-utils zlib1g-dev; \
    if [ "$arch" = "amd64" ]; then \
        apt-get install -y --no-install-recommends nasm; \
    fi; \
    rm -rf /var/lib/apt/lists/*

RUN --mount=type=cache,target=/var/cache/afterglow-ffmpeg,sharing=locked <<'EOF'
set -eux
arch="${TARGETARCH:-$(dpkg --print-architecture)}"
cache_root="/var/cache/afterglow-ffmpeg/$arch"
mkdir -p "$cache_root/src" /out

# ---- x264 (static libx264 only; no CLI) -------------------------------
x264_tar="$cache_root/src/x264-$X264_COMMIT.tar.bz2"
if [ ! -f "$x264_tar" ] || ! printf '%s  %s\n' "$X264_SHA256" "$x264_tar" | sha256sum -c - >/dev/null 2>&1; then
    curl -fsSL --connect-timeout 20 --retry 3 --retry-delay 2 "$X264_URL" -o "$x264_tar"
fi
printf '%s  %s\n' "$X264_SHA256" "$x264_tar" | sha256sum -c -

x264_src="$cache_root/x264-$X264_COMMIT-src"
x264_prefix="$cache_root/x264-install"
x264_args="--prefix=$x264_prefix --enable-static --disable-shared --disable-cli --enable-strip --disable-opencl --bit-depth=8 --chroma-format=420"
if [ ! -f "$x264_src/configure" ]; then
    rm -rf "$x264_src"
    mkdir -p "$x264_src"
    tar -xjf "$x264_tar" -C "$x264_src" --strip-components=1
fi
if [ ! -f "$x264_src/.afterglow-config" ] || [ "$(cat "$x264_src/.afterglow-config")" != "$x264_args" ]; then
    cd "$x264_src"
    rm -f .afterglow-built
    make distclean >/dev/null 2>&1 || true
    ./configure $x264_args
    printf '%s\n' "$x264_args" > .afterglow-config
fi
if [ ! -f "$x264_src/.afterglow-built" ] || [ ! -f "$x264_prefix/lib/libx264.a" ]; then
    cd "$x264_src"
    make -j"$(nproc)"
    make install
    touch .afterglow-built
fi

# ---- ffmpeg / ffprobe (minimal GPL build) ------------------------------
ffmpeg_tar="$cache_root/src/ffmpeg-$FFMPEG_VERSION.tar.xz"
if [ ! -f "$ffmpeg_tar" ] || ! printf '%s  %s\n' "$FFMPEG_SHA256" "$ffmpeg_tar" | sha256sum -c - >/dev/null 2>&1; then
    curl -fsSL --connect-timeout 20 --retry 3 --retry-delay 2 "$FFMPEG_URL" -o "$ffmpeg_tar"
fi
printf '%s  %s\n' "$FFMPEG_SHA256" "$ffmpeg_tar" | sha256sum -c -

ffmpeg_src="$cache_root/ffmpeg-$FFMPEG_VERSION-src"
ffmpeg_prefix="$cache_root/ffmpeg-install"
decoders="h264,hevc,vp8,vp9,av1,mpeg4,mpeg2video,mjpeg,prores,aac,aac_latm,mp3,mp3float,opus,vorbis,flac,alac,ac3,eac3,amrnb,amrwb,pcm_alaw,pcm_bluray,pcm_dvd,pcm_f16le,pcm_f24le,pcm_f32be,pcm_f32le,pcm_f64be,pcm_f64le,pcm_lxf,pcm_mulaw,pcm_s16be,pcm_s16be_planar,pcm_s16le,pcm_s16le_planar,pcm_s24be,pcm_s24daud,pcm_s24le,pcm_s24le_planar,pcm_s32be,pcm_s32le,pcm_s32le_planar,pcm_s64be,pcm_s64le,pcm_s8,pcm_s8_planar,pcm_sga,pcm_u16be,pcm_u16le,pcm_u24be,pcm_u24le,pcm_u32be,pcm_u32le,pcm_u8,pcm_vidc"
encoders="libx264,aac,mjpeg,png"
demuxers="mov,matroska,avi,mpegts,mpegps,image2,mjpeg,mp3,aac,flac,ogg,wav"
muxers="mov,mp4,matroska,avi,mpegts,mpeg1system,image2,mjpeg,mp3,adts,flac,ogg,wav"
parsers="aac,aac_latm,ac3,amr,av1,flac,h264,hevc,mjpeg,mpeg4video,mpegvideo,mpegaudio,opus,vorbis,vp8,vp9"
filters="scale,format,fps,transpose,crop,pad,setsar,setdar,aresample"
bsfs="aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb,extract_extradata"
ffmpeg_args="--prefix=$ffmpeg_prefix --disable-everything --disable-autodetect --disable-network --disable-doc --disable-debug --disable-ffplay --disable-avdevice --enable-small --enable-gpl --enable-libx264 --enable-zlib --enable-static --disable-shared --enable-protocol=file --enable-decoder=$decoders --enable-encoder=$encoders --enable-demuxer=$demuxers --enable-muxer=$muxers --enable-parser=$parsers --enable-filter=$filters --enable-bsf=$bsfs --extra-cflags=-I$x264_prefix/include --extra-ldflags=-L$x264_prefix/lib --pkg-config-flags=--static"

if [ ! -f "$ffmpeg_src/configure" ]; then
    rm -rf "$ffmpeg_src"
    mkdir -p "$ffmpeg_src"
    tar -xJf "$ffmpeg_tar" -C "$ffmpeg_src" --strip-components=1
fi
if [ ! -f "$ffmpeg_src/.afterglow-config" ] || [ "$(cat "$ffmpeg_src/.afterglow-config")" != "$ffmpeg_args" ]; then
    cd "$ffmpeg_src"
    rm -f .afterglow-built
    make distclean >/dev/null 2>&1 || true
    PKG_CONFIG_PATH="$x264_prefix/lib/pkgconfig" ./configure $ffmpeg_args
    printf '%s\n' "$ffmpeg_args" > .afterglow-config
fi
if [ ! -f "$ffmpeg_src/.afterglow-built" ] || [ ! -x "$ffmpeg_prefix/bin/ffmpeg" ] || [ ! -x "$ffmpeg_prefix/bin/ffprobe" ]; then
    cd "$ffmpeg_src"
    make -j"$(nproc)"
    make install
    touch .afterglow-built
fi

strip --strip-all "$ffmpeg_prefix/bin/ffmpeg" "$ffmpeg_prefix/bin/ffprobe"
install -m 0755 "$ffmpeg_prefix/bin/ffmpeg" /out/ffmpeg
install -m 0755 "$ffmpeg_prefix/bin/ffprobe" /out/ffprobe
/out/ffmpeg -hide_banner -version | head -n 3
EOF

FROM python:3.12-slim

ARG VERSION=0.14.0
ARG SOURCE_URL=""
ARG FFMPEG_VERSION=8.1.2
ARG X264_COMMIT=b35605ace3ddf7c1a5d67a2eb553f034aef41d55

LABEL org.opencontainers.image.title="追忆 Afterglow" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="Apache-2.0 AND MIT AND GPL-2.0-or-later" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.description="Self-hosted QR photo collection and live wall for gatherings." \
      org.afterglow.ffmpeg.version="${FFMPEG_VERSION}" \
      org.afterglow.x264.commit="${X264_COMMIT}"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CONFIG_DIR=/app/config \
    UPLOAD_DIR=/app/data \
    PORT=8000

WORKDIR /app

# Stripped minimal GPL binaries built from pinned sources above.
COPY --from=ffmpeg-builder /out/ffmpeg /out/ffprobe /usr/local/bin/

# Dependencies first, source second: code-only changes reuse the
# dependency layer instead of reinstalling every package.
COPY pyproject.toml README.md ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-compile $(python -c "import tomllib; print(' '.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))") \
    && find /usr/local/lib/python3.12/site-packages -type d -name __pycache__ -prune -exec rm -rf {} +

COPY afterglow ./afterglow
COPY --from=frontend /app/afterglow/static ./afterglow/static
COPY third-party ./third-party

RUN pip install --no-cache-dir --no-compile --no-deps . \
    && python -m pip uninstall -y pip setuptools wheel \
    && rm -rf /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.12 \
              /app/build /app/afterglow.egg-info \
    && find /app /usr/local/lib/python3.12 -type d -name __pycache__ -prune -exec rm -rf {} + \
    && find /app /usr/local/lib/python3.12 -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete \
    && mkdir -p /app/config /app/data \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000
VOLUME ["/app/config", "/app/data"]

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import json,os,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/healthz', timeout=4)); raise SystemExit(0 if d.get('status')=='ok' and d.get('ffmpeg') is True and d.get('libx264') is True else 1)" || exit 1

CMD ["sh", "-c", "uvicorn afterglow.main:app --host 0.0.0.0 --port ${PORT}"]
