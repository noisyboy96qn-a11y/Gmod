#!/usr/bin/env python3
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

root = Path(sys.argv[1])
manifest_path = root / "AndroidManifest.xml"
layout_path = root / "res/layout/phone_home.xml"
main_smali_path = root / "smali/com/otonoj1301/ytcar/MainActivity.smali"
client_smali_path = root / "smali/com/otonoj1301/ytcar/waze/WazeModClient.smali"
connection_smali_path = root / "smali/com/otonoj1301/ytcar/waze/WazeModClient$2.smali"

ANDROID = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID)
A = lambda name: "{" + ANDROID + "}" + name

# Make the selected Waze Mod package visible to package-manager queries.
tree = ET.parse(manifest_path)
manifest = tree.getroot()
queries = manifest.find("queries")
if queries is None:
    queries = ET.Element("queries")
    manifest.insert(0, queries)

existing_packages = {node.get(A("name")) for node in queries.findall("package")}
for package in ("com.waze", "com.chisadin.wazemod", "com.chisadin.linhtinh"):
    if package not in existing_packages:
        ET.SubElement(queries, "package", {A("name"): package})

application = manifest.find("application")
if application is None:
    raise SystemExit("AndroidManifest.xml has no application element")

# The session is attached to the existing Waze Data API connection, not an
# Activity lifecycle provider. Ensure the previous experimental provider is absent.
provider_name = "com.otonoj1301.ytcar.waze.WazeBackgroundInitProvider"
for node in list(application.findall("provider")):
    if node.get(A("name")) == provider_name:
        application.remove(node)

activity_name = "com.otonoj1301.ytcar.waze.WazeBackgroundSettingsActivity"
if not any(a.get(A("name")) == activity_name for a in application.findall("activity")):
    ET.SubElement(application, "activity", {
        A("name"): activity_name,
        A("exported"): "false",
        A("screenOrientation"): "portrait",
        A("theme"): "@style/Theme.YTCar.Phone",
    })

tree.write(manifest_path, encoding="utf-8", xml_declaration=True)

# Put a clearly visible settings button directly in the existing Waze Mod card.
layout = layout_path.read_text(encoding="utf-8")
needle = '<TextView android:text="@string/waze_display_preview" style="@style/PhonePermissionGroupTitle" />'
row = '''<Button android:layout_width="fill_parent" android:layout_height="wrap_content" android:layout_marginTop="12.0dip" android:onClick="openWazeBackgroundSettings" android:text="Cài đặt chạy nền Waze Mod" style="@style/PhoneActionButton" />
                        '''
if "openWazeBackgroundSettings" not in layout:
    if layout.count(needle) != 1:
        raise SystemExit("Unexpected phone_home.xml Waze preview anchor count")
    layout = layout.replace(needle, row + needle, 1)
layout_path.write_text(layout, encoding="utf-8")

# Open the settings activity from the new button.
main_smali = main_smali_path.read_text(encoding="utf-8")
method_signature = ".method public openWazeBackgroundSettings(Landroid/view/View;)V"
if method_signature not in main_smali:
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
    main_smali = main_smali.rstrip() + "\n" + method
main_smali_path.write_text(main_smali, encoding="utf-8")

# Hook the existing WazeModClient Binder connection. This reuses the exact
# Binder already used for alert data and works in PlayerScreen on phone and AA.
connection = connection_smali_path.read_text(encoding="utf-8")
if "WazeBackgroundManager;->onApiConnected" not in connection:
    old_head = '''.method public onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V
    .locals 2

    .line 44
    invoke-static {p2}, Lcom/wazemod/api/IWazeModData$Stub;->asInterface(Landroid/os/IBinder;)Lcom/wazemod/api/IWazeModData;
'''
    new_head = '''.method public onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V
    .locals 4

    move-object v3, p2
    invoke-virtual {p1}, Landroid/content/ComponentName;->getPackageName()Ljava/lang/String;
    move-result-object v2

    .line 44
    invoke-static {p2}, Lcom/wazemod/api/IWazeModData$Stub;->asInterface(Landroid/os/IBinder;)Lcom/wazemod/api/IWazeModData;
'''
    if old_head not in connection:
        raise SystemExit("Could not find WazeModClient$2.onServiceConnected header")
    connection = connection.replace(old_head, new_head, 1)
    anchor = '''    invoke-interface {p1, p2}, Lcom/wazemod/api/IWazeModData;->registerListener(Lcom/wazemod/api/IWazeModListener;)V
    :try_end_1
'''
    insert = '''    invoke-interface {p1, p2}, Lcom/wazemod/api/IWazeModData;->registerListener(Lcom/wazemod/api/IWazeModListener;)V

    iget-object v0, p0, Lcom/otonoj1301/ytcar/waze/WazeModClient$2;->this$0:Lcom/otonoj1301/ytcar/waze/WazeModClient;
    invoke-static {v0}, Lcom/otonoj1301/ytcar/waze/WazeModClient;->-$$Nest$fgetcontext(Lcom/otonoj1301/ytcar/waze/WazeModClient;)Landroid/content/Context;
    move-result-object v0
    invoke-static {v0, v2, v3}, Lcom/otonoj1301/ytcar/waze/WazeBackgroundManager;->onApiConnected(Landroid/content/Context;Ljava/lang/String;Landroid/os/IBinder;)V

    :try_end_1
'''
    if anchor not in connection:
        raise SystemExit("Could not find Waze Data API registerListener anchor")
    connection = connection.replace(anchor, insert, 1)

# Clear the background-session controller when the existing Binder disconnects.
    disconnected = '''.method public onServiceDisconnected(Landroid/content/ComponentName;)V
    .locals 1

    .line 58
'''
    disconnected_new = '''.method public onServiceDisconnected(Landroid/content/ComponentName;)V
    .locals 1

    invoke-static {}, Lcom/otonoj1301/ytcar/waze/WazeBackgroundManager;->onApiDisconnected()V

    .line 58
'''
    if disconnected not in connection:
        raise SystemExit("Could not find WazeModClient$2.onServiceDisconnected")
    connection = connection.replace(disconnected, disconnected_new, 1)
connection_smali_path.write_text(connection, encoding="utf-8")

# Also clear on explicit WazeModClient.stop()/release(), because unbindService
# does not guarantee onServiceDisconnected will be delivered.
client = client_smali_path.read_text(encoding="utf-8")
stop_head = '''.method public stop()V
    .locals 2

    .line 92
'''
stop_new = '''.method public stop()V
    .locals 2

    invoke-static {}, Lcom/otonoj1301/ytcar/waze/WazeBackgroundManager;->onApiDisconnected()V

    .line 92
'''
if stop_head in client and "WazeBackgroundManager;->onApiDisconnected" not in client:
    client = client.replace(stop_head, stop_new, 1)
elif stop_head not in client:
    raise SystemExit("Could not find WazeModClient.stop()")
client_smali_path.write_text(client, encoding="utf-8")

# Validate edited XML and both Binder hook points before Apktool rebuilds.
ET.parse(manifest_path)
if "openWazeBackgroundSettings" not in layout_path.read_text(encoding="utf-8"):
    raise SystemExit("Waze background settings button was not inserted")
if "WazeBackgroundManager;->onApiConnected" not in connection_smali_path.read_text(encoding="utf-8"):
    raise SystemExit("Existing Data API Binder connection was not hooked")
if "WazeBackgroundManager;->onApiDisconnected" not in client_smali_path.read_text(encoding="utf-8"):
    raise SystemExit("Waze Data API disconnect was not hooked")
print("WAZE_BACKGROUND_EXISTING_BINDER_PATCH_OK: same Binder, no second binding")
