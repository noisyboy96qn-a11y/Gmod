#!/usr/bin/env python3
from pathlib import Path
import re, sys

root = Path(sys.argv[1])
out = Path(sys.argv[2])
lines = []

def add(title, body):
    lines.append("\n### " + title + "\n")
    lines.extend(body if isinstance(body, list) else [str(body)])

manifest = root / "AndroidManifest.xml"
add("PACKAGE / MANIFEST", manifest.read_text(errors="replace") if manifest.exists() else "MISSING")

smali_roots = list(root.glob("smali*"))
smali_files = [p for base in smali_roots for p in base.rglob("*.smali")]
patterns = re.compile(r"skip.?ads?|skipAd|ad.?skip|skip.?ad|advertis|youtube.?ad|ad.?block|adsbygoogle|doubleclick|googlevideo|onPageFinished|shouldInterceptRequest|evaluateJavascript|addJavascriptInterface|WebViewClient|WebChromeClient", re.I)
for title, files in [
    ("SMALI MATCHES", smali_files),
    ("WEBVIEW / BROWSER CLASSES", [p for p in smali_files if re.search(r"WebView|Browser|Player|Activity|Ad", str(p), re.I)]),
]:
    matches=[]
    for p in files:
        try: text=p.read_text(errors="replace")
        except Exception: continue
        if title == "SMALI MATCHES":
            for i,line in enumerate(text.splitlines(),1):
                if patterns.search(line):
                    matches.append(f"{p.relative_to(root)}:{i}: {line.strip()[:350]}")
        else:
            if re.search(r"WebView|WebViewClient|WebChromeClient|shouldInterceptRequest|onPageFinished|evaluateJavascript|loadUrl", text, re.I):
                methods=[x.strip() for x in text.splitlines() if x.startswith(".method ")]
                matches.append(f"{p.relative_to(root)} :: " + " | ".join(methods[:30]))
    add(title, matches[:2500] or ["(no matches)"])

for sub in ["assets", "res/raw", "res/xml", "res/values"]:
    base=root/sub
    if not base.exists(): continue
    matches=[]
    for p in base.rglob("*"):
        if not p.is_file() or p.stat().st_size>4_000_000: continue
        try: txt=p.read_text(errors="replace")
        except Exception: continue
        if patterns.search(txt):
            for i,line in enumerate(txt.splitlines(),1):
                if patterns.search(line):
                    matches.append(f"{p.relative_to(root)}:{i}: {line.strip()[:350]}")
    add("RESOURCE MATCHES " + sub, matches[:1500] or ["(no matches)"])

add("COUNTS", [
    f"smali roots: {len(smali_roots)}",
    f"smali files: {len(smali_files)}",
    f"JS/HTML files: {sum(1 for p in root.rglob('*') if p.is_file() and p.suffix.lower() in {'.js','.html','.htm'})}",
])

out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("\n".join(lines), encoding="utf-8")
print(f"ANALYSIS_REPORT={out}")
print(f"SMALI_FILES={len(smali_files)}")
print(f"REPORT_BYTES={out.stat().st_size}")
