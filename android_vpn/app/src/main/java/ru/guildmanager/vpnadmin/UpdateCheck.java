package ru.guildmanager.vpnadmin;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

final class UpdateCheck {
    private static final long MIN_INTERVAL = 15 * 60_000L;
    private static final ExecutorService CHECKS = Executors.newSingleThreadExecutor();
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static long lastAttempt = -MIN_INTERVAL;

    private UpdateCheck() {}

    private static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("app_updates", Context.MODE_PRIVATE);
    }

    private static String installedVersion(Context context) {
        try { return context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName; }
        catch (PackageManager.NameNotFoundException impossible) { throw new IllegalStateException(impossible); }
    }

    static String knownVersion(Context context) {
        SharedPreferences settings = settings(context);
        return installedVersion(context).equals(settings.getString("checked_install", ""))
                ? settings.getString("available_version", null) : null;
    }

    static Future<?> onOpen(Context context, Runnable finished) {
        Context app = context.getApplicationContext();
        return CHECKS.submit(() -> {
            long now = SystemClock.elapsedRealtime();
            if (now - lastAttempt < MIN_INTERVAL) return;
            try {
                UpdateRelease release = UpdateRelease.check(app);
                if (Thread.currentThread().isInterrupted()) return;
                settings(app).edit().putString("checked_install", installedVersion(app))
                        .putString("available_version", release == null ? null : release.version).apply();
                MAIN.post(finished);
            } catch (Exception offline) {
                // Manual checking is still available from the update screen.
            } finally {
                if (!Thread.currentThread().isInterrupted()) lastAttempt = now;
            }
        });
    }
}
