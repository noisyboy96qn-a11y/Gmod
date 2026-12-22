#!/usr/bin/env python3
"""Append payload DEX files to an unsigned apktool-built APK."""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path


DEX_RE = re.compile(r"^classes(?:(\d+))?\.dex$")


def dex_number(name: str) -> int | None:
    match = DEX_RE.match(name)
    if not match:
        return None
    return int(match.group(1) or "1")


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit("usage: merge-brave-payload-dex.py BASE_UNSIGNED.apk PAYLOAD_APK OUTPUT.apk")

    base_apk, payload_apk, output_apk = map(Path, sys.argv[1:])
    if not base_apk.is_file() or not payload_apk.is_file():
        raise SystemExit("base or payload APK missing")

    with zipfile.ZipFile(base_apk, "r") as base, zipfile.ZipFile(payload_apk, "r") as payload:
        base_names = set(base.namelist())
        used = [dex_number(name) for name in base_names]
        used = [number for number in used if number is not None]
        if not used:
            raise SystemExit("base APK has no classes.dex")
        next_number = max(used) + 1

        payload_dex = sorted(
            (name for name in payload.namelist() if dex_number(name) is not None),
            key=lambda name: dex_number(name) or 0,
        )
        if not payload_dex:
            raise SystemExit("payload APK has no DEX file")

        names_to_add = []
        for source_name in payload_dex:
            target_name = "classes.dex" if next_number == 1 else f"classes{next_number}.dex"
            while target_name in base_names:
                next_number += 1
                target_name = f"classes{next_number}.dex"
            names_to_add.append((source_name, target_name))
            base_names.add(target_name)
            next_number += 1

        output_apk.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_apk, "w") as output:
            for info in base.infolist():
                content = base.read(info.filename)
                output.writestr(info, content)
            for source_name, target_name in names_to_add:
                output.writestr(
                    target_name,
                    payload.read(source_name),
                    compress_type=zipfile.ZIP_DEFLATED,
                )

    with zipfile.ZipFile(output_apk, "r") as check:
        dex_names = sorted(
            (name for name in check.namelist() if dex_number(name) is not None),
            key=lambda name: dex_number(name) or 0,
        )
        if len(dex_names) <= len(used):
            raise SystemExit("payload DEX was not added")
        if not any(b"BraveAdblockBridge" in check.read(name) for name in dex_names):
            raise SystemExit("BraveAdblockBridge class not found in merged DEX")
    print("MERGED_DEX=" + ",".join(target for _, target in names_to_add))
    print("TOTAL_DEX=" + ",".join(dex_names))


if __name__ == "__main__":
    main()
