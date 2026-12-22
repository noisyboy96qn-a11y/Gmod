package com.ltdat.ytcar.adblock;

import android.os.SystemClock;
import android.util.Log;
import android.webkit.CookieManager;

import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.TimeUnit;

/**
 * Debounces WebView cookie persistence and keeps blocking disk I/O off the UI thread.
 *
 * WebView normally syncs cookies automatically. This explicit flush is retained
 * for session durability, but a page-finished callback no longer waits for disk.
 * Repeated navigations are coalesced; pausing the app requests an immediate flush.
 */
public final class CookieFlushScheduler {
    private static final String TAG = "YTCarCookieFlush";
    private static final long PAGE_FINISHED_DELAY_MS = 1500L;
    private static final Object LOCK = new Object();
    private static final ScheduledThreadPoolExecutor EXECUTOR;
    private static long generation;
    private static ScheduledFuture<?> pending;

    static {
        ThreadFactory factory = runnable -> {
            Thread thread = new Thread(runnable, "YTCar-CookieFlush");
            thread.setDaemon(true);
            return thread;
        };
        EXECUTOR = new ScheduledThreadPoolExecutor(1, factory);
        EXECUTOR.setRemoveOnCancelPolicy(true);
    }

    private CookieFlushScheduler() {}

    /** Called after navigation: coalesce nearby page-finished callbacks. */
    public static void schedule() {
        enqueue(PAGE_FINISHED_DELAY_MS);
    }

    /** Called as the app pauses: persist without blocking the main thread. */
    public static void flushSoon() {
        enqueue(0L);
    }

    private static void enqueue(long delayMs) {
        synchronized (LOCK) {
            final long ticket = ++generation;
            if (pending != null) {
                pending.cancel(false);
                pending = null;
            }
            pending = EXECUTOR.schedule(() -> flush(ticket), delayMs, TimeUnit.MILLISECONDS);
        }
    }

    private static void flush(long ticket) {
        synchronized (LOCK) {
            if (ticket != generation) return;
            pending = null;
        }

        long started = SystemClock.elapsedRealtime();
        try {
            CookieManager.getInstance().flush();
            long elapsed = SystemClock.elapsedRealtime() - started;
            if (elapsed >= 100L) {
                Log.d(TAG, "COOKIE_FLUSH_COMPLETE ms=" + elapsed);
            }
        } catch (Throwable error) {
            Log.w(TAG, "COOKIE_FLUSH_FAILED", error);
        }
    }
}
