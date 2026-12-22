# YouTubeCar v17 no-Waze patch; workflow registered on default branch.
#!/usr/bin/env python3
from pathlib import Path
import re, shutil, sys, xml.etree.ElementTree as ET

def die(s): raise SystemExit("PATCH_ERROR: "+s)
def rd(p): return p.read_text(encoding="utf-8")
def wr(p,s): p.write_text(s,encoding="utf-8")
def cut(path, method, start, end, replacement=None):
    a=rd(path).splitlines()
    ms=[i for i,x in enumerate(a) if x.startswith(".method ") and method in x]
    if len(ms)!=1: die(f"{path}: method {method}: {len(ms)} matches")
    me=next((i for i in range(ms[0]+1,len(a)) if a[i]==".end method"),None)
    if me is None: die(f"{method}: missing end")
    ss=[i for i in range(ms[0],me) if start in a[i]]
    ee=[i for i in range(ms[0],me) if end in a[i]]
    if len(ss)!=1 or len(ee)!=1 or ee[0]<=ss[0]: die(f"{method}: bad cut markers")
    del a[ss[0]:ee[0]]
    if replacement is not None: a.insert(ss[0], replacement)
    wr(path,"\n".join(a)+"\n")
def remove_methods(path, headers=(), bodies=()):
    a=rd(path).splitlines(); out=[]; i=0; n=0
    while i<len(a):
        if not a[i].startswith(".method "): out.append(a[i]); i+=1; continue
        j=i+1
        while j<len(a) and a[j]!=".end method": j+=1
        if j==len(a): die(f"{path}: unterminated method")
        block="\n".join(a[i:j+1])
        if re.search(r"waze|com/wazemod", block, re.I): n+=1
        else: out.extend(a[i:j+1])
        i=j+1
    wr(path,"\n".join(out)+"\n"); return n
def remove_method_blocks_containing(path, tokens):
    a=rd(path).splitlines(); out=[]; i=0; n=0
    while i<len(a):
        if not a[i].startswith(".method "): out.append(a[i]); i+=1; continue
        j=i+1
        while j<len(a) and a[j]!=".end method": j+=1
        if j==len(a): die(f"{path}: unterminated method")
        block="\n".join(a[i:j+1])
        if any(token in block for token in tokens): n+=1
        else: out.extend(a[i:j+1])
        i=j+1
    wr(path,"\n".join(out)+"\n"); return n

def remove_instruction_range(path, method, start_token, end_token):
    a=rd(path).splitlines(); ms=[i for i,x in enumerate(a) if x.startswith(".method ") and method in x]
    if len(ms)!=1: die(f"{path}: method {method}: {len(ms)} matches")
    me=next((i for i in range(ms[0]+1,len(a)) if a[i]==".end method"),None)
    if me is None: die(f"{method}: missing end")
    starts=[i for i in range(ms[0],me) if start_token in a[i]]
    ends=[i for i in range(ms[0],me) if end_token in a[i]]
    if len(starts)!=1 or len(ends)!=1 or ends[0]<starts[0]: die(f"{method}: Waze instruction range ambiguous")
    del a[starts[0]:ends[0]+1]
    wr(path,"\n".join(a)+"\n")

def remove_line_range_in_class(path, required_tokens, start_marker, end_marker):
    a=rd(path).splitlines()
    matches=[]
    i=0
    while i<len(a):
        if not a[i].startswith(".method "): i+=1; continue
        j=next((k for k in range(i+1,len(a)) if a[k]==".end method"),None)
        if j is None: die(f"{path}: unterminated method")
        block=a[i:j+1]
        if all(any(token in line for line in block) for token in required_tokens):
            starts=[k for k,line in enumerate(block) if line.strip()==start_marker]
            ends=[k for k,line in enumerate(block) if line.strip()==end_marker]
            if len(starts)==1 and len(ends)==1 and ends[0]>starts[0]:
                matches.append((i,j,block,starts[0],ends[0]))
        i=j+1
    if len(matches)!=1: die(f"{path}: expected one method containing {required_tokens}, found {len(matches)}")
    i,j,block,start,end=matches[0]
    block=block[:start]+block[end:]
    a=a[:i]+block+a[j+1:]
    wr(path,"\n".join(a)+"\n")

def remove_waze_bring_to_front(path):
    a=rd(path).splitlines()
    matches=[]; i=0
    while i<len(a):
        if not a[i].startswith(".method "): i+=1; continue
        j=next((k for k in range(i+1,len(a)) if a[k]==".end method"),None)
        if j is None: die(f"{path}: unterminated method")
        block=a[i:j+1]
        if "WazeBubbleView;->bringToFront()V" in "\n".join(block):
            starts=[k for k,line in enumerate(block) if "->wazeBubble:" in line]
            ends=[k for k,line in enumerate(block) if "WazeBubbleView;->bringToFront()V" in line]
            if len(starts)==1 and len(ends)==1 and ends[0]>=starts[0]:
                matches.append((i,j,block,starts[0],ends[0]))
        i=j+1
    if len(matches)!=1: die(f"{path}: expected one Waze bringToFront method, found {len(matches)}")
    i,j,block,start,end=matches[0]
    del block[start:end+1]
    a=a[:i]+block+a[j+1:]
    wr(path,"\n".join(a)+"\n")

def remove_waze_cleanup(path):
    a=rd(path).splitlines()
    client=[i for i,x in enumerate(a) if "WazeModClient;->release()V" in x]
    bubble=[i for i,x in enumerate(a) if "WazeBubbleView;->release()V" in x]
    if len(client)!=1 or len(bubble)!=1 or bubble[0]<=client[0]:
        die(f"{path}: expected one ordered Waze client/bubble release pair; found {len(client)}/{len(bubble)}")
    start=next((i for i in range(client[0]-1,-1,-1) if "->wazeClient:" in a[i]),None)
    bubble_field=next((i for i in range(bubble[0]-1,client[0],-1) if "->wazeBubble:" in a[i]),None)
    if start is None or bubble_field is None:
        die("Waze release field references not found")
    del a[start:bubble[0]+1]
    wr(path,"\n".join(a)+"\n")

def remove_lines(path, tokens):
    a=rd(path).splitlines()
    wr(path,"\n".join(x for x in a if not any(t in x for t in tokens))+"\n")
def patch_main(d):
    candidates=[p for p in d.glob("smali*/com/otonoj1301/ytcar/MainActivity.smali") if "WazeModClient" in rd(p) or "wazeSettingsPreview" in rd(p)]
    if len(candidates)!=1: die(f"expected one Waze-enabled MainActivity smali, found {len(candidates)}")
    p=candidates[0]
    cut(p,"<init>()V","    .line 121","    .line 134")
    cut(p,"onCreate(Landroid/os/Bundle;)V","    .line 234","    .line 268")
    cut(p,"onDestroy()V","    .line 1329","    .line 1330",replacement="    :cond_2")
    remove_lines(p,("->updateWazeSettings()V","pendingWazeHost:","wazeAccessLauncher:","wazeSettingsPreview:"))
    remove_methods(p)
    remove_method_blocks_containing(p,("->lambda$onCreate$20(","->lambda$onCreate$21(","$r8$lambda$dri7UDGt8pR150gZUeIM0lwXMSY","$r8$lambda$xtWUwaqrK2aYJsSxdrmVnHEGt1U","$r8$lambda$VM6Tdx1lbbwQ-9sAQOKy0LdjXX8"))
def remove_unique_source_range(path, start_marker, end_marker):
    a=rd(path).splitlines()
    starts=[i for i,line in enumerate(a) if line.strip()==start_marker]
    ends=[i for i,line in enumerate(a) if line.strip()==end_marker]
    if len(starts)!=1 or len(ends)!=1 or ends[0]<=starts[0]:
        die(f"{path}: source range {start_marker} -> {end_marker} is not unique")
    del a[starts[0]:ends[0]]
    wr(path,"\n".join(a)+"\n")

def remove_player_waze_init(path):
    a=rd(path).splitlines()
    matches=[]; i=0
    while i<len(a):
        if not a[i].startswith(".method "): i+=1; continue
        j=next((k for k in range(i+1,len(a)) if a[k]==".end method"),None)
        if j is None: die(f"{path}: unterminated method")
        block=a[i:j+1]
        joined="\n".join(block)
        if "WazeBubbleView;-><init>" in joined and "WazeModClient;->start()V" in joined:
            starts=[k for k,line in enumerate(block) if "->browser_container:I" in line]
            ends=[k for k,line in enumerate(block) if "->wireControls()V" in line]
            if len(starts)==1 and len(ends)==1 and ends[0]>starts[0]:
                matches.append((i,j,block,starts[0],ends[0]))
        i=j+1
    if len(matches)!=1: die(f"{path}: expected one Waze initialization block, found {len(matches)}")
    i,j,block,start,end=matches[0]
    del block[start:end]
    a=a[:i]+block+a[j+1:]
    wr(path,"\n".join(a)+"\n")

def remove_player_waze_bring_to_front(path):
    a=rd(path).splitlines()
    matches=[]; i=0
    while i<len(a):
        if not a[i].startswith(".method "): i+=1; continue
        j=next((k for k in range(i+1,len(a)) if a[k]==".end method"),None)
        if j is None: die(f"{path}: unterminated method")
        block=a[i:j+1]
        for k,line in enumerate(block):
            if "->wazeBubble:" not in line: continue
            end=next((n for n in range(k+1,len(block)) if "WazeBubbleView;->bringToFront()V" in block[n]),None)
            if end is not None: matches.append((i,j,k,end))
        i=j+1
    if len(matches)!=2: die(f"{path}: expected two Waze bubble bringToFront pairs, found {len(matches)}")
    # Delete from the end backwards so earlier offsets remain stable.
    for method_start,method_end,start,end in sorted(matches,key=lambda x:x[2],reverse=True):
        del a[method_start+start:method_start+end+1]
    wr(path,"\n".join(a)+"\n")

def patch_player(d):
    candidates=[p for p in d.glob("smali*/com/otonoj1301/ytcar/ui/PlayerScreen.smali")
                if "WazeModClient;->release()V" in rd(p)
                and "WazeBubbleView;->release()V" in rd(p)
                and "WazeModClient;->start()V" in rd(p)]
    if len(candidates)!=1: die(f"expected one Waze-enabled PlayerScreen smali, found {len(candidates)}")
    p=candidates[0]
    remove_waze_cleanup(p)
    remove_player_waze_init(p)
    remove_player_waze_bring_to_front(p)
    remove_methods(p)
    remove_lines(p,("wazeBubble:","wazeClient:"))

def patch_manifest(d):
    p=d/"AndroidManifest.xml"; s=rd(p)
    s,n=re.subn(r'\s*<intent>\s*<action\s+android:name="com\.wazemod\.api\.action\.[^"]+"\s*/>\s*</intent>',"",s,flags=re.S)
    if n!=2: die(f"expected 2 WazeMod manifest queries, removed {n}")
    wr(p,s)
def patch_layout(d):
    p=d/"res/layout/phone_home.xml"; a=rd(p).splitlines()
    old=len(a); a=[x for x in a if 'android:text="Lê Tiến Đạt"' not in x and "Kangsura90@gmail.com" not in x]
    if old==len(a): die("author labels not found")
    starts=[i for i,x in enumerate(a) if "@string/waze_overlay_title" in x]
    ends=[i for i,x in enumerate(a) if "@string/gesture_settings_title" in x]
    if not starts or not any(i>starts[0] for i in ends): die("Waze settings block not found")
    del a[starts[0]:next(i for i in ends if i>starts[0])]
    wr(p,"\n".join(a)+"\n")
def disable_donate_zoom(d):
    p=d/"res/layout/phone_home.xml"
    if not p.is_file(): die("phone_home.xml not found")
    a=rd(p).splitlines()
    matches=[i for i,line in enumerate(a) if 'android:id="@id/author_qr_thumb"' in line]
    if len(matches)!=1: die(f"expected one Donate portrait view, found {len(matches)}")
    i=matches[0]
    line=a[i]
    if 'android:clickable="false"' not in line:
        if 'android:clickable="true"' not in line:
            die("Donate portrait clickable attribute changed unexpectedly")
        line=line.replace('android:clickable="true"','android:clickable="false"',1)
    if 'android:focusable="true"' in line:
        line=line.replace('android:focusable="true"','android:focusable="false"',1)
    if ' android:foreground="?selectableItemBackground"' in line:
        line=line.replace(' android:foreground="?selectableItemBackground"','',1)
    line=line.replace('android:contentDescription="QR"','android:contentDescription="@null" android:importantForAccessibility="no"',1)
    a[i]=line
    patched="\n".join(a)+"\n"
    try: ET.fromstring(patched)
    except ET.ParseError as e: die(f"phone_home.xml invalid after Donate touch patch: {e}")
    if 'android:id="@id/author_qr_thumb"' not in a[i] or 'android:clickable="false"' not in a[i]:
        die("Donate portrait touch-lock verification failed")
    wr(p,patched)

    # The source APK re-attaches a click listener in MediaButtonHelper.bindSettingsEntry().
    # That listener makes ImageView clickable again even when XML says clickable=false.
    helpers=list(d.glob("smali*/com/otonoj1301/ytcar/mod/MediaButtonHelper.smali"))
    if len(helpers)!=1:
        die(f"expected one MediaButtonHelper.smali, found {len(helpers)}")
    helper=helpers[0]
    lines=rd(helper).splitlines()
    headers=[i for i,line in enumerate(lines) if line.startswith(".method ") and "bindSettingsEntry(Landroid/app/Activity;)V" in line]
    if len(headers)!=1:
        die(f"expected one bindSettingsEntry method, found {len(headers)}")
    method_start=headers[0]
    method_end=next((i for i in range(method_start+1,len(lines)) if lines[i]==".end method"),None)
    if method_end is None:
        die("bindSettingsEntry method terminator missing")
    thumb=[i for i in range(method_start,method_end) if 'const-string v1, "author_qr_thumb"' in lines[i]]
    end_labels=[i for i in range(method_start,method_end) if lines[i].strip()==":cond_3"]
    if len(thumb)!=1 or len(end_labels)!=1 or end_labels[0]<=thumb[0]:
        die("Donate thumbnail click-listener block changed unexpectedly")
    # Remove only author_qr_thumb lookup + MediaButtonHelper$2 listener registration.
    # Preserve the separate settings-entry listener and bindCarMicSetting() call.
    del lines[thumb[0]:end_labels[0]]
    helper_text=chr(10).join(lines)+chr(10)
    method_end2=next((i for i in range(method_start+1,len(lines)) if lines[i]==".end method"),None)
    if method_end2 is None:
        die("bindSettingsEntry method malformed after click-listener removal")
    block=chr(10).join(lines[method_start:method_end2])
    if "author_qr_thumb" in block or "MediaButtonHelper$2" in block:
        die("Donate thumbnail click listener still present after patch")
    if "bindCarMicSetting(Landroid/app/Activity;)V" not in block:
        die("unrelated settings binding was not preserved")
    wr(helper,helper_text)
    print("PATCH_OK: Donate image remains visible; its direct zoom click listener is removed. Other settings and Donate payment flow are preserved.")

def replace_image(d,photo):
    out=d/"res/drawable-nodpi/author_donate_qr.jpg"
    if not out.exists(): die("author_donate_qr.jpg missing")
    try:
        from PIL import Image, ImageFilter, ImageEnhance
    except ImportError:
        die("Pillow missing")
    with Image.open(photo) as source:
        im=source.convert("RGB")
        # The embedded source is small (about 160x310). Upscale 4x for the
        # full-screen Donate preview, then apply controlled edge sharpening.
        target=(im.width*4, im.height*4)
        im=im.resize(target,Image.Resampling.LANCZOS)
        im=im.filter(ImageFilter.UnsharpMask(radius=1.45,percent=205,threshold=2))
        im=ImageEnhance.Sharpness(im).enhance(1.22)
        im=ImageEnhance.Contrast(im).enhance(1.035)
        im.save(out,format="JPEG",quality=96,optimize=True,progressive=True,subsampling=0)
def remove_bytecode(d):
    n=0
    targets=("lambda$new$0","lambda$new$1","lambda$onCreate$20","lambda$onCreate$21","lambda$connectWazeMod","lambda$toggleWazeModConnection","lambda$updateWazeSettings","wazeHostLabel")
    for root in d.glob("smali*"):
        for folder in (root/"com/otonoj1301/ytcar/waze",root/"com/wazemod/api"):
            if folder.exists(): shutil.rmtree(folder); n+=1
        for p in list(root.rglob("*.smali")):
            if p.name in ("MainActivity$3.smali","MainActivity$ExternalSyntheticLambda21.smali","MainActivity$ExternalSyntheticLambda23.smali","MainActivity$ExternalSyntheticLambda67.smali","PlayerScreen$ExternalSyntheticLambda7.smali","PlayerScreen$ExternalSyntheticLambda8.smali"):
                p.unlink(); n+=1; continue
            s=rd(p)
            if p.name.startswith("R$"):
                a=s.splitlines(); b=[x for x in a if not (x.startswith(".field ") and re.search("waze",x,re.I))]
                if len(a)!=len(b): wr(p,"\n".join(b)+"\n")
                continue
            if p.name.startswith("MainActivity$$ExternalSyntheticLambda") and any(t in s for t in targets):
                p.unlink(); n+=1; continue
            if re.search(r"Lcom/otonoj1301/ytcar/waze/|Lcom/wazemod/api/|com\.wazemod\.api",s,re.I):
                if "ExternalSyntheticLambda" in p.name: p.unlink(); n+=1; continue
                die(f"unresolved Waze bytecode: {p.relative_to(d)}")
    for root in d.glob("smali*"):
        for p in root.rglob("*.smali"):
            if re.search(r"waze|com/wazemod|com\.wazemod",rd(p),re.I): die(f"residual Waze smali: {p.relative_to(d)}")
    return n
def patch_resources(d):
    res=d/"res"
    for p in sorted(res.glob("values*/*.xml")):
        s=rd(p)
        if "waze" not in s.lower(): continue
        try: root=ET.fromstring(s)
        except ET.ParseError as e: die(f"{p}: {e}")
        for parent in root.iter():
            for child in list(parent):
                if "waze" in child.attrib.get("name","").lower(): parent.remove(child)
        for el in root.iter():
            if el.attrib.get("name")=="terms_third_party_body" and el.text:
                el.text=re.sub(r"Waze,\s*","",el.text,flags=re.I)
        ET.indent(root,space="    ")
        ET.ElementTree(root).write(p,encoding="utf-8",xml_declaration=True)
    n=0
    for p in sorted(res.rglob("*"),reverse=True):
        if p.is_file() and "waze" in p.name.lower(): p.unlink(); n+=1
    for p in sorted(res.rglob("*"),reverse=True):
        if p.is_dir():
            try: p.rmdir()
            except OSError: pass
    return n
def main():
    if len(sys.argv)!=3: die("usage: patch-youtubecar-no-waze.py decoded-dir portrait")
    d=Path(sys.argv[1]); photo=Path(sys.argv[2])
    if not (d/"AndroidManifest.xml").is_file() or not photo.is_file(): die("APK or portrait missing")
    patch_manifest(d); patch_layout(d); disable_donate_zoom(d); replace_image(d,photo)
    patch_main(d); patch_player(d)
    sm=remove_bytecode(d); rs=patch_resources(d)
    if re.search(r"waze|com\.wazemod",rd(d/"AndroidManifest.xml"),re.I): die("manifest still has Waze")
    for p in (d/"res").rglob("*.xml"):
        s=rd(p)
        if re.search(r"waze|com\.wazemod",s,re.I): die(f"resource still has Waze: {p.relative_to(d)}")
        if "Kangsura90@gmail.com" in s or "Lê Tiến Đạt" in s: die(f"author text remains: {p.relative_to(d)}")
    print("PATCH_OK; WAZE_BYTECODE_REMOVED:",sm,"WAZE_RESOURCE_FILES_REMOVED:",rs)
    print("AUTHOR_LABELS_REMOVED: 2; DONATE_THUMB_UPSCALED_4X_AND_SHARPENED; PAYMENT_QR_FLOW_PRESERVED")
if __name__=="__main__": main()
