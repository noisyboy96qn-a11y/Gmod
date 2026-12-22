package com.otonoj1301.ytcar.waze;

import android.app.Activity;
import android.app.Application;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;

/** Registers foreground-app lifecycle tracking without modifying the player. */
public final class WazeBackgroundInitProvider extends ContentProvider {
    @Override public boolean onCreate() {
        Context context = getContext();
        if (context == null) return false;
        Context appContext = context.getApplicationContext();
        if (appContext instanceof Application) {
            ((Application) appContext).registerActivityLifecycleCallbacks(new Lifecycle());
            return true;
        }
        return false;
    }

    private static final class Lifecycle implements Application.ActivityLifecycleCallbacks {
        private final Handler main = new Handler(Looper.getMainLooper());
        private WazeBackgroundManager manager;
        private boolean targetResumed;
        private final Runnable delayedClose = new Runnable() {
            @Override public void run() {
                if (!targetResumed && manager != null) {
                    WazeBackgroundManager current = manager;
                    manager = null;
                    current.close();
                }
            }
        };

        private boolean isTarget(Activity activity) {
            String name = activity.getClass().getName();
            return "com.otonoj1301.ytcar.MainActivity".equals(name)
                    || "com.otonoj1301.ytcar.car.YTCarActivity".equals(name)
                    || "com.otonoj1301.ytcar.OpenPlayerActivity".equals(name)
                    || "com.otonoj1301.ytcar.waze.WazeBackgroundSettingsActivity".equals(name);
        }

        @Override public void onActivityResumed(Activity activity) {
            if (!isTarget(activity)) return;
            targetResumed = true;
            main.removeCallbacks(delayedClose);
            if (manager == null) {
                manager = new WazeBackgroundManager(activity.getApplicationContext());
                manager.start();
            } else {
                manager.refresh();
            }
        }

        @Override public void onActivityPaused(Activity activity) {
            if (!isTarget(activity)) return;
            if (activity.isInPictureInPictureMode()) return;
            targetResumed = false;
            main.removeCallbacks(delayedClose);
            main.postDelayed(delayedClose, 1200L);
        }

        @Override public void onActivityStopped(Activity activity) {
            if (!isTarget(activity) || activity.isInPictureInPictureMode()) return;
            targetResumed = false;
            main.removeCallbacks(delayedClose);
            main.postDelayed(delayedClose, 1200L);
        }

        @Override public void onActivityCreated(Activity activity, Bundle state) { }
        @Override public void onActivityStarted(Activity activity) { }
        @Override public void onActivitySaveInstanceState(Activity activity, Bundle state) { }
        @Override public void onActivityDestroyed(Activity activity) { }
    }

    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String sort) { return null; }
    @Override public String getType(Uri uri) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { return null; }
    @Override public int delete(Uri uri, String selection, String[] args) { return 0; }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] args) { return 0; }
}
