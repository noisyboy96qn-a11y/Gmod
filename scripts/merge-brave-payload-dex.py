#!/usr/bin/env python3
"""Append one minimal DEX payload and reject duplicate class definitions."""
from __future__ import annotations
import re,struct,sys,zipfile
from pathlib import Path
DEX=re.compile(r"^classes(?:(\d+))?\.dex$")
def num(n):
 m=DEX.match(n);return int(m.group(1) or "1") if m else None
def uleb(d,o):
 v=s=0
 while True:
  if o>=len(d) or s>35:raise ValueError("bad DEX ULEB128")
  x=d[o];o+=1;v|=(x&127)<<s
  if not x&128:return v,o
  s+=7
def descs(b):
 if len(b)<112 or not b.startswith(b"dex\n"):raise ValueError("bad DEX")
 ns,so=struct.unpack_from("<II",b,56);nt,to=struct.unpack_from("<II",b,64);nc,co=struct.unpack_from("<II",b,96)
 if max(ns,nt,nc)>2000000:raise ValueError("oversized DEX")
 ss=[]
 for i in range(ns):
  o=struct.unpack_from("<I",b,so+4*i)[0];_,o=uleb(b,o);e=b.index(0,o);ss.append(b[o:e].decode("utf8","replace"))
 ts=[ss[struct.unpack_from("<I",b,to+4*i)[0]] for i in range(nt)]
 return [ts[struct.unpack_from("<I",b,co+32*i)[0]] for i in range(nc)]
def main():
 if len(sys.argv)!=4:raise SystemExit("usage: merge-brave-payload-dex.py BASE.apk PAYLOAD.apk OUTPUT.apk")
 bp,pp,op=map(Path,sys.argv[1:])
 with zipfile.ZipFile(bp) as base,zipfile.ZipFile(pp) as pay:
  names=set(base.namelist());bd=sorted((n for n in names if num(n)),key=num);pd=sorted((n for n in pay.namelist() if num(n)),key=num)
  if not bd or len(pd)!=1:raise SystemExit(f"Expected a base DEX and exactly one payload DEX; got {pd}")
  seen={}
  for n in bd:
   for c in descs(base.read(n)):
    if c in seen:raise SystemExit(f"Base has duplicate class {c}: {seen[c]} and {n}")
    seen[c]=n
  pc=descs(pay.read(pd[0]));dups=[c for c in pc if c in seen]
  if dups:raise SystemExit("Payload duplicates existing classes: "+", ".join(dups[:20]))
  bad=[c for c in pc if c.startswith(("Lkotlin/","Lkotlinx/","Landroid/","Ldalvik/"))]
  if bad:raise SystemExit("Payload includes framework/runtime classes: "+", ".join(bad[:20]))
  target=f"classes{max(map(num,bd))+1}.dex";op.parent.mkdir(parents=True,exist_ok=True)
  with zipfile.ZipFile(op,"w") as out:
   for i in base.infolist():out.writestr(i,base.read(i.filename))
   out.writestr(target,pay.read(pd[0]),compress_type=zipfile.ZIP_DEFLATED)
   # The patcher has already copied filter assets and native libraries into the
   # decoded base APK. Only the minimal bridge DEX belongs in this merge stage.

 with zipfile.ZipFile(op) as chk:
  alln=sorted((n for n in chk.namelist() if num(n)),key=num);seen=set()
  for n in alln:
   for c in descs(chk.read(n)):
    if c in seen:raise SystemExit("Duplicate class after merge: "+c)
    seen.add(c)
  req={"Lcom/ltdat/ytcar/adblock/BraveAdblockBridge;","Lorg/mlm/adblock/AdblockEngine;","Lorg/mlm/adblock/AdblockEngine$Decision;","Lorg/mlm/adblock/AdblockEngine$Cosmetics;"}
  if req-seen:raise SystemExit("Missing Brave classes: "+", ".join(sorted(req-seen)))
  for required_file in ("assets/adblock/resources.json","assets/adblock/filter-list.txt","assets/adblock/filter-list.sha256","lib/arm64-v8a/libadblock_ffi.so","lib/armeabi-v7a/libadblock_ffi.so"):
   if required_file not in chk.namelist(): raise SystemExit("Base APK missing copied payload file: "+required_file)
 print("MERGED_DEX="+target);print("TOTAL_DEX="+",".join(alln));print("DEX_CLASS_COUNT="+str(len(seen)));print("DEX_DUPLICATE_CHECK=PASS")
if __name__=="__main__":main()
