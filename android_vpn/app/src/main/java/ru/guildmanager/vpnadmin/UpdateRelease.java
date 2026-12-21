package ru.guildmanager.vpnadmin;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import java.util.regex.Pattern;

import javax.net.ssl.HttpsURLConnection;

final class UpdateRelease {
    private static final String REPOSITORY = "10fbb/guild-vpn-control";
    private static final String API = "https://api.github.com/repos/" + REPOSITORY + "/releases/latest";
    private static final String DOWNLOAD = "https://github.com/" + REPOSITORY + "/releases/download/";
    private static final Pattern VERSION = Pattern.compile("(?:0|[1-9][0-9]{0,8})(?:\\.(?:0|[1-9][0-9]{0,8})){2}");
    private static final long MAX_METADATA = 128 * 1024;
    private static final long MAX_APK = 20 * 1024 * 1024;
    private static final long TIME_LIMIT_MS = 60_000;
    private static final Set<String> DOWNLOAD_HOSTS = new HashSet<>(Arrays.asList(
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"));

    final String version;
    private final URL source;
    private final long size;
    private final byte[] digest;

    private UpdateRelease(String version, URL source, long size, byte[] digest) {
        this.version = version;
        this.source = source;
        this.size = size;
        this.digest = digest;
    }

    static UpdateRelease check(Context context) throws Exception {
        PackageInfo installed = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
        HttpsURLConnection http = connection(new URL(API), "application/vnd.github+json");
        try {
            if (http.getResponseCode() != 200) throw new IOException("GitHub не ответил на запрос об обновлении.");
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            try (InputStream input = http.getInputStream()) {
                copy(input, buffer, MAX_METADATA);
            }
            return parse(new JSONObject(new String(buffer.toByteArray(), StandardCharsets.UTF_8)), installed.versionName);
        } catch (JSONException invalid) {
            throw new IOException("Не удалось прочитать данные о релизе.", invalid);
        } finally {
            http.disconnect();
        }
    }

    private static UpdateRelease parse(JSONObject release, String installed) throws Exception {
        String tag = release.optString("tag_name");
        if (release.optBoolean("draft") || release.optBoolean("prerelease") || !tag.startsWith("v")) return null;
        String version = tag.substring(1);
        if (!VERSION.matcher(version).matches() || compareVersions(version, installed) <= 0) return null;

        String filename = "Guild-VPN-Control-" + version + ".apk";
        URL source = new URL(DOWNLOAD + tag + "/" + filename);
        JSONArray assets = release.getJSONArray("assets");
        for (int i = 0; i < assets.length(); i++) {
            JSONObject asset = assets.getJSONObject(i);
            if (!filename.equals(asset.optString("name"))) continue;

            long size = asset.optLong("size", -1);
            String digest = asset.optString("digest");
            if (!"uploaded".equals(asset.optString("state")) || !source.toExternalForm().equals(asset.optString("browser_download_url"))
                    || size <= 0 || size > MAX_APK || !digest.matches("sha256:[0-9a-f]{64}")) {
                throw new IOException("Релиз не содержит проверенного APK.");
            }
            byte[] fingerprint = new byte[32];
            for (int index = 0; index < fingerprint.length; index++) {
                int start = 7 + index * 2;
                fingerprint[index] = (byte) Integer.parseInt(digest.substring(start, start + 2), 16);
            }
            return new UpdateRelease(version, source, size, fingerprint);
        }
        throw new IOException("Релиз не содержит APK приложения.");
    }

    private static int compareVersions(String first, String second) throws IOException {
        if (second == null || !VERSION.matcher(second).matches()) {
            throw new IOException("Не удалось определить установленную версию.");
        }
        String[] left = first.split("\\."), right = second.split("\\.");
        for (int i = 0; i < left.length; i++) {
            int order = Integer.compare(Integer.parseInt(left[i]), Integer.parseInt(right[i]));
            if (order != 0) return order;
        }
        return 0;
    }

    static File apkFile(Context context) {
        return new File(context.getCacheDir(), "guild-vpn-update.apk");
    }

    File download(Context context) throws Exception {
        File candidate = File.createTempFile("guild-vpn-update-", ".apk", context.getCacheDir());
        try {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            HttpsURLConnection http = apkConnection();
            try (InputStream input = new DigestInputStream(http.getInputStream(), hash);
                 OutputStream output = new FileOutputStream(candidate)) {
                if (copy(input, output, size) != size || !MessageDigest.isEqual(digest, hash.digest())) {
                    throw new IOException("Контрольная сумма APK не совпала.");
                }
            } finally {
                http.disconnect();
            }

            verifyPackage(context, candidate);
            File apk = apkFile(context);
            Files.move(candidate.toPath(), apk.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            return apk;
        } finally {
            Files.deleteIfExists(candidate.toPath());
        }
    }

    private HttpsURLConnection apkConnection() throws IOException {
        URL url = source;
        for (int redirects = 0; redirects < 4; redirects++) {
            if (!"https".equals(url.getProtocol()) || !DOWNLOAD_HOSTS.contains(url.getHost())
                    || url.getUserInfo() != null || (url.getPort() != -1 && url.getPort() != 443)) break;

            HttpsURLConnection http = connection(url, "application/octet-stream");
            boolean ready = false;
            try {
                int status = http.getResponseCode();
                if (status == 200) {
                    long length = http.getContentLengthLong();
                    if (length != -1 && length != size) throw new IOException("Размер APK не совпал с данными релиза.");
                    ready = true;
                    return http;
                }
                String redirect = http.getHeaderField("Location");
                if (status < 300 || status >= 400 || redirect == null) break;
                url = new URL(url, redirect);
            } finally {
                if (!ready) http.disconnect();
            }
        }
        throw new IOException("Не удалось скачать APK с GitHub.");
    }

    private static HttpsURLConnection connection(URL url, String accept) throws IOException {
        HttpsURLConnection http = (HttpsURLConnection) url.openConnection();
        http.setInstanceFollowRedirects(false);
        http.setUseCaches(false);
        http.setConnectTimeout(7000);
        http.setReadTimeout(10000);
        http.setRequestProperty("Accept", accept);
        http.setRequestProperty("Accept-Encoding", "identity");
        http.setRequestProperty("User-Agent", "Guild-VPN-Control");
        return http;
    }

    private static long copy(InputStream input, OutputStream output, long limit) throws IOException {
        byte[] chunk = new byte[8192];
        long total = 0;
        long started = SystemClock.elapsedRealtime();
        int count;
        while ((count = input.read(chunk)) != -1) {
            if (Thread.currentThread().isInterrupted() || SystemClock.elapsedRealtime() - started > TIME_LIMIT_MS) {
                throw new IOException("Время загрузки истекло.");
            }
            total += count;
            if (total > limit) throw new IOException("Размер ответа превышает допустимый.");
            output.write(chunk, 0, count);
        }
        return total;
    }

    @SuppressWarnings("deprecation")
    private void verifyPackage(Context context, File candidate) throws Exception {
        PackageManager manager = context.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo installed = manager.getPackageInfo(context.getPackageName(), flags);
        PackageInfo archive = manager.getPackageArchiveInfo(candidate.getAbsolutePath(), flags);
        if (archive == null || !installed.packageName.equals(archive.packageName) || !version.equals(archive.versionName)
                || versionCode(archive) <= versionCode(installed) || compareVersions(version, installed.versionName) <= 0) {
            throw new IOException("APK не соответствует версии Guild VPN Control.");
        }
        Set<Signature> expected = signers(installed);
        if (expected.isEmpty() || !expected.equals(signers(archive))) {
            throw new IOException("Подпись APK не совпадает с установленным приложением.");
        }
    }

    @SuppressWarnings("deprecation")
    private static long versionCode(PackageInfo info) {
        return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
    }

    @SuppressWarnings("deprecation")
    private static Set<Signature> signers(PackageInfo info) {
        Signature[] values = Build.VERSION.SDK_INT >= 28
                ? (info.signingInfo == null ? null : info.signingInfo.getApkContentsSigners()) : info.signatures;
        return values == null ? java.util.Collections.emptySet() : new HashSet<>(Arrays.asList(values));
    }
}
