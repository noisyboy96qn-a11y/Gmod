package com.ltdat.ytcar.adblock;

import android.content.Context;
import android.net.Uri;
import android.util.Base64;
import android.util.Log;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;

import org.json.JSONObject;
import org.mlm.adblock.AdblockEngine;
import org.mlm.adblock.BlockDecision;
import org.mlm.adblock.CosmeticResources;
import org.mlm.adblock.RequestTypeMapper;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

/**
 * Java bridge used by the decompiled YouTubeCar WebViewClient.
 *
 * The upstream wrapper is Kotlin 2.4 bytecode. Keeping this bridge in Java avoids
 * a Kotlin compiler metadata mismatch in the isolated Android payload build.
 * All filter failures fail open so a blocker initialization problem does not
 * take down YouTube playback or page navigation.
 */
public final class BraveAdblockBridge {
    private static final String TAG = "YTCarBraveAdblock";
    private static final String FILTER_ASSET = "adblock/filter-list.txt";
    private static final String RESOURCES_ASSET = "adblock/resources.json";
    private static final String HASH_ASSET = "adblock/filter-list.sha256";
    private static final Object LOCK = new Object();

    private static volatile AdblockEngine engine;
    private static volatile boolean initializationAttempted;

    private BraveAdblockBridge() {}

    /**
     * Called from WebViewClient.shouldInterceptRequest().
     * Returns null to let WebView continue with an unmodified request.
     */
    public static WebResourceResponse intercept(WebView view, WebResourceRequest request) {
        if (view == null || request == null || request.getUrl() == null) return null;

        Uri uri = request.getUrl();
        String url = uri.toString();
        if (!(url.startsWith("http://") || url.startsWith("https://"))) return null;

        AdblockEngine blocker = getEngine(view.getContext().getApplicationContext());
        if (blocker == null) return null;

        String sourceUrl = view.getUrl();
        if (sourceUrl == null ||
                !(sourceUrl.startsWith("http://") || sourceUrl.startsWith("https://"))) {
            sourceUrl = url;
        }

        String accept = null;
        try {
            for (Map.Entry<String, String> header : request.getRequestHeaders().entrySet()) {
                if ("accept".equalsIgnoreCase(header.getKey())) {
                    accept = header.getValue();
                    break;
                }
            }
        } catch (Throwable error) {
            Log.w(TAG, "Unable to read request headers; using URL type detection", error);
        }

        String requestType = request.isForMainFrame()
                ? "document"
                : RequestTypeMapper.INSTANCE.from(uri, accept);

        final BlockDecision decision;
        try {
            decision = blocker.checkNetworkRequest(url, sourceUrl, requestType);
        } catch (Throwable error) {
            Log.w(TAG, "Request check failed open: " + url, error);
            return null;
        }

        String rewritten = decision.getRewrittenUrl();
        if (rewritten != null && !rewritten.isEmpty() && !rewritten.equals(url)) {
            return redirectResponse(rewritten);
        }

        String redirect = decision.getRedirect();
        if (redirect != null && !redirect.isEmpty()) {
            WebResourceResponse data = dataUrlResponse(redirect);
            if (data != null) return data;
            if (redirect.startsWith("http://") || redirect.startsWith("https://")) {
                return redirectResponse(redirect);
            }
        }

        return decision.getMatched() ? emptyResponse() : null;
    }

    /**
     * Applies Brave cosmetic CSS and supported scriptlets after navigation.
     * Network filtering is independent and remains active if cosmetics fail.
     */
    public static void injectCosmetics(WebView view, String pageUrl) {
        if (view == null || pageUrl == null ||
                !(pageUrl.startsWith("http://") || pageUrl.startsWith("https://"))) return;

        AdblockEngine blocker = engine;
        if (blocker == null) return;

        try {
            CosmeticResources cosmetics = blocker.cosmeticResources(pageUrl);
            if (cosmetics == null) return;

            String css = cosmetics.css();
            String scriptlets = cosmetics.getJs();
            if ((css == null || css.isEmpty()) &&
                    (scriptlets == null || scriptlets.isEmpty())) return;

            StringBuilder code = new StringBuilder("(function(){try{");
            if (css != null && !css.isEmpty()) {
                code.append("var id='ytcar-brave-adblock-style';")
                    .append("var s=document.getElementById(id);")
                    .append("if(!s){s=document.createElement('style');s.id=id;")
                    .append("(document.head||document.documentElement).appendChild(s);}")
                    .append("s.textContent=")
                    .append(JSONObject.quote(css))
                    .append(";");
            }
            if (scriptlets != null && !scriptlets.isEmpty()) {
                code.append("\n").append(scriptlets).append("\n");
            }
            code.append("}catch(e){}})();");
            view.evaluateJavascript(code.toString(), null);
        } catch (Throwable error) {
            Log.w(TAG, "Cosmetic injection failed open", error);
        }
    }

    private static AdblockEngine getEngine(Context context) {
        AdblockEngine current = engine;
        if (current != null) return current;
        if (initializationAttempted) return null;

        synchronized (LOCK) {
            if (engine != null) return engine;
            if (initializationAttempted) return null;
            initializationAttempted = true;

            AdblockEngine candidate = null;
            try {
                candidate = AdblockEngine.Companion.create();

                String filterHash = readAsset(context, HASH_ASSET).replaceAll("[^A-Za-z0-9]", "");
                if (filterHash.length() > 20) filterHash = filterHash.substring(0, 20);
                if (filterHash.isEmpty()) filterHash = "uncached";
                File cacheFile = new File(context.getCacheDir(),
                        "ytcar-brave-adblock-" + filterHash + ".bin");

                boolean loadedFromCache = cacheFile.isFile() && candidate.deserializeFrom(cacheFile);
                if (!loadedFromCache) {
                    String rules = readAsset(context, FILTER_ASSET);
                    if (rules.trim().isEmpty()) throw new IllegalStateException("Bundled filter list is empty");
                    if (!candidate.loadFilterList(rules)) {
                        throw new IllegalStateException("Brave filter list could not be loaded");
                    }
                }

                String resources = readAsset(context, RESOURCES_ASSET);
                if (!candidate.loadResources(resources)) {
                    throw new IllegalStateException("Brave resources could not be loaded");
                }

                if (!loadedFromCache) {
                    try {
                        candidate.serializeTo(cacheFile);
                    } catch (Throwable ignored) {
                        // Cache is optional; live filtering remains enabled.
                    }
                }

                engine = candidate;
                Log.i(TAG, "Brave adblock-rust initialized; cache=" + loadedFromCache);
                return candidate;
            } catch (Throwable error) {
                if (candidate != null) {
                    try { candidate.close(); } catch (Throwable ignored) {}
                }
                Log.e(TAG, "Brave adblock initialization failed; allowing requests", error);
                return null;
            }
        }
    }

    private static String readAsset(Context context, String name) throws Exception {
        try (java.io.InputStream input = context.getAssets().open(name);
             java.io.ByteArrayOutputStream output = new java.io.ByteArrayOutputStream()) {
            byte[] buffer = new byte[16 * 1024];
            int count;
            while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
            return output.toString(StandardCharsets.UTF_8.name());
        }
    }

    private static WebResourceResponse emptyResponse() {
        return new WebResourceResponse("text/plain", "UTF-8",
                new ByteArrayInputStream(new byte[0]));
    }

    private static WebResourceResponse redirectResponse(String url) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Location", url);
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("text/plain", "UTF-8", 307,
                "Temporary Redirect", headers, new ByteArrayInputStream(new byte[0]));
    }

    private static WebResourceResponse dataUrlResponse(String dataUrl) {
        if (dataUrl == null || !dataUrl.startsWith("data:")) return null;
        int comma = dataUrl.indexOf(',');
        if (comma < 0) return null;

        try {
            String metadata = dataUrl.substring(5, comma);
            String payload = dataUrl.substring(comma + 1);
            String[] tokens = metadata.split(";");
            String mime = tokens.length > 0 && tokens[0].contains("/")
                    ? tokens[0] : "text/plain";
            String charsetName = "UTF-8";
            boolean base64 = false;
            for (String token : tokens) {
                if (token.regionMatches(true, 0, "charset=", 0, 8)) {
                    charsetName = token.substring(8);
                }
                if ("base64".equalsIgnoreCase(token)) base64 = true;
            }
            byte[] bytes;
            if (base64) {
                bytes = Base64.decode(payload, Base64.DEFAULT);
            } else {
                String decoded = Uri.decode(payload);
                Charset charset = Charset.forName(charsetName);
                bytes = decoded.getBytes(charset);
            }
            return new WebResourceResponse(mime, charsetName,
                    new ByteArrayInputStream(bytes));
        } catch (Throwable error) {
            Log.w(TAG, "Invalid Brave redirect resource", error);
            return null;
        }
    }
}
