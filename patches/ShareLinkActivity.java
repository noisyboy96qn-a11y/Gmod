package com.google.android.maps;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.widget.Toast;

import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Receives a Google Maps location shared as text, resolves maps.app.goo.gl
 * redirects off the main thread, then hands the final URL to MapsActivity.
 */
public final class ShareLinkActivity extends Activity {
    private static final String MAPS_ACTIVITY =
            "com.google.android.maps.MapsActivity";
    private static final Pattern URL_PATTERN =
            Pattern.compile("https?://[^\\s<>\"']+", Pattern.CASE_INSENSITIVE);
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        processShare(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        processShare(intent);
    }

    private void processShare(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) {
            finish();
            return;
        }

        CharSequence shared = null;
        try {
            shared = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        } catch (RuntimeException ignored) {
            // Some share targets provide an unexpected EXTRA_TEXT type.
        }

        if (TextUtils.isEmpty(shared)) {
            try {
                ClipData clip = intent.getClipData();
                if (clip != null && clip.getItemCount() > 0) {
                    shared = clip.getItemAt(0).coerceToText(this);
                }
            } catch (RuntimeException ignored) {
                // Continue to other supported share payloads.
            }
        }

        if (TextUtils.isEmpty(shared)) {
            try {
                shared = intent.getCharSequenceExtra(Intent.EXTRA_HTML_TEXT);
            } catch (RuntimeException ignored) {
                // Ignore malformed optional HTML share text.
            }
        }

        final String mapUrl = extractMapUrl(shared == null ? "" : shared.toString());
        if (TextUtils.isEmpty(mapUrl)) {
            Toast.makeText(this, "Không tìm thấy liên kết Google Maps trong nội dung chia sẻ.",
                    Toast.LENGTH_LONG).show();
            finish();
            return;
        }

        // Resolve short links off the UI thread. If resolution fails, pass the
        // original URL to MapsActivity as a fallback.
        new Thread(() -> {
            String resolved = resolveShortLink(mapUrl);
            final String target = TextUtils.isEmpty(resolved) ? mapUrl : resolved;
            mainHandler.post(() -> openInMaps(target));
        }, "maps-share-link-resolver").start();
    }

    private String extractMapUrl(String text) {
        Matcher matcher = URL_PATTERN.matcher(text);
        while (matcher.find()) {
            String candidate = trimTrailingPunctuation(matcher.group());
            if (isGoogleMapsUrl(candidate)) {
                return candidate;
            }
        }
        return null;
    }

    private String trimTrailingPunctuation(String value) {
        String result = value;
        while (!result.isEmpty()) {
            char last = result.charAt(result.length() - 1);
            if (last == '.' || last == ',' || last == ';' || last == ')' ||
                    last == ']' || last == '}' || last == '!' || last == '?') {
                result = result.substring(0, result.length() - 1);
            } else {
                break;
            }
        }
        return result;
    }

    private boolean isGoogleMapsUrl(String value) {
        try {
            Uri uri = Uri.parse(value);
            String host = uri.getHost();
            String path = uri.getPath();
            if (host == null) {
                return false;
            }
            host = host.toLowerCase(Locale.ROOT);
            path = path == null ? "" : path.toLowerCase(Locale.ROOT);

            if ("maps.app.goo.gl".equals(host) || "maps.google.com".equals(host)) {
                return true;
            }
            if ("goo.gl".equals(host)) {
                return path.startsWith("/maps");
            }
            if (host.startsWith("maps.google.")) {
                return true;
            }
            if ("google.com".equals(host) || "www.google.com".equals(host)) {
                return path.startsWith("/maps");
            }
            return host.startsWith("www.google.") && path.startsWith("/maps");
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    private String resolveShortLink(String value) {
        if (!(value.contains("maps.app.goo.gl") || value.contains("goo.gl/maps"))) {
            return value;
        }

        HttpURLConnection connection = null;
        try {
            URL url = new URL(value);
            connection = (HttpURLConnection) url.openConnection();
            connection.setInstanceFollowRedirects(true);
            connection.setConnectTimeout(12000);
            connection.setReadTimeout(12000);
            connection.setRequestMethod("GET");
            connection.setRequestProperty("User-Agent",
                    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36");
            connection.setRequestProperty("Accept", "text/html,*/*");
            connection.setRequestProperty("Range", "bytes=0-0");

            connection.getResponseCode();
            String finalUrl = connection.getURL().toString();
            if (isGoogleMapsUrl(finalUrl)) {
                return finalUrl;
            }
        } catch (Exception ignored) {
            // Fall back to the original shared URL.
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
        return null;
    }

    private void openInMaps(String url) {
        try {
            Intent mapIntent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            mapIntent.setClassName(this, MAPS_ACTIVITY);
            mapIntent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP |
                    Intent.FLAG_ACTIVITY_SINGLE_TOP);
            startActivity(mapIntent);
        } catch (Exception error) {
            Toast.makeText(this, "Không thể mở địa điểm trong Google Maps Clone.",
                    Toast.LENGTH_LONG).show();
        } finally {
            finish();
        }
    }
}
