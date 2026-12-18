# Bundled ffmpeg / libx264 binaries (T9)

The Docker image compiles two standalone GPL programs, `ffmpeg` and
`ffprobe`, in a build stage and copies only the stripped binaries into
the runtime image. No third-party source code or build artifacts are
vendored in this repository; this directory keeps the pinned upstream
coordinates and license texts that ship with the image.

## Pinned upstream sources

- **ffmpeg 8.1.2** — <https://ffmpeg.org/releases/ffmpeg-8.1.2.tar.xz>
  - SHA-256: `464beb5e7bf0c311e68b45ae2f04e9cc2af88851abb4082231742a74d97b524c`
- **x264** — commit `b35605ace3ddf7c1a5d67a2eb553f034aef41d55`
  - Archive: <https://code.videolan.org/videolan/x264/-/archive/b35605ace3ddf7c1a5d67a2eb553f034aef41d55/x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.bz2>
  - SHA-256: `6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224`
  - This commit is the tip of the upstream `stable` branch. Its commit
    archive has a different top-level directory than the moving
    `x264-stable.tar.bz2` archive (SHA-256
    `740126cb48549ca4e2f09b4ae13beed592d5b54744044e38f28662fd96d0ba56`),
    so the checksum above is for the pinned commit archive actually
    downloaded by the Dockerfile.

The Dockerfile verifies both SHA-256 digests before compiling and fails
the build on any mismatch. It never falls back to an apt-installed
ffmpeg.

## Build surface

The builder stage compiles only the codecs, containers, filters, parsers,
and protocols used by the application's media pipeline:

- Decoders: `h264`, `hevc`, `vp8`, `vp9`, `av1` (native), `mpeg4`,
  `mpeg2video`, `mjpeg`, `prores`; `aac`, `aac_latm`, `mp3`, `opus`,
  `vorbis`, `flac`, `alac`, `ac3`, `eac3`, `amr`, and PCM.
- Encoders: `libx264`, `aac`, `mjpeg`, `png`.
- Containers: `mov`/MP4/M4A, `matroska`, `avi`, `mpegts`, `mpegps`,
  `image2`, `mp3`, raw AAC (`adts`), `flac`, `ogg`, `wav`; MP4 and
  `image2` output.
- Filters: `scale`, `format`, `fps`, `transpose`, `crop`, `pad`,
  `setsar`, `setdar`, `aresample`.
- The builder installs `zlib1g-dev` and enables `--enable-zlib` because
  ffmpeg's PNG encoder needs deflate support.

Both architectures build from the same recipe. On amd64 the builder
installs `nasm` for x264/ffmpeg assembly; on arm64 it uses the system
`gas` assembler. The downloaded archives, configured source trees, and
object files live in a BuildKit cache mount so repeated builds reuse
them.

## Licensing

`ffmpeg` is configured with `--enable-gpl` and `--enable-libx264`, and
x264 is GPL-2.0-or-later. They are distributed as separate executables
alongside the Apache-2.0/MIT Afterglow application; the image metadata
records the combined licenses and pinned versions.

- `COPYING.GPLv2` — GNU GPL version 2 text from the ffmpeg source.
- `COPYING.GPLv3` — GNU GPL version 3 text from the ffmpeg source.
- `COPYING.x264` — GNU GPL version 2 text from the x264 source.
