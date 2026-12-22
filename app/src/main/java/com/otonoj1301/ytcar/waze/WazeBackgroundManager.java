package com.otonoj1301.ytcar.waze;

import android.app.PendingIntent;
import android.content.Context;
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
 * Always-on Waze Mod background session. There are intentionally no user controls.
 * Attached to YouTubeCar's existing
 * Data API Binder so alert data and background startup use the same connection.
 */
public final class WazeBackgroundManager {
    private static final String TAG = "YTCar-WazeBackground";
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
        thread = new HandlerThread("YTCar-WazeBackground");
        thread.start();
        worker = new Handler(thread.getLooper());
    }

    /** Called by WazeModClient after its normal alert listener has been registered. */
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

    /** The Waze Mod owns its background service after startup; unbinding must not stop it. */
    public static synchronized void onApiDisconnected() {
        if (active == null) return;
        WazeBackgroundManager old = active;
        active = null;
        old.worker.post(new Runnable() {
            @Override public void run() {
                old.closed = true;
                old.binder = null;
                old.worker.removeCallbacks(old.heartbeat);
                old.thread.quitSafely();
            }
        });
    }

    private static boolean isSupportedHost(String host) {
        if (host == null) return false;
        for (String supported : SUPPORTED_HOSTS) {
            if (supported.equals(host)) return true;
        }
        return false;
    }

    private void syncBackgroundSession() {
        worker.removeCallbacks(heartbeat);
        IBinder current = binder;
        if (closed || current == null || !isSupportedHost(host) || startupUnsupported) return;

        // Always start in background; there is no user-facing start/mute setting.
        try {
            Bundle response = transactBackgroundSession(false, true);
            if (response == null) {
                startupUnsupported = true;
                Log.w(TAG, "Waze Mod did not return the background-session protocol response");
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
                Log.e(TAG, "Waze Mod still requires background-session permission. Reconnect Waze Mod source to grant it.");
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
            Log.e(TAG, "Waze Mod denied the background-session transaction; verify its background permission", error);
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
}
