package com.ltdat.ytcar.adblock;

import android.content.Context;
import android.net.Uri;
import android.os.SystemClock;
import android.util.Base64;
import android.util.Log;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;

import org.json.JSONObject;
import org.mlm.adblock.AdblockEngine;

import java.lang.ref.WeakReference;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.File;
import java.security.MessageDigest;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.WeakHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

public final class BraveAdblockBridge {
    private static final String TAG = "YTCarBraveAdblock";
    private static final Object LOCK = new Object();
    private static final long INIT_RETRY_MS = 30_000L;
    private static final long REQUEST_INIT_WAIT_MS = 0L;
    private static final ExecutorService INIT = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "YTCar-BraveInit");
        t.setDaemon(true);
        return t;
    });
    private static final ExecutorService COSMETICS = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "YTCar-BraveCosmetics");
        t.setDaemon(true);
        return t;
    });

    private static final Map<WebView, String> PAGE_URLS =
            Collections.synchronizedMap(new WeakHashMap<>());
    private static final Map<WebView, String> PENDING_COSMETICS =
            Collections.synchronizedMap(new WeakHashMap<>());
    private static final AtomicLong CHECKED = new AtomicLong();
    private static final AtomicLong CACHE_HITS = new AtomicLong();
    private static final AtomicLong BLOCKED = new AtomicLong();
    private static final AtomicLong FAILED_OPEN = new AtomicLong();
    private static final AtomicLong FAST_ALLOWED = new AtomicLong();
    private static final AtomicLong EXCEPTIONS = new AtomicLong();
    private static final Map<String, AdblockEngine.Decision> DECISION_CACHE =
            Collections.synchronizedMap(new LinkedHashMap<String, AdblockEngine.Decision>(256, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, AdblockEngine.Decision> eldest) {
                    return size() > 1024;
                }
            });
    private static final Map<String, AdblockEngine.Cosmetics> COSMETIC_CACHE =
            Collections.synchronizedMap(new LinkedHashMap<String, AdblockEngine.Cosmetics>(16, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, AdblockEngine.Cosmetics> eldest) {
                    return size() > 32;
                }
            });

    private static volatile Context appContext;
    private static volatile AdblockEngine engine;
    private static volatile String YOUTUBE_SCRIPTLETS = "";
    private static volatile String YOUTUBE_BOOTSTRAP_SCRIPT;
    private static volatile String YOUTUBE_DOCUMENT_START_SCRIPT;
    private static volatile boolean started;
    private static volatile long lastInitAttemptMs;
    private static volatile CountDownLatch initDone = new CountDownLatch(0);

    private BraveAdblockBridge() {}

    // Called from WebViewClient.onPageStarted on the UI thread.
    // Capture View-owned state here, not from shouldInterceptRequest's background thread.
    public static void onPageStarted(WebView view, String page) {
        if (view == null) return;
        try {
            Context context = view.getContext();
            Context application = context == null ? null : context.getApplicationContext();
            if (application != null) appContext = application;
            if (page != null) PAGE_URLS.put(view, page);
            synchronized (PENDING_COSMETICS) {
                PENDING_COSMETICS.remove(view);
            }
            ensureInit(application);
        } catch (Throwable error) {
            Log.e(TAG, "Unable to prepare Brave engine from onPageStarted", error);
        }
    }

    private static void ensureInit(Context context) {
        if (context != null) {
            Context application = context.getApplicationContext();
            if (application != null) appContext = application;
        }
        final Context application = appContext;
        if (application == null || engine != null) return;

        long now = SystemClock.elapsedRealtime();
        synchronized (LOCK) {
            if (engine != null) return;
            if (started && now - lastInitAttemptMs < INIT_RETRY_MS) return;

            started = true;
            lastInitAttemptMs = now;
            final CountDownLatch attemptDone = new CountDownLatch(1);
            initDone = attemptDone;
            try {
                INIT.execute(() -> {
                    AdblockEngine candidate = null;
                    try {
                        Log.i(TAG, "Brave initialization started");
                        long initStarted = SystemClock.elapsedRealtime();
                        String expectedHash = read(application, "adblock/filter-list.sha256").trim().toLowerCase(java.util.Locale.ROOT);
                        if (!expectedHash.matches("[0-9a-f]{64}")) {
                            throw new IllegalStateException("Brave filter-list SHA-256 asset is invalid");
                        }
                        File cacheFile = new File(application.getCacheDir(), "ytcar-brave-v2-" + expectedHash + ".bin");
                        candidate = AdblockEngine.create();
                        boolean cacheHit = cacheFile.isFile() && cacheFile.length() > 0
                                && candidate.deserializeFrom(cacheFile);
                        if (cacheHit) {
                            Log.i(TAG, "BRAVE_CACHE_HIT: compiled filter engine loaded from disk");
                        } else {
                            try { candidate.close(); } catch (Throwable ignored) {}
                            candidate = AdblockEngine.create();
                            String rules = read(application, "adblock/filter-list.txt");
                            if (rules.trim().isEmpty()) {
                                throw new IllegalStateException("Brave filter list is empty");
                            }
                            String actualHash = sha256(rules);
                            if (!expectedHash.equals(actualHash)) {
                                throw new IllegalStateException("Brave filter-list checksum mismatch");
                            }
                            Log.i(TAG, "BRAVE_CACHE_MISS: compiling " + rules.length()
                                    + " chars / " + countLines(rules) + " lines");
                            if (!candidate.loadFilterList(rules)) {
                                throw new IllegalStateException("Brave filter list rejected");
                            }
                            if (candidate.serializeTo(cacheFile)) {
                                Log.i(TAG, "BRAVE_CACHE_SAVED: compiled filter engine cached");
                            } else {
                                Log.w(TAG, "Unable to persist compiled Brave filter cache");
                            }
                        }

                        String resources = read(application, "adblock/resources.json");
                        if (!candidate.loadResources(resources)) {
                            throw new IllegalStateException("Brave resources rejected");
                        }

                        // Precompute page-scoped uBlock scriptlets on the worker before
                        // any WebView needs them at document start. The fixed early
                        // bootstrap remains available even on the first cold-start page.
                        StringBuilder scriptlets = new StringBuilder();
                        String previousScript = "";
                        String[] youtubePages = new String[] {
                                "https://www.youtube.com/watch?v=ytcar",
                                "https://m.youtube.com/watch?v=ytcar",
                                "https://youtube.com/watch?v=ytcar"
                        };
                        for (String youtubePage : youtubePages) {
                            AdblockEngine.Cosmetics pageCosmetics = candidate.cosmetics(youtubePage);
                            String pageScript = pageCosmetics == null || pageCosmetics.js == null
                                    ? "" : pageCosmetics.js;
                            if (!pageScript.isEmpty() && !pageScript.equals(previousScript)
                                    && scriptlets.length() + pageScript.length() <= 262144) {
                                if (scriptlets.length() > 0) scriptlets.append("\n");
                                scriptlets.append(pageScript);
                                previousScript = pageScript;
                            }
                        }
                        YOUTUBE_SCRIPTLETS = scriptlets.toString();
                        String bootstrap = read(application, "adblock/youtube-document-start.js");
                        YOUTUBE_BOOTSTRAP_SCRIPT = bootstrap;
                        String documentScript = bootstrap;
                        if (!bootstrap.isEmpty() && !YOUTUBE_SCRIPTLETS.isEmpty()
                                && bootstrap.length() + YOUTUBE_SCRIPTLETS.length() <= 524288) {
                            documentScript = bootstrap
                                    + "\n;(function(){try{"
                                    + "if(window.__YTCarBraveScriptletsInjected)return;"
                                    + YOUTUBE_SCRIPTLETS
                                    + "\nwindow.__YTCarBraveScriptletsInjected=true;"
                                    + "}catch(e){}})();";
                        }
                        YOUTUBE_DOCUMENT_START_SCRIPT = documentScript;
                        Log.i(TAG, "BRAVE_DOCUMENT_SCRIPTLETS_READY chars=" + YOUTUBE_SCRIPTLETS.length()
                                + " documentStartBytes=" + documentScript.length());

                        engine = candidate;
                        candidate = null;
                        flushPendingCosmetics();
                        Log.i(TAG, "BRAVE_READY: cache=" + (cacheFile.isFile() ? "available" : "not-saved")
                                + " initMs=" + (SystemClock.elapsedRealtime() - initStarted));
                        pruneOldCaches(application.getCacheDir(), cacheFile.getName());
                    } catch (Throwable error) {
                        if (candidate != null) {
                            try { candidate.close(); } catch (Throwable ignored) {}
                        }
                        Log.e(TAG, "BRAVE_INIT_FAILED: requests fail open until retry", error);
                    } finally {
                        attemptDone.countDown();
                    }
                });
            } catch (Throwable error) {
                Log.e(TAG, "Unable to schedule Brave initialization", error);
                attemptDone.countDown();
            }
        }
    }

    public static WebResourceResponse intercept(WebView view, WebResourceRequest request) {
        try {
            if (view == null || request == null || request.getUrl() == null) return null;
            if (request.isForMainFrame()) return null;

            Uri uri = request.getUrl();
            String url = uri.toString();
            if (!url.startsWith("http://") && !url.startsWith("https://")) return null;

            // Preserve YouTube video and in-stream ad media. Brave's general
            // lists can classify googlevideo playback segments as ad-like media;
            // blocking one segment stalls the player indefinitely. The legacy
            // in-player Skip Ads routine remains responsible for in-stream ads.
            if (isFastPathYoutubeInfrastructure(uri)) {
                FAST_ALLOWED.incrementAndGet();
                return null;
            }

            // No WebView methods are called here: Android invokes this callback
            // on a thread other than the UI thread.
            ensureInit(null);
            AdblockEngine active = engine;
            if (active == null) {
                CountDownLatch waitForInit = initDone;
                if (waitForInit.getCount() > 0) {
                    try {
                        waitForInit.await(REQUEST_INIT_WAIT_MS, TimeUnit.MILLISECONDS);
                    } catch (InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                    }
                }
                active = engine;
            }
            if (active == null) {
                FAILED_OPEN.incrementAndGet();
                return null;
            }

            String source;
            synchronized (PAGE_URLS) {
                source = PAGE_URLS.get(view);
            }
            if (source == null || (!source.startsWith("http://") && !source.startsWith("https://"))) {
                source = url;
            }

            String accept = null;
            String fetchDest = null;
            Map<String, String> headers = request.getRequestHeaders();
            if (headers != null) {
                for (Map.Entry<String, String> header : headers.entrySet()) {
                    if ("accept".equalsIgnoreCase(header.getKey())) {
                        accept = header.getValue();
                    } else if ("sec-fetch-dest".equalsIgnoreCase(header.getKey())) {
                        fetchDest = header.getValue();
                    }
                }
            }

            String type = requestType(uri, accept, fetchDest);
            // Source matching depends on document origin, not per-video path/query.
            // This improves cache reuse across YouTube video navigations.
            String httpMethod = request.getMethod();
            if (httpMethod == null || httpMethod.isEmpty()) httpMethod = "GET";
            String cacheKey = httpMethod.toUpperCase(java.util.Locale.ROOT)
                    + "\n" + type + "\n" + sourceOrigin(source) + "\n" + url;
            AdblockEngine.Decision decision;
            synchronized (DECISION_CACHE) {
                decision = DECISION_CACHE.get(cacheKey);
            }
            if (decision == null) {
                long checkStartedNs = SystemClock.elapsedRealtimeNanos();
                String httpMethod = request.getMethod();
                if (httpMethod == null || httpMethod.isEmpty()) httpMethod = "GET";
                decision = active.check(url, source, type, httpMethod);
                long checkMs = (SystemClock.elapsedRealtimeNanos() - checkStartedNs) / 1_000_000L;
                if (checkMs >= 12L) {
                    Log.w(TAG, "SLOW_FILTER_CHECK ms=" + checkMs
                            + " host=" + uri.getHost() + " type=" + type);
                }
                synchronized (DECISION_CACHE) {
                    DECISION_CACHE.put(cacheKey, decision);
                }
            } else {
                CACHE_HITS.incrementAndGet();
            }
            long checked = CHECKED.incrementAndGet();
            if (decision.exception) {
                long exceptions = EXCEPTIONS.incrementAndGet();
                if (exceptions <= 10 || exceptions % 100 == 0) {
                    Log.d(TAG, "BRAVE_EXCEPTION host=" + uri.getHost()
                            + " type=" + type + " important=" + decision.important);
                }
            }

            if (decision.rewritten != null && !decision.rewritten.isEmpty()
                    && !decision.rewritten.equals(url)) {
                BLOCKED.incrementAndGet();
                Log.i(TAG, "Brave rewrote request host=" + uri.getHost() + " type=" + type);
                return redirect(decision.rewritten);
            }

            if (decision.redirect != null && !decision.redirect.isEmpty()) {
                WebResourceResponse replacement = data(decision.redirect);
                if (replacement != null) {
                    BLOCKED.incrementAndGet();
                    Log.i(TAG, "Brave served redirect host=" + uri.getHost() + " type=" + type);
                    return replacement;
                }
                if (decision.redirect.startsWith("http://")
                        || decision.redirect.startsWith("https://")) {
                    BLOCKED.incrementAndGet();
                    return redirect(decision.redirect);
                }
            }

            if (decision.matched) {
                long blocked = BLOCKED.incrementAndGet();
                if (blocked <= 20 || blocked % 50 == 0) {
                    Log.i(TAG, "BRAVE_BLOCKED count=" + blocked
                            + " host=" + uri.getHost() + " type=" + type
                            + " important=" + decision.important);
                }
                return empty();
            }

            if (checked % 250 == 0) {
                Log.i(TAG, "BRAVE_STATS checked=" + checked
                        + " cacheHits=" + CACHE_HITS.get()
                        + " blocked=" + BLOCKED.get()
                        + " failOpen=" + FAILED_OPEN.get()
                        + " fastAllowed=" + FAST_ALLOWED.get()
                        + " exceptions=" + EXCEPTIONS.get());
            }
            return null;
        } catch (Throwable error) {
            FAILED_OPEN.incrementAndGet();
            Log.w(TAG, "BRAVE_REQUEST_FAILED_OPEN", error);
            return null;
        }
    }

    /**
     * Returns the YouTube-only document-start script. The static response
     * pruner is always present; filter-list scriptlets are appended when the
     * Rust engine has finished compiling them on the initialization worker.
     */
    public static String documentStartScript(WebView view) {
        if (view == null) return "";
        try {
            Context context = view.getContext();
            Context application = context == null ? null : context.getApplicationContext();
            if (application == null) application = appContext;
            if (application == null) return "";
            appContext = application;
            ensureInit(application);

            String ready = YOUTUBE_DOCUMENT_START_SCRIPT;
            if (ready != null) return ready;

            String bootstrap = YOUTUBE_BOOTSTRAP_SCRIPT;
            if (bootstrap == null) {
                bootstrap = read(application, "adblock/youtube-document-start.js");
                YOUTUBE_BOOTSTRAP_SCRIPT = bootstrap;
            }
            if (bootstrap.trim().isEmpty()) return "";
            Log.i(TAG, "BRAVE_DOCUMENT_START_READY bootstrapOnly bytes=" + bootstrap.length());
            return bootstrap;
        } catch (Throwable error) {
            Log.w(TAG, "Unable to load YouTube document-start filter; fail open", error);
            return "";
        }
    }

    public static void injectCosmetics(WebView view, String page) {
        if (view == null || page == null) return;
        if (!youtube(Uri.parse(page).getHost())) return;

        PAGE_URLS.put(view, page);
        synchronized (PENDING_COSMETICS) {
            PENDING_COSMETICS.put(view, page);
        }
        ensureInit(appContext);
        dispatchPendingCosmetics(view);
    }

    // Generate cosmetic rules off the WebView UI thread and cache by page URL.
    private static void dispatchPendingCosmetics(WebView view) {
        if (view == null || engine == null) return;
        String page;
        synchronized (PENDING_COSMETICS) {
            page = PENDING_COSMETICS.remove(view);
        }
        if (page == null) return;

        WeakReference<WebView> viewRef = new WeakReference<>(view);
        try {
            COSMETICS.execute(() -> {
                AdblockEngine active = engine;
                if (active == null) return;

                AdblockEngine.Cosmetics cosmetics;
                synchronized (COSMETIC_CACHE) {
                    cosmetics = COSMETIC_CACHE.get(page);
                }
                if (cosmetics == null) {
                    cosmetics = active.cosmetics(page);
                    if (cosmetics != null) {
                        synchronized (COSMETIC_CACHE) {
                            COSMETIC_CACHE.put(page, cosmetics);
                        }
                    }
                }
                if (cosmetics == null) return;

                String css = cosmetics.css == null ? "" : cosmetics.css;
                String js = cosmetics.js == null ? "" : cosmetics.js;
                if (css.isEmpty() && js.isEmpty()) return;

                StringBuilder code = new StringBuilder("(function(){try{");
                if (!css.isEmpty()) {
                    code.append("var id='ytcar-brave-adblock-style';")
                        .append("var s=document.getElementById(id);")
                        .append("if(!s){s=document.createElement('style');s.id=id;")
                        .append("(document.head||document.documentElement).appendChild(s);}")
                        .append("s.textContent=").append(JSONObject.quote(css)).append(";");
                }
                if (!js.isEmpty()) {
                    code.append("if(!window.__YTCarBraveScriptletsInjected){try{")
                        .append("\n").append(js).append("\n")
                        .append("window.__YTCarBraveScriptletsInjected=true;}catch(e){}}");
                }
                code.append("}catch(e){}})();");
                String injection = code.toString();

                WebView target = viewRef.get();
                if (target == null) return;
                target.post(() -> {
                    String current;
                    synchronized (PAGE_URLS) {
                        current = PAGE_URLS.get(target);
                    }
                    if (page.equals(current)) {
                        target.evaluateJavascript(injection, null);
                        Log.d(TAG, "BRAVE_COSMETICS_INJECTED");
                    }
                });
            });
        } catch (Throwable error) {
            Log.w(TAG, "Unable to schedule Brave cosmetics", error);
        }
    }

    private static void flushPendingCosmetics() {
        Map<WebView, String> pending = new HashMap<>();
        synchronized (PENDING_COSMETICS) {
            pending.putAll(PENDING_COSMETICS);
        }
        for (Map.Entry<WebView, String> entry : pending.entrySet()) {
            WebView view = entry.getKey();
            if (view != null) dispatchPendingCosmetics(view);
        }
    }

    private static boolean isFastPathYoutubeInfrastructure(Uri uri) {
        String host = uri.getHost();
        if (host(host, "googlevideo.com")) {
            // Let ad-init XHRs such as /initplayback?...&oad= reach Brave's
            // network rules. Only actual /videoplayback media segments bypass
            // network checks; blocking those indiscriminately can stall video.
            return "/videoplayback".equals(uri.getPath());
        }

        String path = uri.getPath();
        if (host(host, "ytimg.com")) {
            // Only bypass known static player assets and video thumbnails.
            // Other ytimg requests remain eligible for Brave filtering.
            return path != null && (path.startsWith("/yts/")
                    || path.startsWith("/vi/")
                    || path.startsWith("/vi_webp/")
                    || path.startsWith("/an_webp/")
                    || path.startsWith("/sb/"));
        }

        if (host(host, "youtubei.googleapis.com")) {
            // Do not bypass the entire API host; preserve only core playback data.
            return "/youtubei/v1/player".equals(path)
                    || "/youtubei/v1/next".equals(path)
                    || "/youtubei/v1/browse".equals(path);
        }

        if (!host(host, "youtube.com") || path == null) return false;

        // Ad and measurement endpoints always remain under Brave evaluation.
        if (path.startsWith("/pagead/")
                || path.startsWith("/ptracking")
                || path.startsWith("/api/stats/ads")
                || path.startsWith("/api/stats/qoe")
                || path.startsWith("/get_midroll_info")) {
            return false;
        }

        return path.startsWith("/youtubei/v1/player")
                || path.startsWith("/youtubei/v1/next")
                || path.startsWith("/youtubei/v1/browse")
                || path.startsWith("/s/player/")
                || path.startsWith("/s/desktop/");
    }

    private static boolean youtube(String host) {
        return host(host, "youtube.com") || host(host, "youtube-nocookie.com");
    }

    private static boolean host(String host, String domain) {
        return host != null && (host.equalsIgnoreCase(domain)
                || host.toLowerCase(java.util.Locale.ROOT).endsWith("." + domain));
    }

    private static String sourceOrigin(String source) {
        try {
            Uri uri = Uri.parse(source);
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (scheme == null || host == null) return source;
            scheme = scheme.toLowerCase(java.util.Locale.ROOT);
            host = host.toLowerCase(java.util.Locale.ROOT);
            int port = uri.getPort();
            boolean defaultPort = port < 0 || ("https".equals(scheme) && port == 443)
                    || ("http".equals(scheme) && port == 80);
            return scheme + "://" + host + (defaultPort ? "" : ":" + port);
        } catch (Throwable ignored) {
            return source;
        }
    }

    private static String requestType(Uri uri, String accept, String fetchDest) {
        // YouTube's ad initplayback call is an XHR even though it lives on the
        // same CDN as normal video segments.
        if (host(uri.getHost(), "googlevideo.com") && "/initplayback".equals(uri.getPath())) {
            return "xmlhttprequest";
        }
        // Prefer Chromium's explicit destination, then MIME/Accept and URL hints.
        String mime = uri.getQueryParameter("mime");
        if (mime != null) {
            String value = mime.toLowerCase(java.util.Locale.ROOT);
            if (value.startsWith("video/") || value.startsWith("audio/")) return "media";
        }

        String dest = fetchDest == null ? "" : fetchDest.trim().toLowerCase(java.util.Locale.ROOT);
        switch (dest) {
            case "script": return "script";
            case "style": return "stylesheet";
            case "image": return "image";
            case "font": return "font";
            case "audio":
            case "video":
            case "track": return "media";
            case "iframe":
            case "frame": return "subdocument";
            case "document": return "document";
            case "empty": return "xmlhttprequest";
        }

        String accepted = accept == null ? "" : accept.toLowerCase(java.util.Locale.ROOT);
        if (accepted.contains("font/") || accepted.contains("woff") || accepted.contains("/opentype")) return "font";
        if (accepted.contains("javascript") || accepted.contains("ecmascript")) return "script";
        if (accepted.contains("text/css")) return "stylesheet";
        if (accepted.contains("image/")) return "image";
        if (accepted.contains("video/") || accepted.contains("audio/")) return "media";
        if (accepted.contains("json") || accepted.contains("xml") || accepted.contains("form-urlencoded")) return "xmlhttprequest";
        if (accepted.contains("text/html")) return "subdocument";

        String path = uri.getLastPathSegment() == null
                ? "" : uri.getLastPathSegment().toLowerCase(java.util.Locale.ROOT);
        if (path.endsWith(".js") || path.endsWith(".mjs")) return "script";
        if (path.endsWith(".css")) return "stylesheet";
        if (path.matches(".*\\.(png|jpg|jpeg|gif|webp|svg|avif|bmp|ico)$")) return "image";
        if (path.matches(".*\\.(woff|woff2|ttf|otf|eot)$")) return "font";
        if (path.matches(".*\\.(mp4|webm|m3u8|mp3|ogg|wav|m4a)$")) return "media";
        return "other";
    }

    private static long countLines(String value) {
        long count = 0;
        for (int i = 0; i < value.length(); i++) if (value.charAt(i) == '\n') count++;
        return count;
    }

    private static String sha256(String value) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256")
                .digest(value.getBytes(StandardCharsets.UTF_8));
        StringBuilder out = new StringBuilder(digest.length * 2);
        for (byte item : digest) out.append(String.format(java.util.Locale.ROOT, "%02x", item & 0xff));
        return out.toString();
    }

    private static void pruneOldCaches(File directory, String keepName) {
        File[] stale = directory.listFiles((dir, name) ->
                (name.startsWith("ytcar-brave-v1-") || name.startsWith("ytcar-brave-v2-")) && !name.equals(keepName));
        if (stale != null) for (File file : stale) {
            try { file.delete(); } catch (Throwable ignored) {}
        }
    }

    private static String read(Context context, String name) throws Exception {
        try (InputStream input = context.getAssets().open(name);
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[32768];
            int read;
            while ((read = input.read(buffer)) != -1) output.write(buffer, 0, read);
            return output.toString(StandardCharsets.UTF_8.name());
        }
    }

    private static WebResourceResponse empty() {
        return new WebResourceResponse("text/plain", "UTF-8",
                new ByteArrayInputStream(new byte[0]));
    }

    private static WebResourceResponse redirect(String url) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Location", url);
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("text/plain", "UTF-8", 307,
                "Temporary Redirect", headers, new ByteArrayInputStream(new byte[0]));
    }

    private static WebResourceResponse data(String url) {
        if (url == null || !url.startsWith("data:")) return null;
        int comma = url.indexOf(',');
        if (comma < 0) return null;
        try {
            String[] metadata = url.substring(5, comma).split(";");
            String mime = metadata.length > 0 && metadata[0].contains("/")
                    ? metadata[0] : "text/plain";
            String charset = "UTF-8";
            boolean base64 = false;
            for (String part : metadata) {
                if (part.regionMatches(true, 0, "charset=", 0, 8)) charset = part.substring(8);
                if ("base64".equalsIgnoreCase(part)) base64 = true;
            }
            byte[] bytes = base64
                    ? Base64.decode(url.substring(comma + 1), Base64.DEFAULT)
                    : Uri.decode(url.substring(comma + 1)).getBytes(Charset.forName(charset));
            return new WebResourceResponse(mime, charset, new ByteArrayInputStream(bytes));
        } catch (Throwable error) {
            Log.w(TAG, "Bad data redirect", error);
            return null;
        }
    }
}
