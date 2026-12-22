package com.ltdat.ytcar.adblock

import android.content.Context
import android.net.Uri
import android.util.Base64
import android.util.Log
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import org.json.JSONObject
import org.mlm.adblock.AdblockEngine
import org.mlm.adblock.RequestTypeMapper
import java.io.ByteArrayInputStream
import java.io.File
import java.net.URLDecoder
import java.nio.charset.Charset
import java.security.MessageDigest

/**
 * Static bridge called from the decompiled YouTubeCar WebViewClient.
 *
 * The Rust engine is initialized once per app process. Request interception fails open
 * if the filter assets or native library cannot be loaded, so a blocker fault does not
 * break video playback or ordinary navigation.
 */
object BraveAdblockBridge {
    private const val TAG = "YTCarBraveAdblock"
    private const val FILTER_ASSET = "adblock/filter-list.txt"
    private const val RESOURCES_ASSET = "adblock/resources.json"
    private const val HASH_ASSET = "adblock/filter-list.sha256"
    private val lock = Any()

    @Volatile
    private var engine: AdblockEngine? = null

    @Volatile
    private var initializationAttempted = false

    /**
     * Called at the start of WebViewClient.shouldInterceptRequest().
     * Returns null when the request is allowed or the engine is unavailable.
     */
    @JvmStatic
    fun intercept(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val uri = request.url ?: return null
        val url = uri.toString()
        if (!url.startsWith("http://", ignoreCase = true) &&
            !url.startsWith("https://", ignoreCase = true)
        ) return null

        val blocker = getEngine(view.context.applicationContext) ?: return null
        val sourceUrl = view.url
            ?.takeIf { it.startsWith("http://", true) || it.startsWith("https://", true) }
            ?: url
        val accept = request.requestHeaders.entries
            .firstOrNull { it.key.equals("accept", ignoreCase = true) }
            ?.value

        val requestType = if (request.isForMainFrame) {
            "document"
        } else {
            RequestTypeMapper.from(uri, accept)
        }

        val decision = try {
            blocker.checkNetworkRequest(url, sourceUrl, requestType)
        } catch (error: Throwable) {
            Log.w(TAG, "Request check failed open: $url", error)
            return null
        }

        decision.rewrittenUrl
            ?.takeIf { it.isNotBlank() && it != url }
            ?.let { return redirectResponse(it) }

        decision.redirect
            ?.takeIf { it.isNotBlank() }
            ?.let { replacement ->
                dataUrlResponse(replacement)?.let { return it }
                if (replacement.startsWith("http://", true) ||
                    replacement.startsWith("https://", true)
                ) return redirectResponse(replacement)
            }

        if (decision.matched) return emptyResponse()
        return null
    }

    /**
     * Inject Brave cosmetic CSS and supported scriptlets after a page has loaded.
     * Network filtering remains active independently of this cosmetic pass.
     */
    @JvmStatic
    fun injectCosmetics(view: WebView, pageUrl: String) {
        if (!pageUrl.startsWith("http://", true) &&
            !pageUrl.startsWith("https://", true)
        ) return

        val blocker = engine ?: return
        val cosmetics = try {
            blocker.cosmeticResources(pageUrl)
        } catch (error: Throwable) {
            Log.w(TAG, "Cosmetic lookup failed", error)
            null
        } ?: return

        val css = cosmetics.css()
        val scriptlets = cosmetics.js
        if (css.isBlank() && scriptlets.isBlank()) return

        val cssLiteral = JSONObject.quote(css)
        val code = buildString {
            append("(function(){try{")
            if (css.isNotBlank()) {
                append("var id='ytcar-brave-adblock-style';")
                append("var s=document.getElementById(id);")
                append("if(!s){s=document.createElement('style');s.id=id;")
                append("(document.head||document.documentElement).appendChild(s);}")
                append("s.textContent=")
                append(cssLiteral)
                append(";")
            }
            if (scriptlets.isNotBlank()) {
                append("\n")
                append(scriptlets)
                append("\n")
            }
            append("}catch(e){}})();")
        }

        try {
            view.evaluateJavascript(code, null)
        } catch (error: Throwable) {
            Log.w(TAG, "Cosmetic injection failed", error)
        }
    }

    private fun getEngine(context: Context): AdblockEngine? {
        engine?.let { return it }
        if (initializationAttempted) return null

        synchronized(lock) {
            engine?.let { return it }
            if (initializationAttempted) return null
            initializationAttempted = true

            var candidate: AdblockEngine? = null
            try {
                candidate = AdblockEngine.create()

                val filterHash = context.assets.open(HASH_ASSET)
                    .bufferedReader(Charsets.UTF_8).use { it.readText().trim() }
                    .filter { it.isLetterOrDigit() }
                    .take(20)
                    .ifBlank { "uncached" }
                val cacheFile = File(context.cacheDir, "ytcar-brave-adblock-$filterHash.bin")

                val loadedFromCache = cacheFile.isFile && candidate.deserializeFrom(cacheFile)
                if (!loadedFromCache) {
                    val rules = context.assets.open(FILTER_ASSET)
                        .bufferedReader(Charsets.UTF_8).use { it.readText() }
                    check(rules.isNotBlank()) { "Bundled Brave filter list is empty" }
                    check(candidate.loadFilterList(rules)) { "Brave filter list could not be loaded" }
                }

                val resources = context.assets.open(RESOURCES_ASSET)
                    .bufferedReader(Charsets.UTF_8).use { it.readText() }
                check(candidate.loadResources(resources)) { "Brave resources could not be loaded" }

                if (!loadedFromCache) {
                    try {
                        candidate.serializeTo(cacheFile)
                    } catch (_: Throwable) {
                        // Serialization is only a startup optimization; filtering still works.
                    }
                }

                engine = candidate
                Log.i(TAG, "Brave adblock-rust initialized; cache=$loadedFromCache")
                return candidate
            } catch (error: Throwable) {
                try { candidate?.close() } catch (_: Throwable) {}
                Log.e(TAG, "Brave adblock initialization failed; allowing requests", error)
                return null
            }
        }
    }

    private fun emptyResponse() = WebResourceResponse(
        "text/plain",
        "UTF-8",
        ByteArrayInputStream(ByteArray(0))
    )

    private fun redirectResponse(url: String) = WebResourceResponse(
        "text/plain",
        "UTF-8",
        307,
        "Temporary Redirect",
        mapOf("Location" to url, "Cache-Control" to "no-store"),
        ByteArrayInputStream(ByteArray(0))
    )

    private fun dataUrlResponse(dataUrl: String): WebResourceResponse? {
        if (!dataUrl.startsWith("data:", ignoreCase = true)) return null
        val comma = dataUrl.indexOf(',')
        if (comma < 0) return null

        return try {
            val metadata = dataUrl.substring(5, comma)
            val payload = dataUrl.substring(comma + 1)
            val tokens = metadata.split(';')
            val mimeType = tokens.firstOrNull()?.takeIf { it.contains('/') } ?: "text/plain"
            val charsetName = tokens.firstOrNull { it.startsWith("charset=", true) }
                ?.substringAfter('=')
                ?: "UTF-8"
            val bytes = if (tokens.any { it.equals("base64", true) }) {
                Base64.decode(payload, Base64.DEFAULT)
            } else {
                Uri.decode(payload).toByteArray(Charset.forName(charsetName))
            }
            WebResourceResponse(
                mimeType,
                charsetName,
                ByteArrayInputStream(bytes)
            )
        } catch (error: Throwable) {
            Log.w(TAG, "Invalid Brave redirect resource", error)
            null
        }
    }
}
