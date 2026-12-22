#!/usr/bin/env python3
"""Patch the original Google Maps clone to receive shared location URLs.

Build trigger update: validate persistent signing bundle after user setup."""

from pathlib import Path
import xml.etree.ElementTree as ET

manifest = Path("decoded/AndroidManifest.xml")
if not manifest.is_file():
    raise SystemExit("Decoded AndroidManifest.xml was not found.")

ANDROID = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID)
A = lambda key: f"{{{ANDROID}}}{key}"

tree = ET.parse(manifest)
root = tree.getroot()
application = root.find("application")
if application is None:
    raise SystemExit("Manifest has no application element.")

# Keep the original MapsActivity and all original VIEW / geo handlers intact.
main_activity = next(
    (item for item in application.findall("activity")
     if item.attrib.get(A("name")) == "com.google.android.maps.MapsActivity"),
    None,
)
if main_activity is None or main_activity.attrib.get(A("exported")) != "true":
    raise SystemExit("Original exported MapsActivity was not found.")

receiver_name = "com.google.android.maps.ShareLinkActivity"
receiver = next(
    (item for item in application.findall("activity")
     if item.attrib.get(A("name")) == receiver_name),
    None,
)
if receiver is None:
    receiver = ET.SubElement(application, "activity", {
        A("name"): receiver_name,
        A("exported"): "true",
        A("excludeFromRecents"): "true",
        A("noHistory"): "true",
        A("launchMode"): "singleTop",
        A("theme"): "@android:style/Theme.Translucent.NoTitleBar",
    })

# Use a dedicated SEND filter. Do not add maps.app.goo.gl to any VIEW filter.
for old_filter in list(receiver.findall("intent-filter")):
    actions = [x.attrib.get(A("name")) for x in old_filter.findall("action")]
    types = [x.attrib.get(A("mimeType")) for x in old_filter.findall("data")]
    if "android.intent.action.SEND" in actions and "text/plain" in types:
        break
else:
    intent_filter = ET.SubElement(receiver, "intent-filter")
    ET.SubElement(intent_filter, "action", {
        A("name"): "android.intent.action.SEND"
    })
    ET.SubElement(intent_filter, "category", {
        A("name"): "android.intent.category.DEFAULT"
    })
    ET.SubElement(intent_filter, "data", {A("mimeType"): "text/plain"})

tree.write(manifest, encoding="utf-8", xml_declaration=True)

# Re-read and validate the exact share receiver.
check = ET.parse(manifest).getroot()
check_app = check.find("application")
check_receiver = next(
    (item for item in check_app.findall("activity")
     if item.attrib.get(A("name")) == receiver_name),
    None,
)
if check_receiver is None:
    raise SystemExit("ShareLinkActivity was not written.")
valid = False
for intent_filter in check_receiver.findall("intent-filter"):
    actions = [x.attrib.get(A("name")) for x in intent_filter.findall("action")]
    categories = [x.attrib.get(A("name")) for x in intent_filter.findall("category")]
    mime_types = [x.attrib.get(A("mimeType")) for x in intent_filter.findall("data")]
    if ("android.intent.action.SEND" in actions
            and "android.intent.category.DEFAULT" in categories
            and "text/plain" in mime_types):
        valid = True
        break
if not valid:
    raise SystemExit("ACTION_SEND text/plain filter validation failed.")

# Confirm we did not introduce a short-link VIEW filter.
for intent_filter in main_activity.findall("intent-filter"):
    actions = [x.attrib.get(A("name")) for x in intent_filter.findall("action")]
    hosts = [x.attrib.get(A("host")) for x in intent_filter.findall("data")]
    if "android.intent.action.VIEW" in actions and "maps.app.goo.gl" in hosts:
        raise SystemExit("Unexpected maps.app.goo.gl VIEW filter found on MapsActivity.")

print("PATCH_OK: dedicated ACTION_SEND text/plain receiver added.")
print("PRESERVED: Original MapsActivity VIEW, geo and navigation filters.")
print("UNCHANGED: No maps.app.goo.gl ACTION_VIEW handler added.")
