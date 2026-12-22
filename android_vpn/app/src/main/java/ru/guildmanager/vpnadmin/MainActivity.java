package ru.guildmanager.vpnadmin;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.app.KeyguardManager;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

public final class MainActivity extends Activity {
    private static final int BACKGROUND = 0xff1b1d21;
    private static final int INK = 0xfff4f4f3;
    private static final int SURFACE = 0xff24272c;
    private static final int CONTROL = 0xff30343b;
    private static final int MUTED = 0xffb7bac1;
    private static final int LINE = 0xff383b42;
    private static final int PRIMARY = 0xfff2f2ef;
    private static final int GREEN = 0xffa5dfc4;
    private static final int GREEN_BG = 0xff253932;
    private static final int AMBER = 0xffffc98f;
    private static final int AMBER_BG = 0xff32271f;
    private static final int AMBER_LINE = 0xff574237;
    private static final int RED = 0xffffafb6;
    private static final int RED_BG = 0xff422931;
    private static final ZoneId MOSCOW = ZoneId.of("Europe/Moscow");
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm", Locale.forLanguageTag("ru"));
    private static final int SAVE_CONFIGURATION = 6;
    private static final int UNLOCK = 7;
    private static final int UNLOCK_FOR_PAIRING = 8;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private VpnClient client;
    private JSONObject snapshot = new JSONObject();
    private LinearLayout shell, content, nav, list;
    private ScrollView scroll;
    private ProgressBar progress;
    private TextView updateAction;
    private final TextView[] serverButtons = new TextView[VpnClient.Server.values().length];
    private VpnClient.Server server;
    private Future<?> updateCheck;
    private String tab = "overview";
    private String profileId;
    private String filter = "all";
    private String query = "";
    private String error;
    private byte[] exportBuffer;
    private AlertDialog qrDialog;
    private boolean busy;
    private boolean snapshotPaired;
    private boolean ownerUnlocked;
    private long backgroundAt;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.TRANSPARENT);
        getWindow().setNavigationBarColor(Color.TRANSPARENT);
        client = new VpnClient(this);
        server = getPreferences(MODE_PRIVATE).getBoolean("amsterdam2", false)
                ? VpnClient.Server.AMSTERDAM_2 : VpnClient.Server.AMSTERDAM_1;
        buildShell();
        if (!client.paired(server)) load();
    }

    private void buildShell() {
        shell = column();
        shell.setBackgroundColor(BACKGROUND);
        shell.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                android.graphics.Insets keyboard = insets.getInsets(WindowInsets.Type.ime());
                view.setPadding(bars.left, bars.top, bars.right, Math.max(bars.bottom, keyboard.bottom));
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(), insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        LinearLayout header = row();
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(20), dp(4), dp(16), dp(5));
        TextView brand = text("Guild VPN", 19, INK, true);
        brand.setLetterSpacing(-0.02f);
        header.addView(brand, new LinearLayout.LayoutParams(0, -2, 1));
        updateAction = button("Обновить", GREEN, BACKGROUND, this::openUpdates);
        updateAction.setTextSize(13);
        updateAction.setVisibility(View.GONE);
        header.addView(updateAction);
        TextView access = button("Доступ", INK, BACKGROUND, () -> open("access"));
        access.setTextSize(13);
        access.setBackground(ripple(BACKGROUND, 24, LINE));
        header.addView(access);
        shell.addView(header);
        LinearLayout servers = row();
        servers.setPadding(dp(20), 0, dp(20), dp(8));
        for (VpnClient.Server candidate : VpnClient.Server.values()) {
            TextView control = button(candidate.label, INK, SURFACE, () -> switchServer(candidate));
            control.setTextSize(13);
            LinearLayout.LayoutParams placement = new LinearLayout.LayoutParams(0, -2, 1);
            if (candidate == VpnClient.Server.AMSTERDAM_1) placement.setMarginEnd(dp(8));
            servers.addView(control, placement);
            serverButtons[candidate.ordinal()] = control;
        }
        shell.addView(servers);
        divider(shell);
        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setIndeterminate(true);
        progress.setIndeterminateTintList(ColorStateList.valueOf(GREEN));
        progress.setVisibility(View.INVISIBLE);
        shell.addView(progress, new LinearLayout.LayoutParams(-1, dp(3)));
        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        content = column();
        content.setPadding(dp(20), dp(12), dp(20), dp(18));
        scroll.addView(content, new ScrollView.LayoutParams(-1, -2));
        shell.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        nav = row();
        divider(shell);
        nav.setBackgroundColor(BACKGROUND);
        nav.setPadding(dp(10), dp(5), dp(10), dp(5));
        shell.addView(nav);
        setContentView(shell);
        shell.requestApplyInsets();
        render();
    }

    private void open(String screen) {
        tab = screen;
        profileId = null;
        render();
        scroll.scrollTo(0, 0);
    }

    private void switchServer(VpnClient.Server candidate) {
        if (busy || server == candidate) return;
        server = candidate;
        getPreferences(MODE_PRIVATE).edit().putBoolean("amsterdam2", candidate == VpnClient.Server.AMSTERDAM_2).apply();
        snapshot = new JSONObject();
        profileId = null;
        filter = "all";
        query = "";
        error = null;
        render();
        scroll.scrollTo(0, 0);
        if (!client.paired(server) || ownerUnlocked) load();
    }

    private void refreshServerButtons() {
        for (VpnClient.Server candidate : VpnClient.Server.values()) {
            TextView control = serverButtons[candidate.ordinal()];
            boolean selected = candidate == server;
            control.setEnabled(!busy);
            control.setSelected(selected);
            control.setTextColor(selected ? GREEN : INK);
            control.setBackground(ripple(selected ? GREEN_BG : SURFACE, 12, selected ? GREEN : LINE));
        }
    }

    private void load() {
        VpnClient.Server selected = server;
        runTask(() -> client.state(selected), this::replaceSnapshot);
    }

    private void replaceSnapshot(JSONObject value) {
        snapshot = value;
        snapshotPaired = client.paired(server);
    }

    private interface Request { JSONObject run() throws Exception; }
    private interface Result { void use(JSONObject value); }

    private void runTask(Request request, Result result) {
        if (busy) return;
        busy = true;
        refreshServerButtons();
        progress.setVisibility(View.VISIBLE);
        error = null;
        executor.submit(() -> {
            JSONObject reply = null;
            String problem = null;
            try { reply = request.run(); }
            catch (java.net.SocketTimeoutException timeout) { problem = "Сервер не ответил вовремя. Обновите список перед повторным действием."; }
            catch (java.io.IOException failure) { problem = failure.getMessage(); }
            catch (Exception failure) { problem = "Не удалось завершить действие. Обновите данные и повторите попытку."; }
            final JSONObject value = reply;
            final String message = problem;
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed()) return;
                busy = false;
                progress.setVisibility(View.INVISIBLE);
                if (value != null) result.use(value);
                else {
                    error = message == null ? "Действие не завершено." : message;
                    Toast.makeText(this, error, Toast.LENGTH_LONG).show();
                }
                render();
            });
        });
    }

    private void mutate(String operation, JSONObject payload, Result after) {
        VpnClient.Server selected = server;
        runTask(() -> {
            JSONObject result = client.action(selected, operation, payload);
            result.put("snapshot", client.state(selected));
            return result;
        }, reply -> {
            replaceSnapshot(reply.optJSONObject("snapshot"));
            after.use(reply);
        });
    }

    private void render() {
        refreshServerButtons();
        boolean live = client.paired(server);
        if (snapshotPaired != live) {
            snapshot = new JSONObject();
            snapshotPaired = live;
            profileId = null;
        }
        if (live) getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
        content.removeAllViews();
        nav.removeAllViews();
        if (live && !ownerUnlocked) {
            heading("Панель заблокирована", "Подтвердите блокировку экрана, чтобы открыть управление VPN.");
            content.addView(primary("Разблокировать", () -> requestUnlock(false)));
            return;
        }
        bottom("Обзор", "overview");
        bottom("Устройства", "devices");
        bottom("Диагностика", "diagnostics");
        if (error != null) notice("Не удалось обновить данные", error, AMBER_BG, AMBER);
        if (tab.equals("access")) {
            access();
        } else if (!snapshot.has("status")) {
            heading(server.label, busy ? "Загружаем данные сервера…" : null);
            if (!busy) content.addView(primary("Обновить данные", this::load));
        } else if (tab.equals("devices") && profileId != null) {
            JSONObject item = find(profileId);
            if (item == null) devices(); else profile(item);
        } else if (tab.equals("devices")) {
            devices();
        } else if (tab.equals("diagnostics")) {
            diagnostics();
        } else {
            overview();
        }
    }

    private void overview() {
        JSONObject s = status();
        String vpn = s.optString("service");
        boolean active = vpn.equals("active");
        TextView service = text(active ? "●  Служба активна" : vpn.isEmpty() ? "Состояние неизвестно" : "●  Служба недоступна",
                12, active ? GREEN : AMBER, true);
        service.setPadding(dp(10), dp(5), dp(10), dp(5));
        service.setBackground(round(active ? GREEN_BG : AMBER_BG, 20));
        content.addView(service, new LinearLayout.LayoutParams(-2, -2));
        gap(content, 9);
        TextView headline = text(vpn.isEmpty() ? "Состояние VPN" : active ? "VPN запущен" : "VPN недоступен", 36, INK, true);
        headline.setLetterSpacing(-0.045f);
        content.addView(headline);
        String vpnInfo = "AmneziaWG · " + s.optString("interface", "awg0");
        String checked = client.paired(server) ? (s.has("at") ? "Проверено в " + shortTime(s.optLong("at")) : "Ожидаем данные сервера") : "Демонстрационные данные";
        content.addView(text(vpnInfo + "\n" + checked, 13, MUTED, false));
        gap(content, 12);
        LinearLayout stats = row();
        stats.addView(metric(s.has("active") ? String.valueOf(s.optInt("active")) : "—", "Разрешено устройств"), new LinearLayout.LayoutParams(0, -2, 1));
        stats.addView(metric(s.has("recent") ? String.valueOf(s.optInt("recent")) : "—", "Связь за 5 минут"), new LinearLayout.LayoutParams(0, -2, 1));
        content.addView(stats);
        gap(content, 12);
        if (s.has("dns") && !dnsOk(s)) dnsWarning();
        LinearLayout section = row();
        section.setGravity(Gravity.CENTER_VERTICAL);
        section.addView(text("Недавние подключения", 16, INK, true), new LinearLayout.LayoutParams(0, -2, 1));
        TextView all = button("Все устройства", INK, BACKGROUND, () -> open("devices"));
        all.setTextSize(12);
        all.setPadding(dp(7), dp(4), dp(1), dp(4));
        section.addView(all);
        gap(content, 4);
        content.addView(section);
        List<JSONObject> recent = peers();
        recent.removeIf(p -> !p.optString("state").equals("active") || p.isNull("handshake_age"));
        recent.sort((a, b) -> Integer.compare(a.optInt("handshake_age"), b.optInt("handshake_age")));
        if (recent.isEmpty()) content.addView(text("Нет зарегистрированных подключений.", 14, MUTED, false));
        for (int i = 0; i < Math.min(2, recent.size()); i++) deviceRow(content, recent.get(i), true);
        gap(content, 12);
        content.addView(primary("＋ Добавить устройство", this::create));
    }

    private void devices() {
        heading("Устройства", "Один профиль подключения на устройство");
        content.addView(primary("＋ Добавить устройство", this::create));
        gap(content, 10);
        EditText search = field("Имя или устройство", query);
        search.setInputType(InputType.TYPE_CLASS_TEXT);
        content.addView(search);
        LinearLayout filters = row();
        for (String[] choice : new String[][]{{"all", "Все"}, {"active", "Разрешены"}, {"paused", "На паузе"}, {"revoked", "Отозваны"}}) {
            boolean selected = choice[0].equals(filter);
            TextView control = button(choice[1], selected ? BACKGROUND : MUTED, selected ? PRIMARY : BACKGROUND, () -> {
                filter = choice[0];
                render();
            });
            control.setTextSize(12);
            control.setPadding(dp(4), 0, dp(4), 0);
            control.setSelected(selected);
            filters.addView(control, new LinearLayout.LayoutParams(0, -2, 1));
        }
        gap(content, 5);
        content.addView(filters);
        list = column();
        content.addView(list);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence value, int start, int count, int after) { }
            public void onTextChanged(CharSequence value, int start, int before, int count) { query = value.toString(); fillList(); }
            public void afterTextChanged(Editable value) { }
        });
        fillList();
    }

    private void fillList() {
        list.removeAllViews();
        int count = 0;
        for (JSONObject p : peers()) {
            String label = p.optString("name") + " " + p.optString("owner");
            if ((!filter.equals("all") && !p.optString("state").equals(filter)) || !label.toLowerCase(Locale.ROOT).contains(query.trim().toLowerCase(Locale.ROOT))) continue;
            deviceRow(list, p, false);
            count++;
        }
        if (count == 0) {
            gap(list, 12);
            list.addView(text("Устройства не найдены. Проверьте поиск и фильтр.", 15, MUTED, false));
        }
    }

    private void deviceRow(LinearLayout parent, JSONObject p, boolean recent) {
        LinearLayout item = row();
        item.setGravity(Gravity.CENTER_VERTICAL);
        item.setMinimumHeight(dp(54));
        item.setPadding(0, dp(6), dp(4), dp(6));
        item.setBackground(ripple(BACKGROUND, 8));
        String title = p.optString("name");
        String initial = title.isEmpty() ? "?" : title.substring(0, title.offsetByCodePoints(0, 1)).toUpperCase(Locale.ROOT);
        TextView avatar = text(initial, 14, stateColor(p), true);
        avatar.setGravity(Gravity.CENTER);
        avatar.setBackground(round(CONTROL, 9));
        avatar.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        item.addView(avatar, new LinearLayout.LayoutParams(dp(36), dp(36)));
        LinearLayout name = column();
        name.setPadding(dp(9), 0, dp(6), 0);
        name.addView(text(title, 15, INK, true));
        String subtitle = p.optString("owner") + " · " + (recent ? lastSeen(p.optLong("handshake_age", -1)) : stateLabel(p));
        name.addView(text(subtitle, 12, MUTED, false));
        item.addView(name, new LinearLayout.LayoutParams(0, -2, 1));
        item.addView(text("›", 24, MUTED, false));
        clickable(item, title + ", " + subtitle + ". Открыть профиль", () -> showProfile(p.optString("id")));
        parent.addView(item);
        divider(parent);
    }

    private void showProfile(String id) { tab = "devices"; profileId = id; render(); scroll.scrollTo(0, 0); }

    private void profile(JSONObject p) {
        String id = p.optString("id");
        String state = p.optString("state");
        TextView back = button("‹ Все устройства", INK, BACKGROUND, () -> open("devices"));
        back.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        back.setPadding(0, dp(7), dp(6), dp(7));
        back.setTextSize(13);
        content.addView(back, new LinearLayout.LayoutParams(-2, -2));
        heading(p.optString("name"), p.optString("owner"));
        divider(content);
        detail(content, "Доступ", stateLabel(p), stateColor(p));
        detail(content, "Срок доступа", p.isNull("expires") ? "Бессрочно" : time(p.optLong("expires")));
        detail(content, "Последняя связь", lastSeen(p.optLong("handshake_age", -1)));
        detail(content, "Получено сервером", gb(p.optLong("rx")));
        detail(content, "Отправлено сервером", gb(p.optLong("tx")));
        gap(content, 16);
        content.addView(text("Действия", 17, INK, true));
        gap(content, 8);
        divider(content);
        actionRow("Изменить подписи", INK, () -> chooseLabel(p));
        if (!state.equals("revoked")) {
            actionRow("Изменить срок", INK, () -> chooseExpiry(value -> change(id, "expires", value)));
            String next = state.equals("active") ? "paused" : "active";
            String action = state.equals("active") ? "Приостановить доступ" : "Возобновить доступ";
            actionRow(action, INK, () -> confirm(action, "Устройство «" + p.optString("name") + "»", () -> change(id, next, null)));
            if (p.optBoolean("has_client")) {
                actionRow("Получить конфигурацию", INK, () -> chooseConfiguration(id, false));
            } else {
                gap(content, 7);
                content.addView(text("Клиентский файл старого профиля отсутствует. Для нового файла создайте отдельный профиль.", 12, MUTED, false));
                gap(content, 5);
            }
            actionRow("Отозвать доступ", RED, () -> confirm("Отозвать доступ?", "Устройство «" + p.optString("name") + "» потеряет доступ. Для повторного подключения понадобится новый профиль.", () -> change(id, "revoked", null)));
        }
    }

    private void diagnostics() {
        JSONObject s = status();
        heading("Диагностика", s.has("at") ? "Проверено в " + time(s.optLong("at")) : "Ожидаем результаты проверки");
        content.addView(primary("Обновить проверку", this::load));
        gap(content, 12);
        LinearLayout checks = panel(SURFACE);
        checks.addView(text("На сервере", 19, INK, true));
        detail(checks, "VPN-служба", s.optString("service", "—").equals("active") ? "Активна" : s.optString("service", "—"));
        detail(checks, "Интерфейс", s.optString("interface", "—"));
        JSONObject dns = s.optJSONObject("dns");
        if (dns != null) {
            for (String name : new String[]{"example.com", "github.com", "cloudflare.com"}) {
                String result = dns.optString(name, "—");
                detail(checks, name, result.equals("NOERROR") ? "Разрешается" : result, result.equals("NOERROR") ? GREEN : AMBER);
            }
        }
        detail(checks, "Диск занят", s.has("disk_percent") ? s.optInt("disk_percent") + "%" : "—");
        detail(checks, "Доступно памяти", s.has("memory_available_mib") ? s.optInt("memory_available_mib") + " МиБ" : "—");
        if (s.optBoolean("config_drift") || s.optBoolean("pending")) detail(checks, "Конфигурация", "Требует сверки");
        content.addView(checks);
        gap(content, 12);
        notice("Внешний VPN-тест", "Для этой проверки нужен отдельный узел. Результаты выше получены со стороны сервера.", SURFACE, INK);
        gap(content, 17);
        long rx = 0;
        long tx = 0;
        for (JSONObject peer : peers()) { rx += peer.optLong("rx"); tx += peer.optLong("tx"); }
        LinearLayout traffic = panel(SURFACE);
        traffic.addView(text("Трафик с начала учёта", 19, INK, true));
        detail(traffic, "Получено сервером", gb(rx));
        detail(traffic, "Отправлено сервером", gb(tx));
        content.addView(traffic);
        gap(content, 18);
        content.addView(text("История действий", 20, INK, true));
        JSONArray history = snapshot.optJSONArray("history");
        if (history == null || history.length() == 0) content.addView(text("Пока нет записей.", 14, MUTED, false));
        else {
            int limit = Math.min(history.length(), 12);
            for (int i = 0; i < limit; i++) {
                int index = client.paired(server) ? i : history.length() - 1 - i;
                JSONObject entry = history.optJSONObject(index);
                if (entry == null) continue;
                gap(content, 6);
                notice(entry.optString("action"), entry.optString("at"), SURFACE, INK);
            }
        }
    }

    private void access() {
        if (server == VpnClient.Server.AMSTERDAM_2) {
            heading("Доступ · Амстердам 2", client.independent() ? "Независимая привязка активна" : "Активация доступа");
            if (client.independent()) {
                content.addView(button("Отвязать от Амстердама 2", RED, RED_BG, () -> confirm("Отвязать от Амстердама 2?",
                        "Для повторной активации понадобится отдельный код.", () -> runTask(() -> {
                            client.disconnectSecondary();
                            return new JSONObject();
                        }, this::replaceSnapshot))));
            } else {
                content.addView(primary("Ввести код Амстердама 2", () -> requestUnlock(true)));
                if (client.paired(server)) actionRow("Проверить активацию", INK, this::load);
            }
            gap(content, 18);
            actionRow("Обновления приложения", INK, this::openUpdates);
            return;
        }
        heading("Доступ", client.paired(server) ? "Телефон привязан к серверу" : "Демонстрационный режим");
        notice(client.paired(server) ? "Личная панель" : "Попробуйте на примерах",
                client.paired(server) ? "Управление с этого телефона можно отозвать на сервере." : "Изменения хранятся до закрытия приложения. Для работы с сервером нужен одноразовый код владельца.", SURFACE, INK);
        gap(content, 12);
        if (client.paired(server)) {
            content.addView(button("Отвязать телефон", RED, RED_BG, () -> confirm("Отвязать телефон?", "Для нового входа понадобится код владельца.", () -> runTask(() -> {
                client.disconnect(); return client.state(VpnClient.Server.AMSTERDAM_1);
            }, data -> { replaceSnapshot(data); tab = "overview"; }))));
        } else {
            content.addView(primary("Привязать телефон", () -> requestUnlock(true)));
        }
        gap(content, 18);
        actionRow("Обновления приложения", INK, this::openUpdates);
        gap(content, 18);
        content.addView(text("Уведомления в Telegram", 20, INK, true));
        content.addView(text("Эти настройки управляют уведомлениями вашего бота.", 14, MUTED, false));
        JSONObject flags = snapshot.optJSONObject("notices");
        if (flags != null) {
            for (String[] setting : new String[][]{{"dns", "Сбой DNS"}, {"service", "Недоступность VPN"}, {"expiry", "Окончание доступа"}}) {
                Switch control = new Switch(this);
                control.setText(setting[1]);
                control.setTextColor(INK);
                control.setTextSize(15);
                control.setMinHeight(dp(48));
                control.setChecked(flags.optBoolean(setting[0]));
                control.setOnCheckedChangeListener((button, checked) -> mutate("notices", json("key", setting[0], "value", checked), ignored -> {}));
                content.addView(control);
            }
        }
    }

    private void pair() {
        VpnClient.Server selected = server;
        boolean second = selected == VpnClient.Server.AMSTERDAM_2;
        EditText code = field("Одноразовый код", "");
        code.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        new AlertDialog.Builder(this).setTitle(second ? "Привязка Амстердама 2" : "Привязать телефон")
                .setMessage(second ? "Введите одноразовый код, выпущенный на сервере Амстердам 2."
                        : "Получите код командой /android в личном чате с вашим VPN-ботом.")
                .setView(dialogFields(code)).setNegativeButton("Отмена", null).setPositiveButton("Привязать", (d, w) -> {
                    String value = code.getText().toString().trim();
                    if (!value.matches("[A-Za-z0-9_-]{20,64}")) { Toast.makeText(this, "Проверьте код привязки.", Toast.LENGTH_SHORT).show(); return; }
                    runTask(() -> {
                        if (second) client.pairSecondary(value); else client.pair(value);
                        return client.state(selected);
                    }, data -> { replaceSnapshot(data); tab = "overview"; });
                }).show();
    }

    private void requestUnlock(boolean pairing) {
        KeyguardManager keyguard = getSystemService(KeyguardManager.class);
        if (keyguard == null || !keyguard.isDeviceSecure()) {
            new AlertDialog.Builder(this).setTitle("Включите блокировку экрана")
                    .setMessage("В настройках Android задайте PIN, пароль или графический ключ. Затем вернитесь в Guild VPN.")
                    .setPositiveButton("Понятно", null).show();
            return;
        }
        Intent confirmation = keyguard.createConfirmDeviceCredentialIntent("Guild VPN", "Подтвердите доступ к управлению VPN");
        if (confirmation != null) startActivityForResult(confirmation, pairing ? UNLOCK_FOR_PAIRING : UNLOCK);
    }

    @Override protected void onStart() {
        super.onStart();
        if (backgroundAt > 0 && SystemClock.elapsedRealtime() - backgroundAt >= 60000) {
            ownerUnlocked = false;
            render();
        }
        backgroundAt = 0;
        showUpdateAction();
        updateCheck = UpdateCheck.onOpen(this, this::showUpdateAction);
    }

    private void openUpdates() { startActivity(new Intent(this, UpdateActivity.class)); }

    private void showUpdateAction() {
        if (!isFinishing() && !isDestroyed() && updateAction != null) {
            updateAction.setVisibility(UpdateCheck.knownVersion(this) == null ? View.GONE : View.VISIBLE);
        }
    }

    @Override protected void onStop() {
        backgroundAt = SystemClock.elapsedRealtime();
        if (updateCheck != null) updateCheck.cancel(true);
        if (qrDialog != null) qrDialog.dismiss();
        super.onStop();
    }

    private void create() {
        EditText owner = field("Владелец", "");
        EditText name = field("Название устройства", "");
        AlertDialog form = new AlertDialog.Builder(this).setTitle("Новое устройство").setView(dialogFields(owner, name))
                .setNegativeButton("Отмена", null).setPositiveButton("Выбрать срок", null).create();
        form.setOnShowListener(ignored -> form.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            if (missing(owner) || missing(name)) return;
            String ownerName = owner.getText().toString().trim();
            String deviceName = name.getText().toString().trim();
            chooseExpiry(value -> confirm("Создать доступ?", server.label + "\n" + ownerName + " / " + deviceName + "\n" + (value == null ? "Бессрочно" : "До " + time(value)), () -> {
                form.dismiss();
                mutate("create", json("owner", ownerName, "name", deviceName, "expires", value), reply -> {
                    tab = "devices";
                    profileId = reply.optString("id");
                    scroll.scrollTo(0, 0);
                    if (backgroundAt == 0) chooseConfiguration(profileId, true);
                });
            }));
        }));
        form.show();
    }

    private void chooseLabel(JSONObject p) {
        String[] labels = {"Название устройства", "Владелец"};
        new AlertDialog.Builder(this).setTitle("Изменить подписи").setItems(labels, (dialog, index) ->
                editLabel(p, labels[index], index == 0 ? "name" : "owner"))
                .setNegativeButton("Отмена", null).show();
    }

    private void editLabel(JSONObject p, String title, String key) {
        EditText value = field(title, p.optString(key));
        AlertDialog form = new AlertDialog.Builder(this).setTitle(title).setView(dialogFields(value))
                .setNegativeButton("Отмена", null).setPositiveButton("Сохранить", null).create();
        form.setOnShowListener(ignored -> form.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            if (missing(value)) return;
            form.dismiss();
            change(p.optString("id"), key, value.getText().toString().trim());
        }));
        form.show();
    }

    private interface ExpiryChoice { void use(Long deadline); }

    private void chooseExpiry(ExpiryChoice selected) {
        String[] choices = {"7 дней", "30 дней", "90 дней", "Бессрочно", "Указать дату"};
        new AlertDialog.Builder(this).setTitle("Срок доступа").setItems(choices, (dialog, index) -> {
            if (index < 3) selected.use(Instant.now().plusSeconds(new int[]{7, 30, 90}[index] * 86400L).getEpochSecond());
            else if (index == 3) selected.use(null);
            else {
                LocalDate today = LocalDate.now(MOSCOW);
                DatePickerDialog picker = new DatePickerDialog(this, (view, year, month, day) -> selected.use(
                        LocalDate.of(year, month + 1, day).atTime(LocalTime.of(23, 59, 59)).atZone(MOSCOW).toEpochSecond()),
                        today.getYear(), today.getMonthValue() - 1, today.getDayOfMonth());
                picker.getDatePicker().setMinDate(System.currentTimeMillis() - 1000);
                picker.show();
            }
        }).setNegativeButton("Отмена", null).show();
    }

    private void change(String id, String change, Object value) {
        mutate("change", json("id", id, "kind", change, "value", value), ignored -> {});
    }

    private void chooseConfiguration(String id, boolean created) {
        String[] formats = {"Файл .conf", "QR-код (.png)"};
        new AlertDialog.Builder(this).setTitle(created ? "Доступ создан" : "Получить конфигурацию")
                .setItems(formats, (dialog, index) -> exportConfiguration(id, index == 1))
                .setNegativeButton("Закрыть", null).show();
    }

    private void exportConfiguration(String id, boolean qr) {
        VpnClient.Server selected = server;
        runTask(() -> client.action(selected, "export", json("id", id, "format", qr ? "qr" : "conf")), configuration -> {
            if (backgroundAt != 0 || (client.paired(selected) && !ownerUnlocked)) return;
            if (!qr) {
                saveFile(configuration.optString("filename", "vpn.conf"), "application/octet-stream",
                        configuration.optString("content").getBytes(StandardCharsets.UTF_8));
                return;
            }
            byte[] png;
            try { png = Base64.decode(configuration.optString("png"), Base64.DEFAULT); }
            catch (IllegalArgumentException invalid) { png = new byte[0]; }
            Bitmap bitmap = BitmapFactory.decodeByteArray(png, 0, png.length);
            if (bitmap == null) {
                Toast.makeText(this, "Не удалось открыть QR-код. Можно сохранить файл .conf.", Toast.LENGTH_LONG).show();
                return;
            }
            showQr(bitmap, png, configuration.optString("filename", "vpn.png"));
        });
    }

    private void showQr(Bitmap bitmap, byte[] png, String filename) {
        LinearLayout body = column();
        body.setPadding(dp(20), 0, dp(20), 0);
        ImageView image = new ImageView(this);
        image.setImageBitmap(bitmap);
        image.setContentDescription("QR-код профиля VPN");
        image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        body.addView(image, new LinearLayout.LayoutParams(-1, dp(260)));
        body.addView(text("Отсканируйте код в AmneziaWG на другом телефоне или сохраните PNG. Код содержит ключ VPN.", 13, MUTED, false));

        qrDialog = new AlertDialog.Builder(this).setTitle("QR-код AmneziaWG").setView(body)
                .setNegativeButton("Закрыть", null)
                .setPositiveButton("Сохранить PNG", (dialog, which) -> saveFile(filename, "image/png", png))
                .create();
        qrDialog.setOnDismissListener(dialog -> qrDialog = null);
        if (qrDialog.getWindow() != null) qrDialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        qrDialog.show();
    }

    private void saveFile(String filename, String mimeType, byte[] bytes) {
        exportBuffer = bytes;
        Intent picker = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(mimeType).putExtra(Intent.EXTRA_TITLE, filename);
        try { startActivityForResult(picker, SAVE_CONFIGURATION); }
        catch (android.content.ActivityNotFoundException failure) {
            exportBuffer = null;
            Toast.makeText(this, "На телефоне нет приложения для выбора файла.", Toast.LENGTH_LONG).show();
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == UNLOCK || requestCode == UNLOCK_FOR_PAIRING) {
            if (resultCode == RESULT_OK) {
                backgroundAt = 0;
                ownerUnlocked = true;
                if (requestCode == UNLOCK_FOR_PAIRING) pair();
                else load();
            }
            return;
        }
        if (requestCode != SAVE_CONFIGURATION) return;
        byte[] value = exportBuffer;
        exportBuffer = null;
        if (resultCode != RESULT_OK || data == null || data.getData() == null) return;
        if (value == null) {
            Toast.makeText(this, "Повторите выдачу файла из карточки устройства.", Toast.LENGTH_LONG).show();
            return;
        }
        runTask(() -> {
            try (OutputStream out = getContentResolver().openOutputStream(data.getData(), "wt")) {
                if (out == null) throw new java.io.IOException("Не удалось открыть выбранный файл.");
                out.write(value);
            }
            return new JSONObject();
        }, ignored -> Toast.makeText(this, "Файл сохранён", Toast.LENGTH_SHORT).show());
    }

    @Override public void onBackPressed() {
        if (profileId != null) open("devices");
        else if (!tab.equals("overview")) open("overview");
        else super.onBackPressed();
    }

    @Override protected void onDestroy() { executor.shutdown(); super.onDestroy(); }

    private void confirm(String title, String detail, Runnable effect) {
        new AlertDialog.Builder(this).setTitle(title).setMessage(detail).setNegativeButton("Отмена", null)
                .setPositiveButton("Подтвердить", (d, w) -> effect.run()).show();
    }

    private void bottom(String title, String screen) {
        boolean selected = tab.equals(screen);
        int tone = selected ? INK : MUTED;
        LinearLayout control = column();
        control.setGravity(Gravity.CENTER);
        control.setMinimumHeight(dp(52));
        control.setPadding(dp(3), dp(3), dp(3), dp(3));
        control.setBackground(ripple(selected ? CONTROL : BACKGROUND, 13));
        View glyph = new NavigationGlyph(screen, tone);
        glyph.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        control.addView(glyph, new LinearLayout.LayoutParams(dp(18), dp(18)));
        TextView caption = text(title, 11, tone, true);
        caption.setGravity(Gravity.CENTER);
        control.addView(caption);
        control.setSelected(selected);
        clickable(control, title, () -> open(screen));
        nav.addView(control, new LinearLayout.LayoutParams(0, -2, 1));
    }

    private final class NavigationGlyph extends View {
        private final String screen;
        private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path house = new Path();

        NavigationGlyph(String screen, int color) {
            super(MainActivity.this);
            this.screen = screen;
            stroke.setColor(color);
            stroke.setStyle(Paint.Style.STROKE);
            stroke.setStrokeWidth(1.35f);
            stroke.setStrokeCap(Paint.Cap.ROUND);
            stroke.setStrokeJoin(Paint.Join.ROUND);
            house.moveTo(2, 8);
            house.lineTo(9, 2);
            house.lineTo(16, 8);
            house.lineTo(14.5f, 8);
            house.lineTo(14.5f, 16);
            house.lineTo(3.5f, 16);
            house.lineTo(3.5f, 8);
            house.close();
        }

        @Override protected void onDraw(Canvas canvas) {
            canvas.save();
            canvas.scale(getWidth() / 18f, getHeight() / 18f);
            switch (screen) {
                case "overview":
                    canvas.drawPath(house, stroke);
                    break;
                case "devices":
                    canvas.drawRoundRect(4, 1.5f, 14, 16.5f, 1.7f, 1.7f, stroke);
                    canvas.drawLine(7.5f, 13.8f, 10.5f, 13.8f, stroke);
                    break;
                default:
                    canvas.drawCircle(7.5f, 7.5f, 5, stroke);
                    canvas.drawLine(11.2f, 11.2f, 16, 16, stroke);
                    break;
            }
            canvas.restore();
        }
    }

    private void heading(String title, String detail) {
        content.addView(text(title, 31, INK, true));
        content.addView(text(detail, 14, MUTED, false));
        gap(content, 16);
    }

    private void notice(String title, String summary, int fill, int tone) {
        LinearLayout box = panel(fill);
        box.addView(text(title, 16, tone, true));
        box.addView(text(summary, 14, tone, false));
        content.addView(box);
    }

    private LinearLayout metric(String value, String label) {
        LinearLayout box = column();
        box.setPadding(0, dp(5), dp(8), 0);
        box.addView(text(value, 23, INK, true));
        box.addView(text(label, 13, MUTED, false));
        return box;
    }

    private void dnsWarning() {
        LinearLayout warning = row();
        warning.setGravity(Gravity.CENTER_VERTICAL);
        warning.setPadding(dp(12), dp(8), dp(10), dp(8));
        warning.setMinimumHeight(dp(54));
        warning.setBackground(ripple(AMBER_BG, 12, AMBER_LINE));
        TextView mark = text("!", 14, AMBER, true);
        mark.setGravity(Gravity.CENTER);
        mark.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        mark.setBackground(outlined(AMBER_BG, 14, AMBER));
        warning.addView(mark, new LinearLayout.LayoutParams(dp(25), dp(25)));
        LinearLayout description = column();
        description.setPadding(dp(10), 0, dp(7), 0);
        description.addView(text("DNS требует внимания", 14, AMBER, true));
        description.addView(text("Проверьте ответы контрольных доменов", 12, AMBER, false));
        warning.addView(description, new LinearLayout.LayoutParams(0, -2, 1));
        warning.addView(text("›", 23, AMBER, false));
        clickable(warning, "DNS требует внимания. Открыть диагностику", () -> open("diagnostics"));
        content.addView(warning);
    }

    private void detail(LinearLayout parent, String key, String value) {
        detail(parent, key, value, INK);
    }

    private void detail(LinearLayout parent, String key, String value, int tone) {
        LinearLayout line = row();
        line.setGravity(Gravity.CENTER_VERTICAL);
        line.setPadding(0, dp(7), 0, dp(7));
        TextView label = text(key, 13, MUTED, false);
        label.setPadding(0, 0, dp(8), 0);
        line.addView(label, new LinearLayout.LayoutParams(0, -2, 1));
        TextView result = text(value, 14, tone, true);
        result.setGravity(Gravity.END);
        line.addView(result, new LinearLayout.LayoutParams(0, -2, 1));
        parent.addView(line);
        divider(parent);
    }

    private void actionRow(String label, int tone, Runnable action) {
        LinearLayout line = row();
        line.setPadding(0, dp(4), dp(3), dp(4));
        line.setGravity(Gravity.CENTER_VERTICAL);
        line.setMinimumHeight(dp(48));
        line.setBackground(ripple(BACKGROUND, 7));
        line.addView(text(label, 14, tone, false), new LinearLayout.LayoutParams(0, -2, 1));
        line.addView(text("›", 23, tone, false));
        clickable(line, label, action);
        content.addView(line);
        divider(content);
    }

    private LinearLayout panel(int fill) {
        LinearLayout result = column();
        GradientDrawable background = round(fill, 19);
        if (fill == SURFACE) background.setStroke(dp(1), LINE);
        result.setBackground(background);
        result.setPadding(dp(16), dp(15), dp(16), dp(16));
        return result;
    }

    private TextView button(String title, int tone, int fill, Runnable action) {
        TextView button = text(title, 15, tone, true);
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(12), dp(8), dp(12), dp(8));
        button.setMinHeight(dp(48));
        button.setBackground(ripple(fill, 12));
        clickable(button, title, action);
        return button;
    }

    private TextView primary(String title, Runnable action) {
        TextView button = button(title, BACKGROUND, PRIMARY, action);
        button.setBackground(ripple(PRIMARY, 30));
        return button;
    }

    private void clickable(View control, String label, Runnable action) {
        control.setFocusable(true);
        if (!(control instanceof TextView)) control.setContentDescription(label);
        control.setOnClickListener(view -> { if (!busy) action.run(); });
        control.setAccessibilityDelegate(new View.AccessibilityDelegate() {
            @Override public void onInitializeAccessibilityNodeInfo(View host, android.view.accessibility.AccessibilityNodeInfo info) {
                super.onInitializeAccessibilityNodeInfo(host, info);
                info.setClassName(android.widget.Button.class.getName());
            }
        });
    }

    private EditText field(String hint, String initial) {
        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setTextSize(16);
        field.setTextColor(INK);
        field.setHintTextColor(MUTED);
        field.setHint(hint);
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(64)});
        field.setText(initial);
        field.setPadding(dp(12), dp(9), dp(12), dp(9));
        field.setMinHeight(dp(48));
        field.setBackground(outlined(SURFACE, 10, LINE));
        return field;
    }

    private LinearLayout dialogFields(View... fields) {
        LinearLayout result = column();
        result.setPadding(dp(22), dp(10), dp(22), dp(8));
        for (View field : fields) { result.addView(field); gap(result, 8); }
        return result;
    }

    private boolean missing(EditText field) {
        if (!field.getText().toString().trim().isEmpty()) return false;
        field.setError("Заполните поле");
        field.requestFocus();
        return true;
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setTypeface(Typeface.create(bold ? "sans-serif-medium" : "sans-serif", Typeface.NORMAL));
        return view;
    }

    private LinearLayout column() { LinearLayout view = new LinearLayout(this); view.setOrientation(LinearLayout.VERTICAL); return view; }
    private LinearLayout row() { LinearLayout view = new LinearLayout(this); view.setOrientation(LinearLayout.HORIZONTAL); return view; }
    private void gap(LinearLayout parent, int size) { parent.addView(new View(this), new LinearLayout.LayoutParams(1, dp(size))); }
    private void divider(LinearLayout parent) {
        View line = new View(this);
        line.setBackgroundColor(LINE);
        parent.addView(line, new LinearLayout.LayoutParams(-1, dp(1)));
    }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private GradientDrawable round(int fill, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private GradientDrawable outlined(int fill, int radius, int stroke) {
        GradientDrawable shape = round(fill, radius);
        shape.setStroke(dp(1), stroke);
        return shape;
    }

    private RippleDrawable ripple(int fill, int radius) { return ripple(fill, radius, 0); }

    private RippleDrawable ripple(int fill, int radius, int border) {
        int touch = fill == PRIMARY ? 0x261b1d21 : 0x2fffffff;
        GradientDrawable surface = border == 0 ? round(fill, radius) : outlined(fill, radius, border);
        return new RippleDrawable(ColorStateList.valueOf(touch), surface, null);
    }

    private JSONObject status() { JSONObject value = snapshot.optJSONObject("status"); return value == null ? new JSONObject() : value; }

    private List<JSONObject> peers() {
        ArrayList<JSONObject> result = new ArrayList<>();
        JSONArray peers = snapshot.optJSONArray("profiles");
        if (peers != null) for (int i = 0; i < peers.length(); i++) {
            JSONObject peer = peers.optJSONObject(i);
            if (peer != null) result.add(peer);
        }
        return result;
    }

    private JSONObject find(String id) {
        for (JSONObject peer : peers()) if (id.equals(peer.optString("id"))) return peer;
        return null;
    }

    private boolean dnsOk(JSONObject s) {
        JSONObject dns = s.optJSONObject("dns");
        return dns != null && dns.length() == 3 && "NOERROR".equals(dns.optString("example.com"))
                && "NOERROR".equals(dns.optString("github.com")) && "NOERROR".equals(dns.optString("cloudflare.com"));
    }

    private int stateColor(JSONObject p) {
        return p.optString("state").equals("active") ? GREEN : p.optString("state").equals("paused") ? AMBER : RED;
    }

    private String stateLabel(JSONObject p) {
        switch (p.optString("state")) { case "active": return "Разрешён"; case "paused": return "На паузе"; default: return "Отозван"; }
    }

    private static String time(long seconds) { return DATE.format(Instant.ofEpochSecond(seconds).atZone(MOSCOW)) + " МСК"; }
    private static String shortTime(long seconds) {
        return DateTimeFormatter.ofPattern("HH:mm", Locale.ROOT).format(Instant.ofEpochSecond(seconds).atZone(MOSCOW)) + " МСК";
    }

    private static String lastSeen(long seconds) {
        if (seconds < 0) return "Нет данных";
        if (seconds < 60) return seconds + " сек назад";
        if (seconds < 3600) return (seconds / 60) + " мин назад";
        if (seconds < 86400) return (seconds / 3600) + " ч назад";
        return (seconds / 86400) + " дн назад";
    }
    private static String gb(long bytes) { return String.format(Locale.forLanguageTag("ru"), "%.2f ГБ", bytes / 1e9); }

    private static JSONObject json(Object... pairs) {
        JSONObject object = new JSONObject();
        try {
            for (int i = 0; i < pairs.length; i += 2) object.put((String) pairs[i], pairs[i + 1] == null ? JSONObject.NULL : pairs[i + 1]);
            return object;
        } catch (JSONException error) { throw new IllegalArgumentException(error); }
    }
}
