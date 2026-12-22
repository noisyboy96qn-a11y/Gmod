#!/usr/bin/env python3
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

root = Path(sys.argv[1])
manifest_path = root / "AndroidManifest.xml"
layout_path = root / "res/layout/phone_home.xml"
smali_path = root / "smali/com/otonoj1301/ytcar/MainActivity.smali"

ANDROID = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID)
A = lambda name: "{" + ANDROID + "}" + name

# Add visible package declarations for the supported Waze Mod variants.
tree = ET.parse(manifest_path)
manifest = tree.getroot()
queries = manifest.find("queries")
if queries is None:
    queries = ET.Element("queries")
    manifest.insert(0, queries)

existing_packages = {
    node.get(A("name"))
    for node in queries.findall("package")
}
for package in ("com.waze", "com.chisadin.wazemod", "com.chisadin.linhtinh"):
    if package not in existing_packages:
        ET.SubElement(queries, "package", {A("name"): package})

application = manifest.find("application")
if application is None:
    raise SystemExit("AndroidManifest.xml has no application element")

provider_name = "com.otonoj1301.ytcar.waze.WazeBackgroundInitProvider"
if not any(p.get(A("name")) == provider_name for p in application.findall("provider")):
    ET.SubElement(application, "provider", {
        A("name"): provider_name,
        A("authorities"): "com.ltdat.ytcar.wazebackground.init",
        A("exported"): "false",
        A("initOrder"): "100",
    })

activity_name = "com.otonoj1301.ytcar.waze.WazeBackgroundSettingsActivity"
if not any(a.get(A("name")) == activity_name for a in application.findall("activity")):
    ET.SubElement(application, "activity", {
        A("name"): activity_name,
        A("exported"): "false",
        A("screenOrientation"): "portrait",
        A("theme"): "@style/Theme.YTCar.Phone",
    })

tree.write(manifest_path, encoding="utf-8", xml_declaration=True)

# Add a row inside the existing Waze settings card.
layout = layout_path.read_text(encoding="utf-8")
needle = '<TextView android:text="@string/waze_display_preview" style="@style/PhonePermissionGroupTitle" />'
if layout.count(needle) != 1:
    raise SystemExit("Unexpected phone_home.xml Waze preview anchor count")

row = '''<LinearLayout android:orientation="vertical" android:focusable="true" android:clickable="true" android:foreground="?selectableItemBackground" android:onClick="openWazeBackgroundSettings" android:layout_width="fill_parent" android:layout_height="wrap_content" android:layout_marginTop="12.0dip" android:paddingTop="10.0dip" android:paddingBottom="10.0dip">
                            <TextView android:text="Waze Mod chạy ngầm" style="@style/PhonePermissionTitle" />
                            <TextView android:layout_marginTop="4.0dip" android:text="Tự mở Waze Mod khi vào YouTubeCar trên điện thoại hoặc Android Auto. Chỉ tự dừng phiên do YouTubeCar mở." style="@style/PhoneLead" />
                        </LinearLayout>
                        '''
layout = layout.replace(needle, row + needle, 1)
layout_path.write_text(layout, encoding="utf-8")

# Connect the row to a small native settings activity.
smali = smali_path.read_text(encoding="utf-8")
if "openWazeBackgroundSettings(Landroid/view/View;)V" in smali:
    raise SystemExit("MainActivity background settings click handler already exists")
method = '''
.method public openWazeBackgroundSettings(Landroid/view/View;)V
    .locals 2

    new-instance v0, Landroid/content/Intent;
    const-class v1, Lcom/otonoj1301/ytcar/waze/WazeBackgroundSettingsActivity;
    invoke-direct {v0, p0, v1}, Landroid/content/Intent;-><init>(Landroid/content/Context;Ljava/lang/Class;)V
    invoke-virtual {p0, v0}, Lcom/otonoj1301/ytcar/MainActivity;->startActivity(Landroid/content/Intent;)V

    return-void
.end method
'''
smali_path.write_text(smali.rstrip() + "\n" + method, encoding="utf-8")

# Validate the edited manifest and the new wiring before Apktool rebuilds.
ET.parse(manifest_path)
if "openWazeBackgroundSettings" not in layout_path.read_text(encoding="utf-8"):
    raise SystemExit("Waze settings row was not inserted")
if "WazeBackgroundSettingsActivity" not in smali_path.read_text(encoding="utf-8"):
    raise SystemExit("MainActivity click handler was not inserted")
print("WAZE_BACKGROUND_PATCH_OK")
