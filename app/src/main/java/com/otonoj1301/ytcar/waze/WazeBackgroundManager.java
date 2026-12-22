package com.otonoj1301.ytcar.waze;

import android.app.PendingIntent;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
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

import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/**
 * Owns only the optional background Waze session. The existing WazeModClient
 * remains responsible for reading alert data and rendering the overlay.
 */
final class WazeBackgroundManager implements ServiceConnection,
        SharedPreferences.OnSharedPreferenceChangeListener {
    static final String PREFS = "waze_overlay";
    static final String KEY_AUTO_START = "background_auto_start";
    static final String KEY_MUTE = "background_mute";
    private static final String KEY_HOST = "host_package";
    private static final String ACTION_BIND = "com.wazemod.api.action.BIND";
    private static final String ACTION_REQUEST_ACCESS = "com.wazemod.api.action.REQUEST_ACCESS";
    private static final String EXTRA_BACKGROUND_SESSION = "com.wazemod.api.extra.BACKGROUND_SESSION";
    private static final String DESCRIPTOR = "com.wazemod.api.IWazeModData";
    private static final String TAG = "YTCar-WazeBackground";
    private static final int TRANSACTION_SYNC_BACKGROUND_SESSION = 6;
    private static final int SESSION_PROTOCOL_VERSION = 2;
    private static final long HEARTBEAT_MS = 10000L;
    private static final long START_POLL_MS = 2000L;
    private static final long START_TIMEOUT_MS = 30000L;
    private static final Set<String> WAZE_PACKAGES = new HashSet<>(Arrays.asList(
            "com.waze", "com.chisadin.wazemod", "com.chisadin.linhtinh"));
    private static PendingIntent lastStart;

    private final Context app;
    private final SharedPreferences preferences;
    private final HandlerThread thread;
    private final Handler worker;
    private final Runnable heartbeat = new Runnable() {
        @Override public void run() { syncBackgroundSession(); }
    };

    private boolean closed;
    private boolean bound;
    private boolean sentStartRequest;
    private boolean startupUnsupported;
    private boolean apiReady;
    private String host;
    private IBinder rawBinder;
    private int failures;
    private long startedAt = -1L;
    private long nextAttemptAt;

    WazeBackgroundManager(Context context) {
        app = context.getApplicationContext();
        preferences = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        thread = new HandlerThread("YTCar-WazeBackground");
        thread.start();
        worker = new Handler(thread.getLooper());
        preferences.registerOnSharedPreferenceChangeListener(this);
    }

    void start() {
        refresh();
    }

    void refresh() {
        worker.post(new Runnable() {
            @Override public void run() {
                if (closed || !isAutoStartEnabled()) return;
                if (bound && rawBinder != null) syncBackgroundSession();
                else bindSelectedHost();
            }
        });
    }

    void close() {
        preferences.unregisterOnSharedPreferenceChangeListener(this);
        worker.post(new Runnable() {
            @Override public void run() {
                closed = true;
                // Do not send transaction 6(false,false) here. The Waze Mod
                // ends only its own session when this binder client unbinds.
                unbindOnly();
                worker.removeCallbacks(heartbeat);
                thread.quitSafely();
            }
        });
    }

    @Override public void onSharedPreferenceChanged(SharedPreferences prefs, String key) {
        if (KEY_AUTO_START.equals(key) || KEY_MUTE.equals(key) || KEY_HOST.equals(key)) {
            worker.post(new Runnable() {
                @Override public void run() {
                    if (closed) return;
                    if (KEY_HOST.equals(key)) {
                        if (sentStartRequest && apiReady) {
                            try { transactBackgroundSession(false, false); }
                            catch (RuntimeException ignored) { }
                        }
                        unbindOnly();
                        if (isAutoStartEnabled()) bindSelectedHost();
                    } else if (!isAutoStartEnabled()) {
                        stopOwnedSession();
                    } else {
                        if (!bound) bindSelectedHost();
                        else syncBackgroundSession();
                    }
                }
            });
        }
    }

    private boolean isAutoStartEnabled() {
        return preferences.getBoolean(KEY_AUTO_START, false);
    }

    private boolean isMuteEnabled() {
        return preferences.getBoolean(KEY_MUTE, false);
    }

    private void bindSelectedHost() {
        if (closed || bound || !isAutoStartEnabled()) return;
        String selected = resolveHost(app);
        if (selected == null || !WAZE_PACKAGES.contains(selected)) {
            Log.i(TAG, "No supported Waze Mod Data API host selected");
            return;
        }
        host = selected;
        resetState();
        Intent intent = new Intent(ACTION_BIND).setPackage(host);
        try {
            bound = app.bindService(intent, this, Context.BIND_AUTO_CREATE);
            Log.i(TAG, "bind " + host + ": " + bound);
        } catch (RuntimeException error) {
            bound = false;
            Log.w(TAG, "Cannot bind background Waze session", error);
        }
    }

    private static String resolveHost(Context context) {
        // Reuse the exact host selection logic already used by YouTubeCar's
        // WazeModClient, including its auto-detection and selected package.
        try {
            Class<?> type = Class.forName("com.otonoj1301.ytcar.waze.WazeOverlayPreferences");
            Method method = type.getDeclaredMethod("host", Context.class);
            method.setAccessible(true);
            Object value = method.invoke(null, context);
            if (value instanceof String) return (String) value;
        } catch (Throwable error) {
            Log.w(TAG, "Could not read selected Waze Mod host through app preferences", error);
        }
        SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String value = prefs.getString(KEY_HOST, "");
        return value == null || value.trim().isEmpty() ? null : value;
    }

    static void requestBackgroundAccess(Context context) {
        String host = resolveHost(context);
        if (host == null || !WAZE_PACKAGES.contains(host)) {
            throw new IllegalStateException("Không tìm thấy nguồn Waze Mod tương thích.");
        }
        Intent request = new Intent(ACTION_REQUEST_ACCESS)
                .setPackage(host)
                .putExtra(EXTRA_BACKGROUND_SESSION, true);
        try {
            context.startActivity(request);
        } catch (RuntimeException error) {
            throw new IllegalStateException("Không mở được yêu cầu cấp quyền của Waze Mod.", error);
        }
    }

    @Override public void onServiceConnected(final ComponentName name, final IBinder binder) {
        worker.post(new Runnable() {
            @Override public void run() {
                if (closed || host == null || !host.equals(name.getPackageName())) return;
                rawBinder = binder;
                try {
                    Object api = getApiInterface(binder);
                    int apiVersion = ((Integer) invokeApi(api, "getApiVersion")).intValue();
                    if (apiVersion < 1) {
                        startupUnsupported = true;
                        Log.w(TAG, "Waze Mod Data API version is too old");
                        return;
                    }
                    Bundle snapshot = (Bundle) invokeApi(api, "getSnapshot");
                    apiReady = snapshot != null && snapshot.containsKey("background_allowed");
                    if (!apiReady) {
                        startupUnsupported = true;
                        Log.i(TAG, "This Waze Mod version does not expose background sessions");
                        return;
                    }
                    startupUnsupported = false;
                    syncBackgroundSession();
                } catch (SecurityException error) {
                    Log.w(TAG, "Waze Mod access was denied", error);
                    unbindOnly();
                } catch (Throwable error) {
                    Log.w(TAG, "Could not initialize Waze Mod background API", error);
                    startupUnsupported = true;
                }
            }
        });
    }

    private static Object getApiInterface(IBinder binder) throws Exception {
        Class<?> stub = Class.forName("com.wazemod.api.IWazeModData$Stub");
        Method asInterface = stub.getMethod("asInterface", IBinder.class);
        return asInterface.invoke(null, binder);
    }

    private static Object invokeApi(Object api, String methodName) throws Exception {
        Class<?> apiType = Class.forName("com.wazemod.api.IWazeModData");
        return apiType.getMethod(methodName).invoke(api);
    }

    @Override public void onServiceDisconnected(ComponentName name) {
        worker.post(new Runnable() {
            @Override public void run() {
                rawBinder = null;
                apiReady = false;
                if (!closed && isAutoStartEnabled()) {
                    worker.removeCallbacks(heartbeat);
                    worker.postDelayed(new Runnable() {
                        @Override public void run() {
                            unbindOnly();
                            bindSelectedHost();
                        }
                    }, 2500L);
                }
            }
        });
    }

    @Override public void onBindingDied(ComponentName name) {
        worker.post(new Runnable() {
            @Override public void run() {
                unbindOnly();
                if (!closed && isAutoStartEnabled()) worker.postDelayed(new Runnable() {
                    @Override public void run() { bindSelectedHost(); }
                }, 2500L);
            }
        });
    }

    @Override public void onNullBinding(ComponentName name) {
        worker.post(new Runnable() {
            @Override public void run() {
                unbindOnly();
                startupUnsupported = true;
            }
        });
    }

    private void syncBackgroundSession() {
        worker.removeCallbacks(heartbeat);
        if (closed || !isAutoStartEnabled() || !bound || rawBinder == null ||
                host == null || !WAZE_PACKAGES.contains(host) || startupUnsupported || !apiReady) {
            return;
        }
        if (sentStartRequest && !isAutoStartEnabled()) {
            stopOwnedSession();
            return;
        }
        sentStartRequest = true;
        try {
            Bundle response = transactBackgroundSession(isMuteEnabled(), true);
            if (response == null) {
                startupUnsupported = true;
                Log.w(TAG, "Waze Mod does not support the background session protocol");
                return;
            }
            response.setClassLoader(PendingIntent.class.getClassLoader());
            if (response.getInt("version", 0) != SESSION_PROTOCOL_VERSION) {
                startupUnsupported = true;
                Log.w(TAG, "Incompatible Waze Mod background session protocol");
                return;
            }
            String state = response.getString("state", "unsupported");
            if ("consent_required".equals(state)) {
                sentStartRequest = false;
                Log.i(TAG, "Waze Mod background session consent is required");
                return;
            }
            if ("running".equals(state)) {
                failures = 0;
                nextAttemptAt = 0L;
                startedAt = -1L;
                worker.postDelayed(heartbeat, HEARTBEAT_MS);
                return;
            }
            if ("starting".equals(state)) {
                if (startedAt >= 0L && SystemClock.elapsedRealtime() - startedAt >= START_TIMEOUT_MS) {
                    Log.w(TAG, "Waze Mod background startup timed out");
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
                            worker.postDelayed(heartbeat, START_POLL_MS);
                            return;
                        } catch (PendingIntent.CanceledException | RuntimeException error) {
                            Log.w(TAG, "Waze Mod refused the background start PendingIntent", error);
                        }
                    } else {
                        Log.w(TAG, "Rejected untrusted Waze Mod startup PendingIntent");
                    }
                }
            }
            worker.postDelayed(heartbeat, HEARTBEAT_MS);
        } catch (SecurityException error) {
            Log.w(TAG, "Background session permission is missing", error);
            unbindOnly();
        } catch (RuntimeException error) {
            Log.w(TAG, "Background session sync failed", error);
            worker.postDelayed(heartbeat, HEARTBEAT_MS);
        }
    }

    private Bundle transactBackgroundSession(boolean mute, boolean start) {
        IBinder binder = rawBinder;
        if (binder == null) return null;
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        try {
            data.writeInterfaceToken(DESCRIPTOR);
            data.writeInt(SESSION_PROTOCOL_VERSION);
            data.writeInt(mute ? 1 : 0);
            data.writeInt(start ? 1 : 0);
            if (!binder.transact(TRANSACTION_SYNC_BACKGROUND_SESSION, data, reply, 0)) return null;
            reply.readException();
            if (reply.readInt() == 0) return null;
            Bundle result = reply.readBundle(PendingIntent.class.getClassLoader());
            if (result != null) result.setClassLoader(PendingIntent.class.getClassLoader());
            return result;
        } catch (RemoteException error) {
            Log.w(TAG, "Remote Waze Mod background session transaction failed", error);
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
        if (sentStartRequest && rawBinder != null) {
            try { transactBackgroundSession(false, false); }
            catch (RuntimeException error) { Log.w(TAG, "Could not stop owned Waze session", error); }
        }
        sentStartRequest = false;
        failures = 0;
        nextAttemptAt = 0L;
        startedAt = -1L;
    }

    private void resetState() {
        sentStartRequest = false;
        startupUnsupported = false;
        apiReady = false;
        failures = 0;
        nextAttemptAt = 0L;
        startedAt = -1L;
        rawBinder = null;
    }

    private void unbindOnly() {
        worker.removeCallbacks(heartbeat);
        rawBinder = null;
        apiReady = false;
        if (bound) {
            bound = false;
            try { app.unbindService(this); }
            catch (RuntimeException ignored) { }
        }
        resetState();
    }
}
