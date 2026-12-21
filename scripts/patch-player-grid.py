#!/usr/bin/env python3
"""Remove the unused QR side pane from the car bookmark screen and expand its grid."""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-player-grid.py decoded/res/layout/player.xml")

layout = Path(sys.argv[1])
if not layout.is_file():
    raise SystemExit(f"layout not found: {layout}")

text = layout.read_text(encoding="utf-8")
lines = text.splitlines()
grid_matches = [i for i, line in enumerate(lines) if '<GridView android:id="@id/bookmark_list"' in line]
space_matches = [i for i, line in enumerate(lines) if '<Space android:layout_width="12.0dip"' in line]
qr_matches = [i for i, line in enumerate(lines) if '<FrameLayout android:id="@id/bookmark_qr_panel"' in line]

if len(grid_matches) != 1 or len(space_matches) != 1 or len(qr_matches) != 1:
    raise SystemExit(
        "unexpected player.xml structure: "
        f"grid={len(grid_matches)}, spacer={len(space_matches)}, qr_panel={len(qr_matches)}"
    )

grid_i, space_i, qr_i = grid_matches[0], space_matches[0], qr_matches[0]

# The GridView already uses numColumns=auto_fit and a stable columnWidth.
# Give it the entire row so Android can calculate the number of columns from
# the full screen width without shrinking the existing application cards.
grid = lines[grid_i]
if 'android:layout_width="0.0dip"' not in grid or 'android:layout_weight="1.0"' not in grid:
    raise SystemExit("bookmark_list width/weight no longer matches expected baseline")
grid = grid.replace('android:layout_width="0.0dip"', 'android:layout_width="fill_parent"', 1)
grid = grid.replace(' android:layout_weight="1.0"', '', 1)
lines[grid_i] = grid

# Remove only the visual spacer. Keep a zero-size, GONE view hierarchy so the
# existing PlayerScreen lookups remain valid and cannot trigger a null crash.
lines.pop(space_i)
if space_i < qr_i:
    qr_i -= 1

qr = lines[qr_i]
qr = qr.replace(
    '<FrameLayout android:id="@id/bookmark_qr_panel"',
    '<FrameLayout android:id="@id/bookmark_qr_panel" android:visibility="gone"',
    1,
)
qr = qr.replace('android:layout_width="0.0dip"', 'android:layout_width="0.0dip"', 1)
qr = qr.replace('android:layout_height="fill_parent"', 'android:layout_height="0.0dip"', 1)
lines[qr_i] = qr

patched = "\n".join(lines) + "\n"
# Validate XML before saving.
ET.fromstring(patched)
if 'android:numColumns="auto_fit"' not in patched or 'android:columnWidth="132.0dip"' not in patched:
    raise SystemExit("auto-fit grid settings changed unexpectedly")
layout.write_text(patched, encoding="utf-8")
print("PATCH_OK: QR side pane hidden; bookmark grid expanded to full width; auto_fit retained.")
