#!/usr/bin/env python3
"""Scan an extracted Mi Home React-Native plugin for Bluetooth commands.

Prints every UUID, every Bluetooth write/notify call and the code around it
so the power on/off characteristic + payload can be copied into the
integration options (ble_power_characteristic / *_payload).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PATTERNS = [
    re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"),
    re.compile(r"\b(?:0x)?(?:fe95|FE95)\b"),
    re.compile(r"write(?:WithoutResponse)?\s*\("),
    re.compile(r"(?:encryptMessage|decryptMessage|securityLock|setNotify|startNotify)"),
    re.compile(r"getCharacteristic\s*\(|getService\s*\("),
]


def main(root: str) -> None:
    files = [
        p
        for p in Path(root).rglob("*")
        if p.suffix in (".js", ".jsbundle", ".bundle", ".json") or p.name.endswith("bundle")
    ]
    if not files:
        print("no JS bundle found under", root)
        return
    for path in files:
        text = path.read_text("utf-8", errors="ignore")
        hits = set()
        for pat in PATTERNS:
            for m in pat.finditer(text):
                hits.add(m.start())
        if not hits:
            continue
        print(f"\n===== {path} ({len(hits)} hits) =====")
        last = -10_000
        for pos in sorted(hits):
            if pos - last < 300:
                continue
            last = pos
            snippet = text[max(0, pos - 250) : pos + 350].replace("\n", " ")
            print(f"--- @{pos}\n{snippet}\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "wx08zm_plugin")
