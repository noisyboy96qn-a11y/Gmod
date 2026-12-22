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
    manifest.set(ANDROID + "versionCode", "27")
    manifest.set(ANDROID + "versionName", "0.1.11")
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

    # Re-plan the status timer when playback state changes. Playback keeps its
    # one-second position refresh; paused/idle pages no longer run a one-second
    # DOM scan/report loop.
    old_media_events = r'''      ['play', 'playing'].forEach(function (event) { v.addEventListener(event, function () {
        if (background) { if (!v.paused) v.pause(); return; }
        if (fullView && fullVideo && v !== fullVideo && !navigationPending) {
          if (!v.paused) v.pause();
          return;
        }
        if (facebookReels() && !navigationPending && viewAnchor && Date.now() < viewAnchor.until &&
            v !== viewAnchor.video) { if (!v.paused) v.pause(); return; }
        if (v === activeVideo || v === preferredVideo || naturalLayout(function () { return area(v) > 0; })) {
          preferredVideo = v;
          starts.set(v, ++sequence);
        }
        report();
      }); });
      ['pause', 'ended', 'durationchange', 'loadedmetadata', 'seeked', 'ratechange', 'emptied']
        .forEach(function (event) { v.addEventListener(event, report); });'''
    new_media_events = r'''      ['play', 'playing'].forEach(function (event) { v.addEventListener(event, function () {
        if (background) { if (!v.paused) v.pause(); return; }
        if (fullView && fullVideo && v !== fullVideo && !navigationPending) {
          if (!v.paused) v.pause();
          return;
        }
        if (facebookReels() && !navigationPending && viewAnchor && Date.now() < viewAnchor.until &&
            v !== viewAnchor.video) { if (!v.paused) v.pause(); return; }
        if (v === activeVideo || v === preferredVideo || naturalLayout(function () { return area(v) > 0; })) {
          preferredVideo = v;
          starts.set(v, ++sequence);
        }
        report();
        schedulePoll();
      }); });
      ['pause', 'ended', 'durationchange', 'loadedmetadata', 'seeked', 'ratechange', 'emptied']
        .forEach(function (event) {
          v.addEventListener(event, function () {
            report();
            schedulePoll();
          });
        });'''
    script = replace_exact(script, old_media_events, new_media_events, "adaptive media event scheduling")

    old_scan_schedule = r'''  function scheduleScan() {
    navigationDirty = true;
    if (scanTimer !== null) return;
    scanTimer = window.setTimeout(function () {
      scanTimer = null;
      scan();
    }, 250);
  }'''
    new_scan_schedule = r'''  function scheduleScan() {
    navigationDirty = true;
    if (scanTimer !== null) return;
    scanTimer = window.setTimeout(function () {
      scanTimer = null;
      scan();
      report();
      schedulePoll();
    }, 250);
  }'''
    script = replace_exact(script, old_scan_schedule, new_scan_schedule, "mutation-triggered scan/report")

    old_poll_schedule = r'''  function schedulePoll() {
    if (pollTimer !== null) window.clearTimeout(pollTimer);
    pollTimer = window.setTimeout(function () {
      pollTimer = null;
      scan();
      report();
      schedulePoll();
    }, background || !hostVisible ? 5000 : 1000);
  }'''
    new_poll_schedule = r'''  var lastSafetyScanAt = 0;
  function schedulePoll() {
    if (pollTimer !== null) window.clearTimeout(pollTimer);
    var current = activeVideo;
    if (!current || current.paused || current.ended)
      current = selectedVideo || preferredVideo || current;
    var currentlyPlaying = !!(current && !current.paused && !current.ended);
    var delay = background || !hostVisible || !currentlyPlaying ? 5000 : 1000;
    pollTimer = window.setTimeout(function () {
      pollTimer = null;
      var now = Date.now();
      // MutationObserver handles normal player insertion/removal. Keep a
      // low-frequency safety scan in case a site mutates video state silently.
      if (now - lastSafetyScanAt >= 5000) {
        lastSafetyScanAt = now;
        scan();
      }
      var latest = activeVideo;
      if (!latest || latest.paused || latest.ended)
        latest = selectedVideo || preferredVideo || latest;
      var playingNow = !!(latest && !latest.paused && !latest.ended);
      // Position updates are needed during playback; paused/idle state is
      // refreshed by media events and the slower five-second safety pass.
      if (background || !hostVisible || playingNow) report();
      schedulePoll();
    }, delay);
  }'''
    script = replace_exact(script, old_poll_schedule, new_poll_schedule, "adaptive playback polling")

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
          adPlayerObserver = new MutationObserver(function () {
            scheduleAdCheck();
            schedulePageEnhancements();
          });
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
    new_observer = r'''  function mutationNodeMatches(node, selector) {
    if (!node) return false;
    if (node.nodeType === 3) {
      var parent = node.parentElement;
      return !!(parent && parent.closest && parent.closest(selector));
    }
    if (node.nodeType !== 1) return false;
    if (node.matches && node.matches(selector)) return true;
    return !!(node.querySelector && node.querySelector(selector));
  }

  var mutationReportTimer = null;
  function scheduleMutationReport() {
    if (mutationReportTimer !== null) return;
    mutationReportTimer = window.setTimeout(function () {
      mutationReportTimer = null;
      report();
    }, 250);
  }

  function handleDocumentMutations(records) {
    var videoChanged = false;
    var navigationChanged = false;
    var interactiveSelector = 'a[href],button,[role="button"],[aria-label],[title],[data-testid]';

    for (var i = 0; i < records.length; i++) {
      var record = records[i];
      var target = record.target && record.target.nodeType === 1
        ? record.target : record.target && record.target.parentElement;

      if (target && target.closest) {
        if (target.closest('video')) videoChanged = true;
        if (target.closest(interactiveSelector)) navigationChanged = true;
      }

      var added = record.addedNodes || [];
      var removed = record.removedNodes || [];
      for (var a = 0; a < added.length; a++) {
        if (!videoChanged && mutationNodeMatches(added[a], 'video')) videoChanged = true;
        if (!navigationChanged && mutationNodeMatches(added[a], interactiveSelector)) navigationChanged = true;
      }
      for (var r = 0; r < removed.length; r++) {
        if (!videoChanged && mutationNodeMatches(removed[r], 'video')) videoChanged = true;
        if (!navigationChanged && mutationNodeMatches(removed[r], interactiveSelector)) navigationChanged = true;
      }
      if (videoChanged && navigationChanged) break;
    }

    if (videoChanged) scheduleScan();
    if (navigationChanged) {
      navigationDirty = true;
      scheduleMutationReport();
    }
    if ((navigationChanged || videoChanged) &&
        window.__YTCarScheduleEnhancements && youtube()) {
      window.__YTCarScheduleEnhancements();
    }
  }

  new MutationObserver(handleDocumentMutations)
    .observe(document.documentElement, {childList: true, subtree: true});
'''
    script = replace_exact(script, old_observer, new_observer, "install selective document observer")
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
    print("PATCH_OK: Brave primary engine; Skip Ads fallback retained; adaptive polling and selective DOM observers enabled")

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



def patch_phone_media_lock(root: Path) -> None:
    """
    Remove only the source APK's phone-mode branch that marks the current
    page as background after every media-state message. That branch pauses
    all HTML media and rejects play commands on non-car hosts.
    Tab-switch, inactive-screen, and destroy-time pauses remain untouched.
    """
    path = root / "smali/com/otonoj1301/ytcar/ui/PlayerScreen.smali"
    if not path.is_file():
        fail("PlayerScreen.smali not found for phone media unlock")
    source = read(path)

    blocked = r'''    if-nez v8, :cond_5

    const-string v7, "window.YTCarPlayer && window.YTCarPlayer.setBackground(true)"

    invoke-direct {v0, v1, v7}, Lcom/otonoj1301/ytcar/ui/PlayerScreen;->tabJavascript(Lcom/otonoj1301/ytcar/ui/PlayerScreen$BrowserTab;Ljava/lang/String;)V

    .line 709
    :cond_5'''
    count = source.count(blocked)
    if count != 1:
        fail(f"phone-only media lock block: expected one exact match, found {count}")

    # Keep :cond_5 as the destination of the preceding same-origin check;
    # remove only the host.isCar()==false media-pause branch.
    source = source.replace(
        blocked,
        r'''    .line 709
    :cond_5''',
        1,
    )
    if blocked in source:
        fail("phone-only media lock block remains after patch")

    # Ensure the independent tab-switch and lifecycle pause paths still exist.
    for required in (
        "window.YTCarPlayer && window.YTCarPlayer.setBackground(true)",
        "method public deactivate()V",
        "method public destroy()V",
    ):
        if required not in source:
            fail(f"required background/lifecycle protection missing: {required}")

    write(path, source)
    print("PATCH_OK: phone-mode forced background pause removed; inactive-tab and lifecycle pauses preserved")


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
    patch_phone_media_lock(root)

    manifest_text = read(manifest)
    if 'android:minSdkVersion="26"' not in manifest_text:
        fail("minSdkVersion=26 verification failed")
    if 'android:extractNativeLibs="true"' not in manifest_text:
        fail("extractNativeLibs verification failed")
    print("PATCH_OK: package preserved; version 0.1.11; phone media unlocked; inactive-tab/lifecycle pauses preserved; Brave/Skip Ads and adaptive performance optimizations retained")


if __name__ == "__main__":
    main()
