# Fussel upstream mapping

Upstream: https://github.com/cbenning/fussel
Pinned commit: `7a6397bfda40f7c086a06f7fbd8bc599196d184e`
License: MIT (see ../../LICENSE-MIT). Imported 2026-12-16 for milestone T2a.

The vendored privacy package is installed as the top-level Python
package `fussel_privacy` (see `package-dir` in ../../pyproject.toml),
so `from fussel_privacy import remove_location` works after a plain
`pip install .`. The package body is unmodified upstream code; the
only change per file is the three-line attribution header. Internal
relative imports are upstream's own and needed no changes.

## File mapping

| Upstream path | Local path | Change |
| --- | --- | --- |
| fussel/generator/privacy/__init__.py | third-party/fussel/privacy/__init__.py | attribution header only |
| fussel/generator/privacy/avif.py | third-party/fussel/privacy/avif.py | attribution header only |
| fussel/generator/privacy/exif.py | third-party/fussel/privacy/exif.py | attribution header only |
| fussel/generator/privacy/files.py | third-party/fussel/privacy/files.py | attribution header only |
| fussel/generator/privacy/gif.py | third-party/fussel/privacy/gif.py | attribution header only |
| fussel/generator/privacy/jpeg.py | third-party/fussel/privacy/jpeg.py | attribution header only |
| fussel/generator/privacy/location.py | third-party/fussel/privacy/location.py | attribution header only |
| fussel/generator/privacy/png.py | third-party/fussel/privacy/png.py | attribution header only |
| fussel/generator/privacy/webp.py | third-party/fussel/privacy/webp.py | attribution header only |

Verification: each local file minus its three header lines is
byte-identical to the pinned upstream file (checked with `diff` at
import time).

## Upstream tests

Adapted copies live in ../../tests/third_party/. The upstream test
harness drives the full Fussel site generator, which is not vendored
in T2a (the gallery generator arrives in T3), so gallery-level
assertions were re-pointed at the privacy package's public functions
(`remove_location`, `copy_without_location`) while keeping the test
vectors and the assertions about published bytes. Per file:

| Upstream test | Local test | Adaptation |
| --- | --- | --- |
| tests/test_privacy_tags.py | tests/third_party/test_privacy_tags.py | import path only |
| tests/test_gps_vectors.py | tests/third_party/test_gps_vectors.py | vectors and byte assertions kept; gallery `process()` harness replaced with direct cleaner calls plus a resized-copy check mirroring the pipeline's variants; whole-run gallery upgrade/link tests excluded (they test the site generator's sweep, covered here by afterglow's own sweep tests) |
| tests/test_gps_privacy.py | tests/third_party/test_gps_privacy.py | gallery `process()` harness replaced with direct cleaner calls; `test_gps_is_published_when_enabled` excluded because afterglow locks GPS off with no enable switch; the byte-for-byte copy test asserts pixel identity through the cleaner (upstream's byte identity came from its gallery copy shortcut) |

## Sync policy

Keep the vendored package structurally identical to upstream so a
quarterly diff against cbenning/fussel stays small. Any local change
to a vendored file must be recorded in the table above with a
one-line reason and noted in the file header.
