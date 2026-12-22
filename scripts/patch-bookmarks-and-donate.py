#!/usr/bin/env python3
"""Patch YouTubeCar bookmark defaults, favicon rendering and Donate thumbnail interaction."""
from pathlib import Path
import re
import sys


def die(message: str) -> None:
    raise SystemExit("PATCH_ERROR: " + message)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def patch_donate_thumbnail(decoded: Path) -> None:
    layout = decoded / "res/layout/phone_home.xml"
    if not layout.is_file():
        die("phone_home.xml not found")
    lines = read(layout).splitlines()
    matches = [i for i, line in enumerate(lines) if 'android:id="@id/author_qr_thumb"' in line]
    if len(matches) != 1:
        die(f"expected one author Donate thumbnail, found {len(matches)}")
    i = matches[0]
    line = lines[i]
    if 'android:clickable="true"' not in line:
        die("Donate thumbnail no longer has expected clickable=true source")
    line = line.replace('android:clickable="true"', 'android:clickable="false"', 1)
    line = line.replace('android:focusable="true"', 'android:focusable="false"', 1)
    line = line.replace(' android:foreground="?selectableItemBackground"', '', 1)
    line = line.replace('android:contentDescription="QR"', 'android:contentDescription="@null" android:importantForAccessibility="no"', 1)
    lines[i] = line
    write(layout, "\n".join(lines) + "\n")
    print("PATCH_OK: Donate portrait remains visible but is not tappable/focusable; no zoom preview can open from it.")


def patch_bookmark_store(decoded: Path) -> None:
    candidates = list(decoded.glob("smali*/com/otonoj1301/ytcar/ui/BookmarkStore.smali"))
    if len(candidates) != 1:
        die(f"expected one BookmarkStore.smali, found {len(candidates)}")
    path = candidates[0]
    text = read(path)
    signature = ".method public constructor <init>(Landroid/content/Context;)V"
    method_start = text.find(signature)
    if method_start < 0:
        die("BookmarkStore constructor not found")
    method_end = text.find(".end method", method_start)
    if method_end < 0:
        die("BookmarkStore constructor end marker not found")
    block = text[method_start:method_end + len(".end method")]
    if "youtube_music_google_initialized" in block:
        print("PATCH_SKIP: bookmark migration already present")
        return
    # Keep a stable reference to constructor 'this'. The original method reuses p0
    # as an Editor register in the Facebook migration branch before reaching :cond_6.
    locals_lines = [line.strip() for line in block.splitlines() if line.strip().startswith(".locals ")]
    if locals_lines != [".locals 8"]:
        die("BookmarkStore constructor local-register baseline changed")
    if block.count("    .locals 8") != 1:
        die("could not reserve a stable constructor register")
    block = block.replace("    .locals 8", "    .locals 9", 1)
    super_call = "    invoke-direct {p0}, Ljava/lang/Object;-><init>()V"
    if block.count(super_call) != 1:
        die("BookmarkStore constructor superclass call changed")
    block = block.replace(super_call, super_call + chr(10) + "    move-object v8, p0", 1)

    marker = "    :cond_6" + chr(10) + "    return-void" + chr(10) + ".end method"
    if block.count(marker) != 1:
        die("BookmarkStore constructor migration insertion point changed")
    migration = '''    :cond_6
    # One-time migration: add the two requested bookmarks without resetting saved entries.
    const-string v0, "youtube_music_google_initialized"
    const/4 v1, 0x0
    invoke-interface {p1, v0, v1}, Landroid/content/SharedPreferences;->getBoolean(Ljava/lang/String;Z)Z
    move-result v2
    if-nez v2, :cond_7

    # Restore constructor 'this': the source constructor can overwrite p0 with an Editor.
    move-object p0, v8

    # save() de-duplicates by URL and prepends, so save Google first, then YouTube Music.
    const-string v2, "Google"
    const-string v4, "https://www.google.com/"
    invoke-virtual {p0, v2, v4}, Lcom/otonoj1301/ytcar/ui/BookmarkStore;->save(Ljava/lang/String;Ljava/lang/String;)Z

    const-string v2, "YouTube Music"
    const-string v4, "https://music.youtube.com/"
    invoke-virtual {p0, v2, v4}, Lcom/otonoj1301/ytcar/ui/BookmarkStore;->save(Ljava/lang/String;Ljava/lang/String;)Z

    invoke-interface {p1}, Landroid/content/SharedPreferences;->edit()Landroid/content/SharedPreferences$Editor;
    move-result-object v2
    const/4 v3, 0x1
    invoke-interface {v2, v0, v3}, Landroid/content/SharedPreferences$Editor;->putBoolean(Ljava/lang/String;Z)Landroid/content/SharedPreferences$Editor;
    move-result-object v2
    invoke-interface {v2}, Landroid/content/SharedPreferences$Editor;->apply()V

    :cond_7
    return-void
.end method'''
    block2 = block.replace(marker, migration, 1)
    # Verify the 'this' register is saved and restored before any BookmarkStore call.
    if "move-object v8, p0" not in block2 or "move-object p0, v8" not in block2:
        die("BookmarkStore constructor instance-register preservation failed")
    write(path, text[:method_start] + block2 + text[method_end + len(".end method"):])
    print("PATCH_OK: bookmark migration preserves constructor instance register and existing saved entries.")


def patch_favicon_loader(decoded: Path) -> None:
    candidates = [p for p in decoded.rglob("*.smali") if p.name == "BookmarkFaviconLoader.smali"]
    if len(candidates) != 1:
        die(f"expected one BookmarkFaviconLoader.smali, found {[str(p) for p in candidates]}")
    path = candidates[0]
    text = read(path)
    headers = [
        line.strip() for line in text.splitlines()
        if line.startswith(".method") and "load(" in line and "ImageView;" in line
    ]
    if len(headers) != 1:
        die(f"expected one ImageView load method in {path}, found {headers}")
    signature = headers[0]
    method_start = text.find(signature)
    if method_start < 0:
        die("BookmarkFaviconLoader.load method header could not be located")
    method_end = text.find(".end method", method_start)
    if method_end < 0:
        die("BookmarkFaviconLoader.load end marker not found")
    block = text[method_start:method_end + len(".end method")]
    if "bookmark_youtube_music" in block or "bookmark_google" in block:
        print("PATCH_SKIP: custom bookmark favicon routing already present")
        return
    block2, count = re.subn(r"(?m)^    \.locals 2$", "    .locals 4", block, count=1)
    if count != 1:
        die(f"favicon loader local register declaration changed: {path}")
    marker = "    invoke-virtual {p2, p1}, Landroid/widget/ImageView;->setTag(Ljava/lang/Object;)V\n"
    if block2.count(marker) != 1:
        die(f"favicon loader tag insertion point changed in {path}")
    code = '''    invoke-virtual {p2, p1}, Landroid/widget/ImageView;->setTag(Ljava/lang/Object;)V

    # Render these two marks from packaged 1024px local assets, not tiny web favicons.
    const-string v0, "https://music.youtube.com"
    invoke-virtual {p1, v0}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z
    move-result v0
    if-eqz v0, :bookmark_check_google
    const-string v0, "bookmark_youtube_music"
    goto :bookmark_resolve_local_icon

    :bookmark_check_google
    const-string v0, "https://www.google.com"
    invoke-virtual {p1, v0}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z
    move-result v0
    if-eqz v0, :bookmark_network_favicon
    const-string v0, "bookmark_google"

    :bookmark_resolve_local_icon
    invoke-virtual {p2}, Landroid/widget/ImageView;->getContext()Landroid/content/Context;
    move-result-object v1
    invoke-virtual {v1}, Landroid/content/Context;->getResources()Landroid/content/res/Resources;
    move-result-object v2
    invoke-virtual {v1}, Landroid/content/Context;->getPackageName()Ljava/lang/String;
    move-result-object v1
    const-string v3, "drawable"
    invoke-virtual {v2, v0, v3, v1}, Landroid/content/res/Resources;->getIdentifier(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)I
    move-result v0
    if-lez v0, :bookmark_network_favicon
    invoke-virtual {p2, v0}, Landroid/widget/ImageView;->setImageResource(I)V
    return-void

    :bookmark_network_favicon
'''
    block2 = block2.replace(marker, code, 1)
    write(path, text[:method_start] + block2 + text[method_end + len(".end method"):])
    print("PATCH_OK: YouTube Music and Google use local high-resolution logos in both bookmark screens.")



def create_icons(decoded: Path, assets: Path) -> None:
    try:
        import cairosvg
    except ImportError:
        die("CairoSVG missing; workflow must install cairosvg")
    out = decoded / "res/drawable-nodpi"
    out.mkdir(parents=True, exist_ok=True)
    specs = {
        "bookmark_youtube_music": assets / "bookmark_youtube_music.svg",
        "bookmark_google": assets / "bookmark_google.svg",
    }
    for name, source in specs.items():
        if not source.is_file():
            die(f"logo asset missing: {source}")
        svg = read(source)
        if "<svg" not in svg or "</svg>" not in svg:
            die(f"invalid SVG asset: {source}")
        target = out / (name + ".png")
        cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(target), output_width=1024, output_height=1024)
        if target.stat().st_size < 2000:
            die(f"generated logo suspiciously small: {target}")
    print("PATCH_OK: generated 1024x1024 antialiased bookmark logos.")


def main() -> None:
    if len(sys.argv) != 3:
        die("usage: patch-bookmarks-and-donate.py decoded-dir assets-dir")
    decoded = Path(sys.argv[1])
    assets = Path(sys.argv[2])
    patch_donate_thumbnail(decoded)
    patch_bookmark_store(decoded)
    create_icons(decoded, assets)
    patch_favicon_loader(decoded)


if __name__ == "__main__":
    main()
