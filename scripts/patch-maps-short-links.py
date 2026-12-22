#!/usr/bin/env python3
"""Add Google Maps short-link URLs to the clone's exported MapsActivity."""

from pathlib import Path
import xml.etree.ElementTree as ET

manifest = Path("decoded/AndroidManifest.xml")
if not manifest.is_file():
    raise SystemExit(f"Manifest not found: {manifest}")

ANDROID = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID)
name = f"{{{ANDROID}}}name"
scheme = f"{{{ANDROID}}}scheme"
host = f"{{{ANDROID}}}host"
exported = f"{{{ANDROID}}}exported"

tree = ET.parse(manifest)
root = tree.getroot()
application = root.find("application")
if application is None:
    raise SystemExit("AndroidManifest.xml has no application element")

activity = None
for candidate in application.findall("activity"):
    if candidate.attrib.get(name) == "com.google.android.maps.MapsActivity":
        activity = candidate
        break

if activity is None:
    raise SystemExit("Could not find com.google.android.maps.MapsActivity")
if activity.attrib.get(exported) != "true":
    raise SystemExit("MapsActivity is not exported; refusing unsafe manifest patch")

def supports(scheme_value: str) -> bool:
    for filt in activity.findall("intent-filter"):
        actions = [x.attrib.get(name) for x in filt.findall("action")]
        cats = [x.attrib.get(name) for x in filt.findall("category")]
        datas = filt.findall("data")
        if "android.intent.action.VIEW" not in actions:
            continue
        if "android.intent.category.DEFAULT" not in cats:
            continue
        if "android.intent.category.BROWSABLE" not in cats:
            continue
        if any(d.attrib.get(scheme) == scheme_value and
               d.attrib.get(host) == "maps.app.goo.gl" for d in datas):
            return True
    return False

added = []
for scheme_value in ("https", "http"):
    if supports(scheme_value):
        continue
    filt = ET.SubElement(activity, "intent-filter")
    ET.SubElement(filt, "action", {name: "android.intent.action.VIEW"})
    ET.SubElement(filt, "category", {name: "android.intent.category.DEFAULT"})
    ET.SubElement(filt, "category", {name: "android.intent.category.BROWSABLE"})
    ET.SubElement(filt, "data", {scheme: scheme_value, host: "maps.app.goo.gl"})
    added.append(scheme_value)

tree.write(manifest, encoding="utf-8", xml_declaration=True)

# Parse again and make sure the exact VIEW/BROWSABLE handler exists.
check = ET.parse(manifest).getroot()
check_app = check.find("application")
check_activity = next(
    (x for x in check_app.findall("activity") if x.attrib.get(name) == "com.google.android.maps.MapsActivity"),
    None
)
def check_supports(scheme_value: str) -> bool:
    for filt in check_activity.findall("intent-filter"):
        actions = [x.attrib.get(name) for x in filt.findall("action")]
        cats = [x.attrib.get(name) for x in filt.findall("category")]
        if "android.intent.action.VIEW" not in actions:
            continue
        if "android.intent.category.DEFAULT" not in cats or "android.intent.category.BROWSABLE" not in cats:
            continue
        if any(d.attrib.get(scheme) == scheme_value and d.attrib.get(host) == "maps.app.goo.gl"
               for d in filt.findall("data")):
            return True
    return False

if check_activity is None or not check_supports("https") or not check_supports("http"):
    raise SystemExit("Manifest validation failed: maps.app.goo.gl filters missing")
print("PATCH_OK: maps.app.goo.gl registered for HTTPS and HTTP.")
print("ADDED_SCHEMES:", ",".join(added) if added else "already present")
print("NOTE: Existing www.google.com/maps and geo handlers were preserved.")
