# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T14 guards (R1-R6): reconcile policy, startup sweep, assembly, ZIP, docs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = os.environ.get("T11_NODE") or shutil.which("node") or "node"


# -- R1: gallery reconcile frontend behaviour -----------------------------


def test_r1_reconcile_frontend_behaviour():
    script = ROOT / "tests" / "t14_reconcile_behavior.cjs"
    result = subprocess.run(
        [NODE, str(script)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, (
        f"reconcile behaviour failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {
        "ok": True,
        "removed": [2],
        "updated": 1,
        "backoff": [21000, 30000],
    }
