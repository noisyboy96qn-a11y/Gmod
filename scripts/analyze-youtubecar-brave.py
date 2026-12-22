#!/usr/bin/env python3
from pathlib import Path
import re, subprocess, sys

root = Path(sys.argv[1])
out = Path(sys.argv[2])
parts = []

def put(title, value):
    parts.append("\n===== " + title + " =====\n")
    parts.append(value if value.endswith("\n") else value + "\n")

apk = Path("YoutubeCar-v17 (1).apk")
for cmd in [["aapt","dump","badging",str(apk)]]:
    try: put("APK BADGING", subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT))
    except Exception as e: put("APK BADGING ERROR", str(e))

for rel in [
    "assets/player-bridge.js",
    "smali/com/otonoj1301/ytcar/ui/PlayerScreen.smali",
    "smali/com/otonoj1301/ytcar/ui/PlayerScreen$BrowserClient.smali",
    "smali/com/otonoj1301/ytcar/ui/PlaybackWebView.smali",
    "smali/com/otonoj1301/ytcar/media/PlaybackService.smali",
]:
    p=root/rel
    if p.exists():
        data=p.read_text(errors="replace")
        put(rel + f" ({len(data)} chars)", data[:350000])
    else:
        put(rel, "NOT FOUND")

# Show full Smali method blocks around existing host-based block and ad-skip logic.
for p in root.glob("smali*/com/otonoj1301/ytcar/**/*.smali"):
    try: data=p.read_text(errors="replace")
    except Exception: continue
    if not re.search(r"doubleclick|skip.?ads?|skipAd|ad.?skip|adsbygoogle|googlevideo", data, re.I):
        continue
    ls=data.splitlines()
    i=0
    while i < len(ls):
        if ls[i].startswith(".method "):
            j=next((k for k in range(i+1,len(ls)) if ls[k]==".end method"),None)
            if j is None: break
            block="\n".join(ls[i:j+1])
            if re.search(r"doubleclick|skip.?ads?|skipAd|ad.?skip|adsbygoogle|googlevideo",block,re.I):
                put(f"{p.relative_to(root)} METHOD {ls[i]}",block[:50000])
            i=j+1
        else:
            i+=1

out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("\n".join(parts), encoding="utf-8")
print(f"INTERNAL_REPORT={out}")
print(f"INTERNAL_REPORT_BYTES={out.stat().st_size}")
