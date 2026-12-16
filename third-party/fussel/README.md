# Fussel-derived code

This directory holds code copied and adapted from Fussel
(https://github.com/cbenning/fussel), licensed under the MIT License
(see ../../LICENSE-MIT and ../../NOTICE).

Status: **the Fussel privacy package is vendored as of T2a.**
`privacy/` contains the nine files of `fussel/generator/privacy`
from pinned upstream commit
`7a6397bfda40f7c086a06f7fbd8bc599196d184e`, unmodified apart from a
three-line attribution header per file. It is installed as the
top-level package `fussel_privacy` (see `package-dir` in
../../pyproject.toml) and is what strips location data from every
photo afterglow publishes. See UPSTREAM.md for the per-file mapping
and the upstream-test adaptation notes.

Later milestones may vendor more of Fussel (the gallery generator
arrives in T3); each addition extends UPSTREAM.md.
