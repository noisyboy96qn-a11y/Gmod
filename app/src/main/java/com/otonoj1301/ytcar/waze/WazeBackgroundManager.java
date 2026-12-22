package com.otonoj1301.ytcar.waze;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Parcel;
import android.os.RemoteException;
import android.os.SystemClock;
import android.util.Log;

/**
 * Background-session controller attached to YouTubeCar's existing Waze Mod
 * Data API Binder. It deliberately does not create a second service binding.
 */
public final class WazeBackgroundManager implements SharedPreferences.OnSharedPreferenceChangeListener {
    private static final String TAG = "YTCar-WazeBackground";
    private static final String PREFS = "waze_overlay";
    private static final String KEY_AUTO_START = "phone_auto_start_waze";
    private static final String KEY_MUTE = "phone_mute_background_waze";
    private static final String EXTRA_BACKGROUND_SESSION = "com.wazemod.api.extra.BACKGROUND_SESSION";
    private static final String ACTION_REQUEST_ACCESS = "com.wazemod.api.action.REQUEST_ACCESS";
    private static final String DESCRIPTOR = "com.wazemod.api.IWazeModData";
    private static final int TRANSACTION_SYNC_BACKGROUND_SESSION = 6;
    private static final int PROTOCOL_VERSION = 2;
    private static final long HEARTBEAT_MS = 10000L;
    private static final long START_POLL_MS = 2000L;
    private static final long START_TIMEOUT_MS = 30000L;

    private static final String[] SUPPORTED_HOSTS = {
            "com.waze", "com.chisadin.wazemod", "com.chisadin.linhtinh"
    };
    private static PendingIntent lastStart;
    private static WazeBackgroundManager active;

    private final Context app;
    private final SharedPreferences preferences;
    private final HandlerThread thread;
    private final Handler worker;
    private final Runnable heartbeat = new Runnable() {
        @Override public void run() { syncBackgroundSession(); }
    };

    private IBinder binder;
    private String host;
    private boolean sentStartRequest;
    private boolean startupUnsupported;
    private boolean closed;
    private int failures;
    private long startedAt = -1L;
    private long nextAttemptAt;

    private WazeBackgroundManager(Context context) {
        app = context.getApplicationContext();
        preferences = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        thread = new HandlerThread("YTCar-WazeBackground");
        thread.start();
        worker = new Handler(thread.getLooper());
        preferences.registerOnSharedPreferenceChangeListener(this);
    }

    /** Called by the existing WazeModClient after it has registered its listener. */
    public static synchronized void onApiConnected(Context context, String host, IBinder binder) {
        if (!isSupportedHost(host) || binder == null) {
            onApiDisconnected();
            return;
        }
        if (active == null || active.closed) active = new WazeBackgroundManager(context);
        final WazeBackgroundManager manager = active;
        manager.worker.post(new Runnable() {
            @Override public void run() {
                manager.binder = binder;
                manager.host = host;
                manager.closed = false;
                manager.startupUnsupported = false;
                manager.syncBackgroundSession();
            }
        });
    }

    /** Called when YouTubeCar releases or loses its existing Waze Mod Data API binding. */
    public static synchronized void onApiDisconnected() {
        if (active == null) return;
        WazeBackgroundManager old = active;
        active = null;
        old.worker.post(new Runnable() {
            @Override public void run() {
                old.closed = true;
                old.binder = null;
                old.worker.removeCallbacks(old.heartbeat);
                old.preferences.unregisterOnSharedPreferenceChangeListener(old);
                old.thread.quitSafely();
            }
        });
    }

    public static void requestBackgroundAccess(Context context) {
        String host = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getString("host_package", null);
        if (!isSupportedHost(host)) {
            throw new IllegalStateException("Chưa chọn nguồn Waze Mod có hỗ trợ Data API.");
        }
        Intent request = new Intent(ACTION_REQUEST_ACCESS)
                .setPackage(host)
                .putExtra(EXTRA_BACKGROUND_SESSION, true);
        try {
            context.startActivity(request);
        } catch (RuntimeException error) {
            throw new IllegalStateException("Không mở được yêu cầu cấp quyền chạy nền của Waze Mod.", error);
        }
    }

    private static boolean isSupportedHost(String host) {
        if (host == null) return false;
        for (String supported : SUPPORTED_HOSTS) {
            if (supported.equals(host)) return true;
        }
        return false;
    }

    @Override public void onSharedPreferenceChanged(SharedPreferences prefs, String key) {
        if (!KEY_AUTO_START.equals(key) && !KEY_MUTE.equals(key) && !"host_package".equals(key)) return;
        worker.post(new Runnable() {
            @Override public void run() {
                if (closed) return;
                if ("host_package".equals(key)) {
                    if (!host.equals(preferences.getString("host_package", null))) {
                        stopOwnedSession();
                        binder = null;
                        return;
                    }
                }
                syncBackgroundSession();
            }
        });
    }

    private boolean autoStartEnabled() {
        // Match the Google Maps clone's default: automatic background startup is enabled.
        return preferences.getBoolean(KEY_AUTO_START, true);
    }

    private boolean muteEnabled() {
        return preferences.getBoolean(KEY_MUTE, false);
    }

    private void syncBackgroundSession() {
        worker.removeCallbacks(heartbeat);
        IBinder current = binder;
        if (closed || current == null || !isSupportedHost(host) || startupUnsupported) return;

        if (!autoStartEnabled()) {
            stopOwnedSession();
            return;
        }

        try {
            Bundle response = transactBackgroundSession(muteEnabled(), true);
            if (response == null) {
                startupUnsupported = true;
                Log.w(TAG, "Background-session transaction is not supported by this Waze Mod build");
                return;
            }
            response.setClassLoader(PendingIntent.class.getClassLoader());
            if (response.getInt("version", 0) != PROTOCOL_VERSION) {
                startupUnsupported = true;
                Log.w(TAG, "Waze Mod background-session protocol version is incompatible");
                return;
            }

            String state = response.getString("state", "unsupported");
            Log.i(TAG, "Waze background session state: " + state);

            if ("consent_required".equals(state)) {
                sentStartRequest = false;
                return;
            }
            if ("running".equals(state)) {
                sentStartRequest = true;
                failures = 0;
                nextAttemptAt = 0L;
                startedAt = -1L;
                worker.postDelayed(heartbeat, HEARTBEAT_MS);
                return;
            }
            if ("starting".equals(state)) {
                sentStartRequest = true;
                if (startedAt >= 0L &&
                        SystemClock.elapsedRealtime() - startedAt >= START_TIMEOUT_MS) {
                    Log.w(TAG, "Waze background startup timed out");
                }
                worker.postDelayed(heartbeat, HEARTBEAT_MS);
                return;
            }
            if ("stopped".equals(state) || "error".equals(state) || "start_blocked".equals(state)) {
                long now = SystemClock.elapsedRealtime();
                if (now >= nextAttemptAt && response.containsKey("start")) {
                    response.setClassLoader(PendingIntent.class.getClassLoader());
                    PendingIntent start = response.getParcelable("start");
                    if (isTrustedStartIntent(start)) {
                        recordAttempt(now);
                        try {
                            sendStartOnce(start);
                            sentStartRequest = true;
                            worker.postDelayed(heartbeat, START_POLL_MS);
                            return;
                        } catch (PendingIntent.CanceledException | RuntimeException error) {
                            Log.w(TAG, "Waze Mod rejected its background-start PendingIntent", error);
                        }
                    } else {
                        Log.w(TAG, "Rejected background-start PendingIntent from an unexpected package or UID");
                    }
                }
            }
            worker.postDelayed(heartbeat, HEARTBEAT_MS);
        } catch (SecurityException error) {
            Log.w(TAG, "Waze Mod denied the background-session transaction", error);
        } catch (RuntimeException error) {
            Log.w(TAG, "Could not sync Waze background session", error);
            worker.postDelayed(heartbeat, HEARTBEAT_MS);
        }
    }

    private Bundle transactBackgroundSession(boolean mute, boolean start) {
        IBinder current = binder;
        if (current == null) return null;
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        try {
            data.writeInterfaceToken(DESCRIPTOR);
            data.writeInt(PROTOCOL_VERSION);
            data.writeInt(mute ? 1 : 0);
            data.writeInt(start ? 1 : 0);
            if (!current.transact(TRANSACTION_SYNC_BACKGROUND_SESSION, data, reply, 0)) return null;
            reply.readException();
            if (reply.readInt() == 0) return null;
            Bundle result = reply.readBundle(PendingIntent.class.getClassLoader());
            if (result != null) result.setClassLoader(PendingIntent.class.getClassLoader());
            return result;
        } catch (RemoteException error) {
            Log.w(TAG, "Waze Mod background-session Binder call failed", error);
            return null;
        } finally {
            data.recycle();
            reply.recycle();
        }
    }

    private boolean isTrustedStartIntent(PendingIntent pendingIntent) {
        if (pendingIntent == null || host == null || !host.equals(pendingIntent.getCreatorPackage())) {
            return false;
        }
        try {
            int expectedUid = app.getPackageManager().getApplicationInfo(host, 0).uid;
            if (pendingIntent.getCreatorUid() != expectedUid) return false;
            return Build.VERSION.SDK_INT < 31 || pendingIntent.isForegroundService();
        } catch (PackageManager.NameNotFoundException | RuntimeException error) {
            return false;
        }
    }

    private static synchronized void sendStartOnce(PendingIntent pendingIntent)
            throws PendingIntent.CanceledException {
        if (pendingIntent.equals(lastStart)) return;
        pendingIntent.send();
        lastStart = pendingIntent;
    }

    private void recordAttempt(long now) {
        startedAt = now;
        long backoff = Math.min(60000L, 3000L << Math.min(failures, 4));
        failures++;
        nextAttemptAt = now + backoff;
    }

    private void stopOwnedSession() {
        worker.removeCallbacks(heartbeat);
        if (sentStartRequest && binder != null) {
            try {
                transactBackgroundSession(false, false);
            } catch (RuntimeException error) {
                Log.w(TAG, "Could not stop the Waze session started by YouTubeCar", error);
            }
        }
        sentStartRequest = false;
        failures = 0;
        nextAttemptAt = 0L;
        startedAt = -1L;
    }
}
