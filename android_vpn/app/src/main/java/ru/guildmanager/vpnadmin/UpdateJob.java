package ru.guildmanager.vpnadmin;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class UpdateJob extends JobService {
    private static final String CHANNEL = "app_updates";
    private static final int ID = 5102;
    private static final long HOUR = 3600000L;
    private static final ExecutorService CHECKS = Executors.newSingleThreadExecutor();
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private JobParameters running;

    static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("app_updates", MODE_PRIVATE);
    }

    static void schedule(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (scheduler == null || scheduler.getPendingJob(ID) != null) return;
        scheduler.schedule(new JobInfo.Builder(ID, new ComponentName(context, UpdateJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true).setPeriodic(12 * HOUR).build());
    }

    static boolean notificationsEnabled(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager == null || !manager.areNotificationsEnabled()) return false;
        NotificationChannel channel = manager.getNotificationChannel(CHANNEL);
        return channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE;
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

    private static void discover(Context context) throws Exception {
        UpdateRelease release = UpdateRelease.check(context);
        String version = release == null ? null : release.version;
        settings(context).edit().putString("checked_install", installedVersion(context))
                .putString("available_version", version).putLong("last_checked", System.currentTimeMillis()).apply();
        notifyUpdate(context, version);
    }

    private static void notifyUpdate(Context context, String version) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager == null) return;
        if (version == null) {
            manager.cancel(ID);
            return;
        }
        if (Build.VERSION.SDK_INT >= 33 && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) return;
        manager.createNotificationChannel(new NotificationChannel(CHANNEL, "Обновления приложения", NotificationManager.IMPORTANCE_DEFAULT));
        SharedPreferences prefs = settings(context);
        if (!notificationsEnabled(context) || version.equals(prefs.getString("notified_version", ""))) return;
        PendingIntent open = PendingIntent.getActivity(context, 0, new Intent(context, UpdateActivity.class), PendingIntent.FLAG_IMMUTABLE);
        manager.notify(ID, new Notification.Builder(context, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle("Доступно обновление Guild VPN")
                .setContentText("Версия " + version + " · Нажмите для установки")
                .setContentIntent(open).setAutoCancel(true).build());
        prefs.edit().putString("notified_version", version).apply();
    }

    static void checkOnOpen(Context context, Runnable finished) {
        Context app = context.getApplicationContext();
        CHECKS.execute(() -> {
            SharedPreferences prefs = settings(app);
            long elapsed = System.currentTimeMillis() - prefs.getLong("last_checked", 0);
            long sinceAttempt = System.currentTimeMillis() - prefs.getLong("last_attempt", 0);
            boolean newInstall = !installedVersion(app).equals(prefs.getString("checked_install", ""));
            if ((newInstall || elapsed < 0 || elapsed >= 6 * HOUR) && (sinceAttempt < 0 || sinceAttempt > HOUR / 4)) {
                prefs.edit().putLong("last_attempt", System.currentTimeMillis()).apply();
                try { discover(app); } catch (Exception offline) { /* Retry on a later open or scheduled check. */ }
            } else {
                notifyUpdate(app, knownVersion(app));
            }
            MAIN.post(finished);
        });
    }

    @Override public boolean onStartJob(JobParameters params) {
        running = params;
        CHECKS.execute(() -> {
            boolean retry = false;
            try { discover(getApplicationContext()); } catch (Exception offline) { retry = true; }
            boolean reschedule = retry;
            MAIN.post(() -> {
                if (running == params) {
                    running = null;
                    jobFinished(params, reschedule);
                }
            });
        });
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) {
        if (running == params) running = null;
        return true;
    }
}
