package ru.guildmanager.vpnadmin;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.SecureRandom;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.net.ssl.HttpsURLConnection;

final class VpnClient {
    enum Server {
        AMSTERDAM_1("Амстердам 1", "https://guildmanager.ru/vpn-admin-api/v1/"),
        AMSTERDAM_2("Амстердам 2", "https://185.206.249.192/vpn-admin-api/v1/");

        final String label;
        final String api;

        Server(String label, String api) {
            this.label = label;
            this.api = api;
        }
    }

    private static final String KEY = "guildvpn-phone-session";
    private static final String SECONDARY_KEY = "guildvpn-amsterdam2-session";
    private static final String SECONDARY_TOKEN = "amsterdam2_credential";
    private static final String SECONDARY_READY = "amsterdam2_activated";
    private final SharedPreferences preferences;
    private final DemoVpn[] demos = {new DemoVpn(), new DemoVpn()};
    private String session;
    private String secondary;
    private boolean secondaryReady;

    VpnClient(Context context) {
        preferences = context.getSharedPreferences("vpn", Context.MODE_PRIVATE);
        try {
            String saved = preferences.getString("session", "");
            if (!saved.isEmpty()) {
                String[] parts = saved.split("\\.", 2);
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.DECRYPT_MODE, storageKey(), new GCMParameterSpec(128, decode(parts[0])));
                session = new String(cipher.doFinal(decode(parts[1])), StandardCharsets.UTF_8);
            }
        } catch (Exception unreadable) {
            forget();
        }
        try {
            String saved = preferences.getString(SECONDARY_TOKEN, "");
            if (!saved.isEmpty()) {
                String[] parts = saved.split("\\.", 2);
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.DECRYPT_MODE, storageKey(SECONDARY_KEY), new GCMParameterSpec(128, decode(parts[0])));
                secondary = new String(cipher.doFinal(decode(parts[1])), StandardCharsets.UTF_8);
                secondaryReady = preferences.getBoolean(SECONDARY_READY, false);
            }
        } catch (Exception unreadable) { forgetSecondary(); }
    }

    boolean paired(Server server) { return session != null || (server == Server.AMSTERDAM_2 && secondary != null); }
    boolean independent() { return secondaryReady; }

    private String secondaryCandidate() throws Exception {
        if (secondary != null) return secondary;
        byte[] random = new byte[32];
        new SecureRandom().nextBytes(random);
        String candidate = Base64.encodeToString(random, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, storageKey(SECONDARY_KEY));
        String sealed = encode(cipher.getIV()) + "." + encode(cipher.doFinal(candidate.getBytes(StandardCharsets.UTF_8)));
        if (!preferences.edit().putString(SECONDARY_TOKEN, sealed).putBoolean(SECONDARY_READY, false).commit()) {
            throw new IOException("Не удалось сохранить отдельную привязку Амстердама 2.");
        }
        secondary = candidate;
        return candidate;
    }

    private void markSecondaryReady() {
        secondaryReady = true;
        preferences.edit().putBoolean(SECONDARY_READY, true).apply();
    }

    private void forgetSecondary() {
        secondary = null;
        secondaryReady = false;
        preferences.edit().remove(SECONDARY_TOKEN).remove(SECONDARY_READY).apply();
    }

    void pairSecondary(String code) throws Exception {
        request(Server.AMSTERDAM_2, "local-pair", new JSONObject().put("code", code)
                .put("candidate", secondaryCandidate()), null);
        markSecondaryReady();
    }

    void disconnectSecondary() throws Exception {
        secondaryRequest("disconnect", new JSONObject());
        forgetSecondary();
    }

    void pair(String code) throws Exception {
        JSONObject data = request(Server.AMSTERDAM_1, "pair", new JSONObject().put("code", code), null);
        String issued = data.getString("token");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, storageKey());
        String sealed = encode(cipher.getIV()) + "." + encode(cipher.doFinal(issued.getBytes(StandardCharsets.UTF_8)));
        if (!preferences.edit().putString("session", sealed).commit()) {
            request(Server.AMSTERDAM_1, "disconnect", new JSONObject(), issued);
            throw new IOException("Не удалось сохранить привязку на телефоне.");
        }
        session = issued;
    }

    void disconnect() throws Exception {
        request(Server.AMSTERDAM_1, "disconnect", new JSONObject(), session);
        forget();
    }

    private void forget() {
        session = null;
        preferences.edit().remove("session").apply();
    }

    JSONObject state(Server server) throws Exception {
        if (!paired(server)) return demos[server.ordinal()].state();
        if (server == Server.AMSTERDAM_2) {
            if (secondaryReady) return secondaryRequest("state", null);
            if (secondary != null) {
                try {
                    JSONObject recovered = request(server, "local-state", null, secondary);
                    markSecondaryReady();
                    return recovered;
                } catch (ApiError refused) {
                    if (refused.status != 401) throw refused;
                }
            }
            if (session == null) throw new IOException("Введите отдельный код Амстердама 2 в разделе «Доступ».");
            request(server, "local-enroll", new JSONObject().put("candidate", secondaryCandidate()), session);
            markSecondaryReady();
            return secondaryRequest("state", null);
        }
        return request(server, "state", null, session);
    }

    JSONObject action(Server server, String type, JSONObject data) throws Exception {
        if (!paired(server)) return demos[server.ordinal()].action(type, data);
        data.put("operation", UUID.randomUUID().toString());
        if (server == Server.AMSTERDAM_2) return secondaryRequest(type, data);
        return request(server, type, data, session);
    }

    private JSONObject secondaryRequest(String type, JSONObject data) throws Exception {
        if (!secondaryReady) throw new IOException("Сначала активируйте доступ к Амстердаму 2.");
        try { return request(Server.AMSTERDAM_2, "local-" + type, data, secondary); }
        catch (ApiError refused) {
            if (refused.status == 401) forgetSecondary();
            throw refused;
        }
    }

    private static final class ApiError extends IOException {
        final int status;
        ApiError(int status, String message) { super(message); this.status = status; }
    }

    private JSONObject request(Server server, String path, JSONObject body, String credential) throws Exception {
        URL url = new URL(server.api + path);
        HttpsURLConnection http = (HttpsURLConnection) url.openConnection();
        try {
            http.setInstanceFollowRedirects(false);
            http.setUseCaches(false);
            http.setConnectTimeout(7000);
            http.setReadTimeout(30000);
            http.setRequestProperty("Accept", "application/json");
            if (credential != null) http.setRequestProperty("Authorization", "Bearer " + credential);
            if (body != null) {
                byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
                http.setRequestMethod("POST");
                http.setDoOutput(true);
                http.setFixedLengthStreamingMode(bytes.length);
                http.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = http.getOutputStream()) { out.write(bytes); }
            }
            int status = http.getResponseCode();
            if (server == Server.AMSTERDAM_1 && status == 401 && credential != null && credential.equals(session)) {
                forget();
                throw new IOException("Привязка телефона истекла или была отозвана.");
            }
            InputStream raw = status < 400 ? http.getInputStream() : http.getErrorStream();
            if (raw == null || !String.valueOf(http.getContentType()).startsWith("application/json")) {
                if (raw != null) raw.close();
                throw new IOException("Сервис управления недоступен. Проверьте подключение и повторите попытку.");
            }
            byte[] data;
            try (InputStream stream = raw; ByteArrayOutputStream buffer = new ByteArrayOutputStream()) {
                byte[] chunk = new byte[4096];
                int count;
                while ((count = stream.read(chunk)) != -1) {
                    if (buffer.size() + count > 524288) throw new IOException("Ответ сервера слишком большой.");
                    buffer.write(chunk, 0, count);
                }
                data = buffer.toByteArray();
            }
            JSONObject reply = new JSONObject(new String(data, StandardCharsets.UTF_8));
            if (status != 200 || !reply.optBoolean("ok")) throw new ApiError(status, reply.optString("error", "Сервер отклонил запрос."));
            return reply.getJSONObject("result");
        } finally {
            http.disconnect();
        }
    }

    private static SecretKey storageKey() throws Exception {
        return storageKey(KEY);
    }

    private static SecretKey storageKey(String alias) throws Exception {
        KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        SecretKey existing = (SecretKey) keys.getKey(alias, null);
        if (existing != null) return existing;
        KeyGenerator generated = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generated.init(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return generated.generateKey();
    }

    private static byte[] decode(String value) { return Base64.decode(value, Base64.NO_WRAP); }
    private static String encode(byte[] value) { return Base64.encodeToString(value, Base64.NO_WRAP); }
}

final class DemoVpn {
    private final JSONArray profiles = new JSONArray();
    private final JSONArray history = new JSONArray();
    private final JSONObject notices = new JSONObject();

    DemoVpn() {
        try {
            profiles.put(peer("phone", "Телефон", "Александр", "active", 80, 2380000000L, 34100000000L, false));
            profiles.put(peer("laptop", "Рабочий ноутбук", "Александр", "active", 210, 840000000L, 13800000000L, false));
            profiles.put(peer("tablet", "Планшет", "Мария", "paused", -1, 0, 0, false));
            for (int i = 4; i <= 12; i++) {
                profiles.put(peer("demo-" + i, String.format(java.util.Locale.ROOT, "Профиль %02d", i),
                        "Не назначен", "active", i * 1200, i * 53000000L, i * 132000000L, false));
            }
            notices.put("dns", true).put("service", true).put("expiry", true);
        } catch (Exception error) { throw new IllegalStateException(error); }
    }

    JSONObject state() throws Exception {
        int active = 0;
        int recent = 0;
        for (int i = 0; i < profiles.length(); i++) {
            JSONObject item = profiles.getJSONObject(i);
            if (item.getString("state").equals("active")) {
                active++;
                int age = item.optInt("handshake_age", -1);
                if (age >= 0 && age < 300) recent++;
            }
        }
        JSONObject status = new JSONObject().put("service", "active").put("interface", "awg0")
                .put("active", active).put("recent", recent).put("disk_percent", 26).put("memory_available_mib", 984)
                .put("at", now()).put("external_test", "not_configured")
                .put("dns", new JSONObject().put("example.com", "NOERROR").put("github.com", "SERVFAIL").put("cloudflare.com", "NOERROR"));
        return new JSONObject(new JSONObject().put("status", status).put("profiles", profiles).put("history", history).put("notices", notices).toString());
    }

    JSONObject action(String kind, JSONObject data) throws Exception {
        String id = data.optString("id");
        if (kind.equals("create")) {
            id = UUID.randomUUID().toString();
            profiles.put(peer(id, data.getString("name"), data.getString("owner"), "active", -1, 0, 0, true)
                    .put("expires", data.opt("expires")));
            record("Добавлено устройство «" + data.getString("name") + "»");
        } else if (kind.equals("change")) {
            JSONObject item = profile(id);
            String change = data.getString("kind");
            if (change.equals("name") || change.equals("owner") || change.equals("expires")) {
                item.put(change, data.opt("value"));
            } else {
                if (item.getString("state").equals("revoked")) throw new IOException("Доступ отозван. Создайте новый профиль.");
                if (change.equals("active") && item.optLong("expires", Long.MAX_VALUE) <= now()) throw new IOException("Сначала продлите доступ.");
                item.put("state", change);
            }
            record("Изменён профиль «" + item.getString("name") + "»");
        } else if (kind.equals("notices")) {
            notices.put(data.getString("key"), data.getBoolean("value"));
            record("Изменены уведомления");
        } else if (kind.equals("export")) {
            if (data.optString("format").equals("qr")) {
                // PNG for the same synthetic profile as the demo .conf below.
                String png = "iVBORw0KGgoAAAANSUhEUgAAAQgAAAEIAQMAAACZOPi8AAAABlBMVEUAAAD///+l2Z/d"
                        + "AAAAAnRSTlP//8i138cAAAAJcEhZcwAACxIAAAsSAdLdfvwAAADcSURBVGiB7dZRDsMwCANQ3//S"
                        + "nlow0GjdDmBSaYrI648F6cB/CytWrFjxLhCrCpgVR5Fn+aArruJKJ8PLfVd8xWybFdE40T/uQu6"
                        + "Rla/I1hnPy53sIWpF8aj5icwrf8gKzlXcihMc42YmxjRlXiezEnXVxo4aKWcBnWsD2AoooGwidG"
                        + "imYkxUfZvn646i0iLmYLkK3a8xXZmbp9DShyhTI01FJYTB6tBQVDSdFUj4ivGfrQYK/aKvgBqK"
                        + "fef4CmV0NxHoK+qgb1vQV+jGVfMwGshV/FwrVqxY8X19AGmGAVEAS9YZAAAAAElFTkSuQmCC";
                return new JSONObject().put("filename", "demo-vpn.png").put("png", png);
            }
            return new JSONObject().put("filename", "demo-vpn.conf").put("content", "# Demo VPN profile, no keys.\n");
        }
        return new JSONObject().put("id", id);
    }

    private static long now() { return System.currentTimeMillis() / 1000; }

    private static JSONObject peer(String id, String name, String owner, String state, int age, long rx, long tx, boolean client) throws Exception {
        return new JSONObject().put("id", id).put("name", name).put("owner", owner).put("state", state)
                .put("expires", JSONObject.NULL).put("handshake_age", age < 0 ? JSONObject.NULL : age)
                .put("rx", rx).put("tx", tx).put("has_client", client);
    }

    private JSONObject profile(String id) throws Exception {
        for (int i = 0; i < profiles.length(); i++) {
            JSONObject item = profiles.getJSONObject(i);
            if (item.getString("id").equals(id)) return item;
        }
        throw new IOException("Профиль не найден.");
    }

    private void record(String action) throws Exception { history.put(new JSONObject().put("action", action).put("at", "Только что")); }
}
