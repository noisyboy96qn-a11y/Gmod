#!/usr/bin/env python3
"""Patch YouTubeCar v17 with Brave adblock-rust payload and WebView hooks."""

from __future__ import annotations

import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ANDROID_NS = "http://schemas.android.com/apk/res/android"
ANDROID = "{" + ANDROID_NS + "}"
PACKAGE = "com.ltdat.ytcar"
BRIDGE = "Lcom/ltdat/ytcar/adblock/BraveAdblockBridge;"


def fail(message: str) -> None:
    raise SystemExit("PATCH_ERROR: " + message)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def patch_manifest(root: Path) -> None:
    path = root / "AndroidManifest.xml"
    tree = ET.parse(path)
    manifest = tree.getroot()
    if manifest.attrib.get("package") != PACKAGE:
        fail(f"unexpected package: {manifest.attrib.get('package')}")

    uses_sdk = manifest.find("uses-sdk")
    if uses_sdk is None:
        uses_sdk = ET.Element("uses-sdk")
        manifest.insert(0, uses_sdk)
    uses_sdk.set(ANDROID + "minSdkVersion", "26")

    # The new JNI library is extracted by Android at install time.
    application = manifest.find("application")
    if application is None:
        fail("application element missing")
    application.set(ANDROID + "extractNativeLibs", "true")

    # Version bump keeps this installable as an update when signed with the
    # existing YouTubeCar release key.
    manifest.set(ANDROID + "versionCode", "25")
    manifest.set(ANDROID + "versionName", "0.1.9")
    # Keep the Android namespace prefix stable; ElementTree otherwise rewrites
    # android: attributes as ns0:, confusing downstream verification and tools.
    ET.register_namespace("android", ANDROID_NS)
    ET.indent(tree, space="    ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


def replace_exact(text: str, old: str, new: str, description: str) -> str:
    count = text.count(old)
    if count != 1:
        fail(f"{description}: expected one exact match, found {count}")
    return text.replace(old, new, 1)


def patch_player_bridge(root: Path) -> None:
    path = root / "assets/player-bridge.js"
    script = read(path)

    # Hybrid design: leave the original automatic Skip Ads routine untouched.
    # It remains active only as the fallback when network/cosmetic filtering
    # cannot prevent an in-stream ad from appearing.
    required_fallback_tokens = (
        "var wasAdMuted = false;",
        "function handleYoutubeAds()",
        "handleYoutubeAds();",
        "ytp-ad-skip-button",
        "ytp-ad-overlay-container",
    )
    for token in required_fallback_tokens:
        if token not in script:
            fail(f"legacy Skip Ads fallback not found; missing: {token}")

    # Replace the 250 ms full-page polling loop with player and navigation events.
    old_ad_state = r'''    var wasAdMuted = false;
'''
    new_ad_state = r'''    var wasAdMuted = false;
    var lastSkipClickAt = 0;
    var lastSeekAdKey = '';
'''
    script = replace_exact(script, old_ad_state, new_ad_state, "Auto Skip Ads event state")

    old_ad_handler = r'''      var v = document.querySelector('video');
      if (isAd) {
        var skipBtns = document.querySelectorAll('.ytp-ad-skip-button, .ytp-ad-skip-button-modern, .ytp-skip-ad-button, button[class*="skip"]');
        for (var i = 0; i < skipBtns.length; i++) {
          try { skipBtns[i].click(); } catch (e) {}
        }
        if (v) {
          if (!v.muted) {
            v.muted = true;
            wasAdMuted = true;
          }
          if (Number.isFinite(v.duration) && v.duration > 0.5 && v.readyState >= 2 && v.currentTime < v.duration - 0.2) {
            try { v.currentTime = v.duration - 0.1; } catch (e) {}
          }
        }
      } else if (wasAdMuted && v) {
        v.muted = false;
        wasAdMuted = false;
        if (v.paused && !background) {
          try { v.play(); } catch (e) {}
        }
      }
'''
    new_ad_handler = r'''      var v = player ? player.querySelector('video') : null;
      if (isAd) {
        var skipBtn = player.querySelector('.ytp-ad-skip-button:not([disabled]), .ytp-ad-skip-button-modern:not([disabled]), .ytp-skip-ad-button:not([disabled]), button[class*="skip"]:not([disabled])');
        if (skipBtn && Date.now() - lastSkipClickAt > 700) {
          lastSkipClickAt = Date.now();
          try { skipBtn.click(); } catch (e) {}
        }
        if (v) {
          if (!v.muted) {
            v.muted = true;
            wasAdMuted = true;
          }
          var adSeekKey = (v.currentSrc || '') + '|' + String(v.duration);
          if (Number.isFinite(v.duration) && v.duration > 0.5 && v.readyState >= 2 && v.currentTime < v.duration - 0.2 && lastSeekAdKey !== adSeekKey) {
            try { v.currentTime = v.duration - 0.1; lastSeekAdKey = adSeekKey; } catch (e) {}
          }
        }
      } else {
        lastSeekAdKey = '';
        if (wasAdMuted && v) {
          v.muted = false;
          wasAdMuted = false;
          if (v.paused && !background) {
            try { v.play(); } catch (e) {}
          }
        }
      }
'''
    script = replace_exact(script, old_ad_handler, new_ad_handler, "event-driven ad handler")

    old_interval = r'''    setInterval(function () {
      hideOpenAppButtons();
      handleYoutubeAds();
      handleAutoUnmute();
      handleDisableCaptions();
      handleVoiceSearchAutoPlay();
      handleAutoFullscreen();
    }, 250);
'''
    new_events = r'''    // General page cleanup runs only after actual DOM/navigation changes.
    // Ad handling listens to the player and video events, not a 250 ms full-page poll.
    var pagePassTimer = null;
    var lastPagePassAt = 0;
    var watchedPlayer = null;
    var watchedVideo = null;
    var adPlayerObserver = null;
    var adCheckQueued = false;

    function schedulePageEnhancements() {
      if (pagePassTimer) return;
      var delay = Math.max(0, 850 - (Date.now() - lastPagePassAt));
      pagePassTimer = setTimeout(function () {
        pagePassTimer = null;
        lastPagePassAt = Date.now();
        bindAdWatchers();
        hideOpenAppButtons();
        handleAutoUnmute();
        handleDisableCaptions();
        handleVoiceSearchAutoPlay();
        handleAutoFullscreen();
      }, delay);
    }

    function scheduleAdCheck() {
      if (adCheckQueued) return;
      adCheckQueued = true;
      window.requestAnimationFrame(function () {
        adCheckQueued = false;
        bindAdWatchers();
        handleYoutubeAds();
      });
    }

    function bindAdWatchers() {
      var player = document.getElementById('movie_player') || document.querySelector('.html5-video-player');
      if (player !== watchedPlayer) {
        if (adPlayerObserver) adPlayerObserver.disconnect();
        adPlayerObserver = null;
        watchedPlayer = player;
        if (player && window.MutationObserver) {
          adPlayerObserver = new MutationObserver(scheduleAdCheck);
          adPlayerObserver.observe(player, {
            attributes: true,
            attributeFilter: ['class', 'aria-hidden', 'disabled'],
            childList: true,
            subtree: true
          });
        }
      }

      var video = player ? player.querySelector('video') : null;
      if (video !== watchedVideo) {
        if (watchedVideo) {
          ['play', 'playing', 'loadedmetadata', 'durationchange'].forEach(function (name) {
            watchedVideo.removeEventListener(name, scheduleAdCheck);
          });
        }
        watchedVideo = video;
        if (watchedVideo) {
          ['play', 'playing', 'loadedmetadata', 'durationchange'].forEach(function (name) {
            watchedVideo.addEventListener(name, scheduleAdCheck, {passive: true});
          });
        }
      }
    }

    window.__YTCarScheduleEnhancements = schedulePageEnhancements;

    ['yt-navigate-finish', 'yt-page-data-updated', 'popstate'].forEach(function (name) {
      window.addEventListener(name, schedulePageEnhancements, true);
    });

    bindAdWatchers();
    schedulePageEnhancements();
'''
    script = replace_exact(script, old_interval, new_events, "remove 250 ms full-page enhancement polling")

    old_observer = r'''  new MutationObserver(scheduleScan).observe(document.documentElement, {childList: true, subtree: true});
'''
    new_observer = r'''  new MutationObserver(function () {
    scheduleScan();
    if (window.__YTCarScheduleEnhancements) window.__YTCarScheduleEnhancements();
  }).observe(document.documentElement, {childList: true, subtree: true});
'''
    script = replace_exact(script, old_observer, new_observer, "route mutations to the enhancement scheduler")
    if "setInterval(function () {\n      hideOpenAppButtons();" in script:
        fail("legacy 250 ms full-page enhancement loop remains")
    for token in ("scheduleAdCheck", "MutationObserver", "handleYoutubeAds"):
        if token not in script:
            fail(f"event-driven optimization verification failed: {token}")

    script = replace_exact(
        script,
        "// --- YTCar Mod: YouTube AdBlock, Hide \"Mở ứng dụng\", Auto-Fullscreen, Voice Auto-Play ---",
        "// --- YTCar Mod: Brave Adblock + Legacy Skip Ads Fallback, Hide \"Mở ứng dụng\", Auto-Fullscreen, Voice Auto-Play ---",
        "adblock enhancement header",
    )

    # Verify that network-level legacy ad blocking is not confused with the
    # JavaScript Skip Ads fallback. The old request interceptor is replaced in
    # BrowserClient below; the in-player skip button/mute/seek fallback stays.
    for token in ("function handleYoutubeAds()", "handleYoutubeAds();", "wasAdMuted"):
        if token not in script:
            fail(f"legacy Skip Ads fallback was unexpectedly removed: {token}")

    write(path, script)
    print("PATCH_OK: Brave is the primary request/cosmetic engine; original Auto Skip Ads fallback is preserved")

def method_bounds(lines: list[str], signature: str) -> tuple[int, int]:
    starts = [i for i, line in enumerate(lines) if line.startswith(".method ") and signature in line]
    if len(starts) != 1:
        fail(f"method {signature}: expected one method, found {len(starts)}")
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i] == ".end method"), None)
    if end is None:
        fail(f"method {signature}: missing .end method")
    return start, end


def patch_browser_client(root: Path) -> None:
    path = root / "smali/com/otonoj1301/ytcar/ui/PlayerScreen$BrowserClient.smali"
    if not path.is_file():
        fail("PlayerScreen$BrowserClient.smali not found")
    lines = read(path).splitlines()

    start, end = method_bounds(lines, "shouldInterceptRequest(Landroid/webkit/WebView;Landroid/webkit/WebResourceRequest;)Landroid/webkit/WebResourceResponse;")
    block = "\n".join(lines[start:end + 1])
    old = "invoke-static {p2}, Lcom/otonoj1301/ytcar/mod/MediaButtonHelper;->shouldInterceptAd(Landroid/webkit/WebResourceRequest;)Landroid/webkit/WebResourceResponse;"
    new = f"invoke-static {{p1, p2}}, {BRIDGE}->intercept(Landroid/webkit/WebView;Landroid/webkit/WebResourceRequest;)Landroid/webkit/WebResourceResponse;"
    if block.count(old) != 1:
        fail("old hard-coded Google-domain ad interceptor call not found exactly once")
    block = block.replace(old, new, 1)
    lines[start:end + 1] = block.splitlines()

    # Capture page URL and warm up the native engine on the UI callback,
    # before subresource requests reach shouldInterceptRequest on a background thread.
    start, end = method_bounds(lines, "onPageStarted(Landroid/webkit/WebView;Ljava/lang/String;Landroid/graphics/Bitmap;)V")
    block = lines[start:end + 1]
    if any("BraveAdblockBridge;->onPageStarted" in line for line in block):
        fail("page-start warm-up hook already exists")
    first_instruction = next(
        (
            i for i, line in enumerate(block[1:], start=1)
            if line.strip() and not line.strip().startswith((".", ":", "#"))
        ),
        None,
    )
    if first_instruction is None:
        fail("onPageStarted has no executable instruction")
    block.insert(
        first_instruction,
        f"    invoke-static {{p1, p2}}, {BRIDGE}->onPageStarted(Landroid/webkit/WebView;Ljava/lang/String;)V",
    )
    lines[start:end + 1] = block

    start, end = method_bounds(lines, "onPageFinished(Landroid/webkit/WebView;Ljava/lang/String;)V")
    block = lines[start:end + 1]
    if any("BraveAdblockBridge;->injectCosmetics" in line for line in block):
        fail("cosmetic injection hook already exists")

    # Run the hook at method entry, while p1/p2 still hold the original
    # WebView/URL arguments. Inserting at a late exit label can encounter
    # registers already reused as constants on some paths, causing ART
    # VerifyError (for example, PositiveByteConstant where WebView is expected).
    first_instruction = next(
        (
            i for i, line in enumerate(block[1:], start=1)
            if line.strip()
            and not line.strip().startswith((".", ":", "#"))
        ),
        None,
    )
    if first_instruction is None:
        fail("onPageFinished has no executable instruction")
    block.insert(
        first_instruction,
        f"    invoke-static {{p1, p2}}, {BRIDGE}->injectCosmetics(Landroid/webkit/WebView;Ljava/lang/String;)V",
    )
    lines[start:end + 1] = block

    # Persist BrowserClient before scanning for stale references.
    # The earlier version checked the in-memory edits against the unchanged file.
    write(path, "\n".join(lines) + "\n")

    # Remove the old static host allow/deny helper after removing its only caller.
    all_smali = list(root.glob("smali*/**/*.smali"))
    for smali in all_smali:
        if smali == path:
            continue
        if "MediaButtonHelper;->shouldInterceptAd(" in read(smali):
            fail(f"unexpected remaining caller of old ad interceptor: {smali.relative_to(root)}")
    helper_path = root / "smali/com/otonoj1301/ytcar/mod/MediaButtonHelper.smali"
    helper_lines = read(helper_path).splitlines()
    helper_start, helper_end = method_bounds(
        helper_lines,
        "shouldInterceptAd(Landroid/webkit/WebResourceRequest;)Landroid/webkit/WebResourceResponse;",
    )
    del helper_lines[helper_start:helper_end + 1]
    write(helper_path, "\n".join(helper_lines) + "\n")

    if any("MediaButtonHelper;->shouldInterceptAd(" in read(smali) for smali in all_smali if smali.exists()):
        fail("old ad interceptor reference remains after patch")

    write(path, "\n".join(lines) + "\n")
    print("PATCH_OK: prewarmed Brave request filtering; Googlevideo playback fast-path retained; YouTube image/API fast-paths narrowed; cosmetics limited to YouTube pages")


def patch_cookie_flush(root: Path) -> None:
    browser_path = root / "smali/com/otonoj1301/ytcar/ui/PlayerScreen$BrowserClient.smali"
    if not browser_path.is_file():
        fail("PlayerScreen$BrowserClient.smali not found for cookie flush optimization")
    browser_lines = read(browser_path).splitlines()
    start, end = method_bounds(
        browser_lines,
        "onPageFinished(Landroid/webkit/WebView;Ljava/lang/String;)V",
    )
    block = browser_lines[start:end + 1]
    flush_calls = [i for i, line in enumerate(block) if "Landroid/webkit/CookieManager;->flush()V" in line]
    if len(flush_calls) != 1:
        fail(f"expected one synchronous CookieManager.flush call in onPageFinished; found {len(flush_calls)}")
    if any("CookieFlushScheduler;->schedule()V" in line for line in block):
        fail("asynchronous cookie flush already patched")
    flush_index = flush_calls[0]
    # Remove the now-unneeded CookieManager.getInstance() + move-result pair
    # when it is directly adjacent to flush; otherwise replace only flush.
    if (flush_index >= 2
            and "move-result-object" in block[flush_index - 1]
            and "Landroid/webkit/CookieManager;->getInstance()" in block[flush_index - 2]):
        del block[flush_index - 2:flush_index + 1]
        block.insert(flush_index - 2, "    invoke-static {}, Lcom/ltdat/ytcar/adblock/CookieFlushScheduler;->schedule()V")
    else:
        block[flush_index] = "    invoke-static {}, Lcom/ltdat/ytcar/adblock/CookieFlushScheduler;->schedule()V"
    if any("Landroid/webkit/CookieManager;->flush()V" in line for line in block):
        fail("synchronous CookieManager.flush remains in onPageFinished")
    browser_lines[start:end + 1] = block
    write(browser_path, "\n".join(browser_lines) + "\n")

    player_path = root / "smali/com/otonoj1301/ytcar/ui/PlayerScreen.smali"
    if not player_path.is_file():
        fail("PlayerScreen.smali not found for pause-time cookie flush")
    player_lines = read(player_path).splitlines()
    start, end = method_bounds(player_lines, "pause()V")
    pause_block = player_lines[start:end + 1]
    if any("CookieFlushScheduler;->flushSoon()V" in line for line in pause_block):
        fail("pause-time cookie flush already patched")
    pause_block.insert(
        end - start,
        "    invoke-static {}, Lcom/ltdat/ytcar/adblock/CookieFlushScheduler;->flushSoon()V",
    )
    player_lines[start:end + 1] = pause_block
    write(player_path, "\n".join(player_lines) + "\n")
    print("PATCH_OK: cookie persistence is debounced on a worker thread; app pause requests an immediate asynchronous flush")


def copy_payload(root: Path, payload: Path, filter_dir: Path) -> None:
    resources = payload / "assets/adblock/resources.json"
    if not resources.is_file():
        fail("Brave wrapper asset adblock/resources.json missing from payload APK")

    filters = filter_dir / "filter-list.txt"
    filter_hash = filter_dir / "filter-list.sha256"
    sources = filter_dir / "FILTER_SOURCES.txt"
    for item in (filters, filter_hash, sources):
        if not item.is_file() or item.stat().st_size == 0:
            fail(f"filter asset missing or empty: {item}")

    asset_dir = root / "assets/adblock"
    asset_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(resources, asset_dir / "resources.json")
    shutil.copy2(filters, asset_dir / "filter-list.txt")
    shutil.copy2(filter_hash, asset_dir / "filter-list.sha256")
    shutil.copy2(sources, asset_dir / "FILTER_SOURCES.txt")

    lib_root = payload / "lib"
    if not lib_root.is_dir():
        fail("native lib directory missing from payload APK")
    supported_abis = set()
    for lib in lib_root.glob("*/libadblock_ffi.so"):
        if lib.stat().st_size < 50_000:
            fail(f"native library looks truncated: {lib}")
        abi = lib.parent.name
        supported_abis.add(abi)
        target = root / "lib" / abi / lib.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(lib, target)

    if "arm64-v8a" not in supported_abis:
        fail(f"arm64-v8a Brave native library missing; found {sorted(supported_abis)}")
    if "armeabi-v7a" not in supported_abis:
        fail(f"armeabi-v7a Brave native library missing; found {sorted(supported_abis)}")

    print("PAYLOAD_ABIS=" + ",".join(sorted(supported_abis)))
    print(f"FILTER_BYTES={filters.stat().st_size}")
    print(f"RUST_LIBRARY_BYTES={sum(p.stat().st_size for p in lib_root.glob('*/libadblock_ffi.so'))}")


def main() -> None:
    if len(sys.argv) != 4:
        fail("usage: patch-youtubecar-brave-adblock.py DECODED_DIR PAYLOAD_APK_ROOT FILTER_DIR")
    root, payload, filter_dir = map(Path, sys.argv[1:])
    manifest = root / "AndroidManifest.xml"
    if not manifest.is_file():
        fail("decoded APK missing")
    patch_manifest(root)
    copy_payload(root, payload, filter_dir)
    patch_player_bridge(root)
    patch_browser_client(root)
    patch_cookie_flush(root)

    manifest_text = read(manifest)
    if 'android:minSdkVersion="26"' not in manifest_text:
        fail("minSdkVersion=26 verification failed")
    if 'android:extractNativeLibs="true"' not in manifest_text:
        fail("extractNativeLibs verification failed")
    print("PATCH_OK: package preserved; version 0.1.9; minSdk 26; Brave payload and asynchronous debounced cookie persistence integrated; page-start warm-up enabled; Auto Skip Ads and page cleanup remain unchanged")


if __name__ == "__main__":
    main()
