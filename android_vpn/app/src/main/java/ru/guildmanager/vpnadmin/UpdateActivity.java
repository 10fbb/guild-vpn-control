package ru.guildmanager.vpnadmin;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Uses the system installer after downloading and validating the release in app-private storage. */
public final class UpdateActivity extends Activity {
    private static final int INSTALL_PERMISSION = 11;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private UpdateRelease release;
    private TextView status;
    private Button action;
    private Button notifications;
    private ProgressBar progress;
    private boolean busy;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setGravity(Gravity.START);
        body.setPadding(dp(24), dp(24), dp(24), dp(24));
        body.setBackgroundColor(0xff1b1d21);
        scroll.setBackgroundColor(0xff1b1d21);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        Button back = new Button(this);
        back.setText("Назад");
        back.setOnClickListener(v -> finish());
        body.addView(back);
        TextView heading = new TextView(this);
        heading.setText("Обновления Guild VPN");
        heading.setTextColor(0xfff4f4f3);
        heading.setTextSize(25);
        heading.setPadding(0, dp(18), 0, dp(12));
        body.addView(heading);
        status = new TextView(this);
        status.setTextColor(0xfff4f4f3);
        status.setTextSize(16);
        status.setPadding(0, 0, 0, dp(16));
        body.addView(status);
        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setIndeterminate(true);
        body.addView(progress, new LinearLayout.LayoutParams(-1, dp(4)));
        action = new Button(this);
        body.addView(action);
        notifications = new Button(this);
        notifications.setText("Включить уведомления");
        notifications.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName())));
        body.addView(notifications);
        scroll.addView(body);
        setContentView(scroll);
        check();
    }

    @Override protected void onResume() {
        super.onResume();
        notifications.setVisibility(UpdateJob.notificationsEnabled(this) ? View.GONE : View.VISIBLE);
    }

    private void check() {
        working("Проверяем обновления…");
        worker.execute(() -> {
            try {
                UpdateRelease found = UpdateRelease.check(this);
                deliver(() -> {
                    release = found;
                    if (found == null) ready("Установлена последняя версия.", "Проверить снова", this::check);
                    else ready("Доступна версия " + found.version + ".", "Скачать и установить", this::requestInstall);
                });
            } catch (Exception problem) {
                deliver(() -> ready("Не удалось проверить обновления. Проверьте подключение к интернету.", "Повторить", this::check));
            }
        });
    }

    private void requestInstall() {
        if (busy) return;
        if (!getPackageManager().canRequestPackageInstalls()) {
            try {
                startActivityForResult(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + getPackageName())), INSTALL_PERMISSION);
            } catch (ActivityNotFoundException unavailable) {
                ready("Android не открыл настройки установки. Разрешите установку для Guild VPN в настройках телефона.",
                        "Повторить", this::requestInstall);
            }
            return;
        }
        UpdateRelease selected = release;
        if (selected == null) { check(); return; }
        working("Скачиваем и проверяем APK…");
        worker.execute(() -> {
            try {
                selected.download(this);
                deliver(this::launchInstaller);
            } catch (Exception problem) {
                deliver(() -> ready("Скачивание или проверка APK не завершились.", "Повторить", this::requestInstall));
            }
        });
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == INSTALL_PERMISSION && getPackageManager().canRequestPackageInstalls() && release != null) {
            requestInstall();
        }
    }

    private void launchInstaller() {
        ready("APK проверен. Подтвердите обновление в Android.", "Установить", this::launchInstaller);
        if (!UpdateRelease.apkFile(this).isFile()) { requestInstall(); return; }
        try {
            startActivity(new Intent(Intent.ACTION_INSTALL_PACKAGE).setData(UpdateApkProvider.APK)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            ready("Android не открыл установщик.", "Повторить", this::requestInstall);
        }
    }

    private void deliver(Runnable finish) {
        runOnUiThread(() -> { if (!isFinishing() && !isDestroyed()) finish.run(); });
    }

    private void working(String label) {
        busy = true;
        status.setText(label);
        progress.setVisibility(View.VISIBLE);
        action.setVisibility(View.GONE);
    }

    private void ready(String label, String button, Runnable onClick) {
        busy = false;
        status.setText(label);
        progress.setVisibility(View.GONE);
        action.setText(button);
        action.setOnClickListener(v -> onClick.run());
        action.setVisibility(View.VISIBLE);
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    @Override protected void onDestroy() { worker.shutdownNow(); super.onDestroy(); }
}
