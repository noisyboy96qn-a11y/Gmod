#!/usr/bin/env python3
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

root = Path(sys.argv[1])
manifest_path = root / "AndroidManifest.xml"
main_smali_path = root / "smali/com/otonoj1301/ytcar/MainActivity.smali"
client_smali_path = root / "smali/com/otonoj1301/ytcar/waze/WazeModClient.smali"
connection_smali_path = root / "smali/com/otonoj1301/ytcar/waze/WazeModClient$2.smali"

ANDROID = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID)
A = lambda name: "{" + ANDROID + "}" + name

# Retain package visibility for Waze Mod variants.
tree = ET.parse(manifest_path)
manifest = tree.getroot()
queries = manifest.find("queries")
if queries is None:
    queries = ET.Element("queries")
    manifest.insert(0, queries)
existing = {node.get(A("name")) for node in queries.findall("package")}
for package in ("com.waze", "com.chisadin.wazemod", "com.chisadin.linhtinh"):
    if package not in existing:
        ET.SubElement(queries, "package", {A("name"): package})

application = manifest.find("application")
if application is None:
    raise SystemExit("AndroidManifest.xml has no application element")

# Remove the experimental settings activity/provider. The app now always
# starts the background session; no on/off or mute controls are exposed.
for node in list(application.findall("activity")):
    if node.get(A("name")) == "com.otonoj1301.ytcar.waze.WazeBackgroundSettingsActivity":
        application.remove(node)
for node in list(application.findall("provider")):
    if node.get(A("name")) == "com.otonoj1301.ytcar.waze.WazeBackgroundInitProvider":
        application.remove(node)
tree.write(manifest_path, encoding="utf-8", xml_declaration=True)

# The Waze permission request must include BACKGROUND_SESSION=true, exactly
# as Google Maps clone does; this grants the separate Waze background-session
# capability in the same access flow as its normal Data API permission.
main = main_smali_path.read_text(encoding="utf-8")
old_request = '''    invoke-virtual {v1, p1}, Landroid/content/Intent;->setPackage(Ljava/lang/String;)Landroid/content/Intent;

    move-result-object p1

    invoke-virtual {v0, p1}, Landroidx/activity/result/ActivityResultLauncher;->launch(Ljava/lang/Object;)V'''
new_request = '''    invoke-virtual {v1, p1}, Landroid/content/Intent;->setPackage(Ljava/lang/String;)Landroid/content/Intent;

    move-result-object p1

    const-string v2, "com.wazemod.api.extra.BACKGROUND_SESSION"
    const/4 v1, 0x1
    invoke-virtual {p1, v2, v1}, Landroid/content/Intent;->putExtra(Ljava/lang/String;Z)Landroid/content/Intent;
    move-result-object p1

    invoke-virtual {v0, p1}, Landroidx/activity/result/ActivityResultLauncher;->launch(Ljava/lang/Object;)V'''
if old_request not in main:
    if "com.wazemod.api.extra.BACKGROUND_SESSION" not in main:
        raise SystemExit("Could not find MainActivity.requestWazeAccess launch anchor")
else:
    main = main.replace(old_request, new_request, 1)
main_smali_path.write_text(main, encoding="utf-8")

# Hook the same Binder used by WazeModClient for reading alert data.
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

if "WazeBackgroundManager;->onApiDisconnected" not in connection:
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

# Stop the manager heartbeat when YouTubeCar releases its ordinary API client.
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
if "WazeBackgroundManager;->onApiDisconnected" not in client:
    if stop_head not in client:
        raise SystemExit("Could not find WazeModClient.stop()")
    client = client.replace(stop_head, stop_new, 1)
client_smali_path.write_text(client, encoding="utf-8")

ET.parse(manifest_path)
if "com.wazemod.api.extra.BACKGROUND_SESSION" not in main_smali_path.read_text(encoding="utf-8"):
    raise SystemExit("Background-session permission extra was not added")
if "WazeBackgroundManager;->onApiConnected" not in connection_smali_path.read_text(encoding="utf-8"):
    raise SystemExit("Waze Data API Binder hook was not added")
if "WazeBackgroundManager;->onApiDisconnected" not in client_smali_path.read_text(encoding="utf-8"):
    raise SystemExit("Waze Data API release hook was not added")
if "WazeBackgroundSettingsActivity" in manifest_path.read_text(encoding="utf-8"):
    raise SystemExit("Experimental settings activity remains in manifest")
print("WAZE_BACKGROUND_ALWAYS_ON_PATCH_OK")
