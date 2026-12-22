#!/usr/bin/env python3
"""Apply only the requested personal UI changes to untouched YouTubeCar v17."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

def fail(message):
    raise SystemExit("PATCH_ERROR: " + message)

def read(path):
    return path.read_text(encoding="utf-8")

def xml_ok(path, data):
    try:
        ET.fromstring(data)
    except ET.ParseError as exc:
        fail(f"invalid XML in {path}: {exc}")

def patch_bookmarks(root):
    path = root / "res/layout/player.xml"
    if not path.is_file():
        fail("player.xml not found")
    lines = read(path).splitlines()
    grid = [i for i, s in enumerate(lines) if '<GridView android:id="@id/bookmark_list"' in s]
    spacer = [i for i, s in enumerate(lines) if '<Space android:layout_width="12.0dip"' in s]
    pane = [i for i, s in enumerate(lines) if '<FrameLayout android:id="@id/bookmark_qr_panel"' in s]
    if [len(grid), len(spacer), len(pane)] != [1, 1, 1]:
        fail(f"unexpected bookmark layout: grid/spacer/pane={len(grid)}/{len(spacer)}/{len(pane)}")
    g = lines[grid[0]]
    if 'android:layout_width="0.0dip"' not in g or 'android:layout_weight="1.0"' not in g:
        fail("bookmark grid differs from original v17")
    lines[grid[0]] = g.replace('android:layout_width="0.0dip"', 'android:layout_width="fill_parent"', 1).replace(' android:layout_weight="1.0"', '', 1)
    sidx, pidx = spacer[0], pane[0]
    lines.pop(sidx)
    if sidx < pidx:
        pidx -= 1
    p = lines[pidx]
    if 'android:layout_height="fill_parent"' not in p:
        fail("bookmark QR panel height differs from original v17")
    p = p.replace('<FrameLayout android:id="@id/bookmark_qr_panel"', '<FrameLayout android:id="@id/bookmark_qr_panel" android:visibility="gone"', 1)
    p = p.replace('android:layout_height="fill_parent"', 'android:layout_height="0.0dip"', 1)
    lines[pidx] = p
    out = "\n".join(lines) + "\n"
    xml_ok(path, out)
    if 'android:layout_width="fill_parent"' not in lines[grid[0]] or 'android:visibility="gone"' not in p:
        fail("bookmark panel/grid verification failed")
    path.write_text(out, encoding="utf-8")
    print("PATCH_OK: hidden 'Chưa chọn ảnh' panel; bookmark grid expanded; saved bookmarks preserved")

def patch_author_and_donate(root, portrait):
    layout = root / "res/layout/phone_home.xml"
    if not layout.is_file():
        fail("phone_home.xml not found")
    lines = read(layout).splitlines()
    name = [i for i, s in enumerate(lines) if 'android:text="Lê Tiến Đạt"' in s]
    email = [i for i, s in enumerate(lines) if "Kangsura90@gmail.com" in s]
    if len(name) != 1 or len(email) != 1:
        fail(f"expected one author name/email; found {len(name)}/{len(email)}")
    for i in sorted(name + email, reverse=True):
        if "<TextView" not in lines[i]:
            fail("author label is not a standalone TextView")
        del lines[i]
    thumb = [i for i, s in enumerate(lines) if 'android:id="@id/author_qr_thumb"' in s]
    if len(thumb) != 1:
        fail(f"expected one Donate image; found {len(thumb)}")
    s = lines[thumb[0]]
    if 'android:clickable="true"' not in s:
        fail("Donate image click attribute differs from original v17")
    s = s.replace('android:clickable="true"', 'android:clickable="false"', 1)
    s = s.replace('android:focusable="true"', 'android:focusable="false"', 1)
    s = s.replace(' android:foreground="?selectableItemBackground"', '', 1)
    s = s.replace('android:contentDescription="QR"', 'android:contentDescription="@null" android:importantForAccessibility="no"', 1)
    lines[thumb[0]] = s
    out = "\n".join(lines) + "\n"
    xml_ok(layout, out)
    if 'android:clickable="true"' in lines[thumb[0]]:
        fail("Donate image still clickable in XML")
    layout.write_text(out, encoding="utf-8")

    # Remove only the runtime OnClickListener lookup/registration for the Donate image.
    helpers = list(root.glob("smali*/com/otonoj1301/ytcar/mod/MediaButtonHelper.smali"))
    if len(helpers) != 1:
        fail(f"expected one MediaButtonHelper; found {len(helpers)}")
    helper = helpers[0]
    a = read(helper).splitlines()
    headers = [i for i, s in enumerate(a) if s.startswith(".method ") and "bindSettingsEntry(Landroid/app/Activity;)V" in s]
    if len(headers) != 1:
        fail("bindSettingsEntry method missing or ambiguous")
    start = headers[0]
    end = next((i for i in range(start + 1, len(a)) if a[i] == ".end method"), None)
    if end is None:
        fail("bindSettingsEntry terminator missing")
    lookup = [i for i in range(start, end) if 'const-string v1, "author_qr_thumb"' in a[i]]
    label = [i for i in range(start, end) if a[i].strip() == ":cond_3"]
    if len(lookup) != 1 or len(label) != 1 or label[0] <= lookup[0]:
        fail("Donate click-listener block differs from inspected original v17")
    del a[lookup[0]:label[0]]
    end2 = next((i for i in range(start + 1, len(a)) if a[i] == ".end method"), None)
    method = "\n".join(a[start:end2])
    if "author_qr_thumb" in method or "MediaButtonHelper$2" in method:
        fail("Donate zoom listener remains in bytecode")
    if "bindCarMicSetting(Landroid/app/Activity;)V" not in method:
        fail("unrelated car microphone settings binding was not preserved")
    helper.write_text("\n".join(a) + "\n", encoding="utf-8")

    image_path = root / "res/drawable-nodpi/author_donate_qr.jpg"
    if not image_path.is_file():
        fail("original Donate thumbnail drawable not found")
    try:
        from PIL import Image
    except ImportError:
        fail("Pillow missing")
    with Image.open(portrait) as src:
        if src.width < 128 or src.height < 128:
            fail(f"portrait avatar too small: {src.size}")
        image = src.convert("RGB")
        image.thumbnail((320, 320), Image.Resampling.LANCZOS)
        image.save(image_path, format="JPEG", quality=92, optimize=True, progressive=True, subsampling=0)
        size = image.size
    check = read(layout)
    if "Lê Tiến Đạt" in check or "Kangsura90@gmail.com" in check:
        fail("author name/email remains")
    if 'android:id="@id/author_qr_thumb"' not in check or 'android:clickable="false"' not in check:
        fail("Donate thumbnail touch-lock failed")
    print(f"PATCH_OK: portrait avatar {size[0]}x{size[1]}; no tap-to-enlarge listener; author labels removed")

def main():
    if len(sys.argv) != 3:
        fail("usage: patch-youtubecar-v17-personal.py decoded-dir portrait")
    root, portrait = Path(sys.argv[1]), Path(sys.argv[2])
    manifest_path = root / "AndroidManifest.xml"
    if not manifest_path.is_file() or not portrait.is_file():
        fail("decoded APK or portrait is missing")
    original_manifest = read(manifest_path)
    if original_manifest.count("com.wazemod.api.action.") != 2:
        fail("source is not the untouched original v17 APK with original Waze integration")
    patch_bookmarks(root)
    patch_author_and_donate(root, portrait)
    if read(manifest_path) != original_manifest:
        fail("manifest changed unexpectedly")
    print("PATCH_OK: original Waze/app integrations preserved; only requested UI edits applied")

if __name__ == "__main__":
    main()
