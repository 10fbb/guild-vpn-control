package ru.guildmanager.vpnadmin.upgradecheck;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.util.Base64;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import javax.crypto.Cipher;
import javax.crypto.SecretKey;

/** Emulator-only test. Exercises the installed app's Keystore without a network call. */
public final class UpgradeCheck extends Instrumentation {
    private static final String FIXTURE = "emulator-upgrade-fixture-with-no-server-access";
    private String phase;
    private String expectedVersion;
    private boolean checkSecondary;

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        phase = arguments.getString("phase");
        expectedVersion = arguments.getString("version", "seed".equals(phase) ? "0.2.0" : "0.3.0");
        checkSecondary = "true".equals(arguments.getString("check_secondary"));
        start();
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            Context target = getTargetContext();
            SharedPreferences prefs = target.getSharedPreferences("vpn", Context.MODE_PRIVATE);
            Class<?> clientType = target.getClassLoader().loadClass("ru.guildmanager.vpnadmin.VpnClient");
            Constructor<?> constructor = clientType.getDeclaredConstructor(Context.class);
            constructor.setAccessible(true);
            Field session = clientType.getDeclaredField("session");
            session.setAccessible(true);
            String version = target.getPackageManager().getPackageInfo(target.getPackageName(), 0).versionName;
            if ("seed".equals(phase)) {
                if (!expectedVersion.equals(version) || prefs.contains("session")) {
                    throw new IllegalStateException("Expected unpaired baseline " + expectedVersion);
                }
                Method storageKey = clientType.getDeclaredMethod("storageKey");
                storageKey.setAccessible(true);
                SecretKey key = (SecretKey) storageKey.invoke(null);
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.ENCRYPT_MODE, key);
                String iv = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP);
                String body = Base64.encodeToString(cipher.doFinal(FIXTURE.getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP);
                if (!prefs.edit().putString("session", iv + "." + body).commit()
                        || !FIXTURE.equals(session.get(constructor.newInstance(target)))) {
                    throw new IllegalStateException("Baseline could not decrypt fixture");
                }
                result.putString("stream", "PASS: " + version + " stored and decrypted the emulator fixture\n");
            } else if ("verify".equals(phase)) {
                Object restored = constructor.newInstance(target);
                if (!expectedVersion.equals(version) || !FIXTURE.equals(session.get(restored))) {
                    throw new IllegalStateException(expectedVersion + " did not retain the encrypted session");
                }
                if (checkSecondary) {
                    Class<?> serverType = target.getClassLoader().loadClass("ru.guildmanager.vpnadmin.VpnClient$Server");
                    Field secondServer = serverType.getField("AMSTERDAM_2");
                    secondServer.setAccessible(true);
                    Object secondary = secondServer.get(null);
                    Method request = clientType.getDeclaredMethod("state", serverType);
                    request.setAccessible(true);
                    try {
                        request.invoke(restored, secondary);
                        throw new IllegalStateException("Amsterdam 2 accepted the synthetic session");
                    } catch (InvocationTargetException rejected) {
                        if (!"Амстердам 1 не подтвердил привязку телефона.".equals(rejected.getCause().getMessage())
                                || !FIXTURE.equals(session.get(restored)) || !prefs.contains("session")) {
                            throw new IllegalStateException("Amsterdam 2 did not reject safely", rejected.getCause());
                        }
                    }
                }
                prefs.edit().remove("session").commit();
                result.putString("stream", "PASS: " + version + " decrypted the existing session after in-place upgrade\n"
                        + (checkSecondary ? "PASS: Amsterdam 2 returned 401 through HTTPS and did not clear the session\n" : ""));
            } else {
                throw new IllegalArgumentException("Expected seed or verify");
            }
            finish(Activity.RESULT_OK, result);
        } catch (Exception failure) {
            result.putString("stream", "FAIL: " + failure + "\n");
            finish(Activity.RESULT_CANCELED, result);
        }
    }
}
