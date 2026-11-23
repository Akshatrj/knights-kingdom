package ai.junkyard.edge;

import android.app.*;
import android.content.Intent;
import android.os.IBinder;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.security.SecureRandom;

public final class InferenceService extends Service {
    static final String CHANNEL = "inference";
    static final int PORT = 8081;
    static volatile String status = "Stopped";
    private volatile boolean stopping;
    private Process child;
    private Thread worker;

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (worker != null || intent == null) return START_NOT_STICKY;
        NotificationManager notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(
                CHANNEL, "On-device inference", NotificationManager.IMPORTANCE_LOW));
        startForeground(1, new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle("Junkyard Edge AI").setContentText("On-device server").build());
        String profile = intent.getStringExtra("profile");
        String host = intent.getBooleanExtra("lan", false) ? "0.0.0.0" : "127.0.0.1";
        status = "Validating model";
        worker = new Thread(() -> runBackend(profile, host), "junkyard-inference");
        worker.start();
        return START_NOT_STICKY;
    }

    private void runBackend(String profile, String host) {
        try {
            File binary = new File(getApplicationInfo().nativeLibraryDir, "libjunkyard_llama.so");
            if (!binary.canExecute()) {
                status = "Native llama-server unavailable in this build";
                return;
            }
            JSONObject info = ModelFile.catalogue(this).getJSONObject(profile);
            ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
            getSystemService(ActivityManager.class).getMemoryInfo(memory);
            if (memory.availMem / (1024 * 1024) < info.getLong("min_available_mb")) {
                status = "Available RAM is below this profile’s estimate";
                return;
            }
            File model = ModelFile.path(this, info);
            try (InputStream input = new FileInputStream(model)) {
                ModelFile.verify(input, info, null, null);
            }
            File key = new File(getFilesDir(), "api-key");
            if (!key.isFile()) {
                byte[] random = new byte[32];
                new SecureRandom().nextBytes(random);
                try (FileOutputStream stream = openFileOutput("api-key", MODE_PRIVATE)) {
                    stream.write((ModelFile.hex(random) + "\n").getBytes(java.nio.charset.StandardCharsets.US_ASCII));
                }
            }
            synchronized (this) {
                if (stopping) return;
                child = launch(binary, model, key, info, "127.0.0.1");
            }
            if (!awaitHealth() || !checkAuth(key)) {
                if (!stopping) status = "Server did not pass authenticated startup";
                return;
            }
            if (!host.equals("127.0.0.1")) {
                child.destroy();
                if (!child.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)) {
                    status = "Could not stop loopback server";
                    return;
                }
                synchronized (this) {
                    if (stopping) return;
                    child = launch(binary, model, key, info, host);
                }
                if (!awaitHealth() || !checkAuth(key)) {
                    if (!stopping) status = "LAN server verification failed";
                    return;
                }
            }
            if (stopping) return;
            status = host.equals("127.0.0.1") ? "Ready on loopback" : "Ready on private Wi-Fi";
            child.waitFor();
            if (!stopping) status = "Native server exited or did not become ready";
        } catch (Exception error) {
            if (!stopping) status = "Could not verify or start the native server";
        } finally {
            stopSelf();
        }
    }

    private Process launch(File binary, File model, File key, JSONObject info, String host)
            throws Exception {
        try (ServerSocket check = new ServerSocket()) {
            check.setReuseAddress(true);
            check.bind(new InetSocketAddress(host, PORT));
        }
        return new ProcessBuilder(binary.getAbsolutePath(), "--model", model.getAbsolutePath(),
                "--host", host, "--port", String.valueOf(PORT), "--threads", "4",
                "--ctx-size", Integer.toString(info.getInt("recommended_context")),
                "--n-gpu-layers", "0", "--api-key-file", key.getAbsolutePath(),
                "--log-disable", "--no-webui")
                .redirectError(new File("/dev/null")).redirectOutput(new File("/dev/null")).start();
    }

    private boolean awaitHealth() throws InterruptedException {
        for (int attempt = 0; attempt < 180 && !stopping && child.isAlive(); attempt++) {
            if (healthy()) return child.isAlive();
            Thread.sleep(1000);
        }
        return false;
    }

    private boolean checkAuth(File key) throws IOException {
        try (InputStream input = new FileInputStream(key)) {
            String secret = new String(ModelFile.readSmall(input),
                    java.nio.charset.StandardCharsets.US_ASCII).trim();
            return probe(null) == 401 && probe("incorrect-key") == 401 && probe(secret) == 200;
        }
    }

    private int probe(String key) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(
                "http://127.0.0.1:" + PORT + "/v1/chat/completions").openConnection();
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(2000);
            connection.setReadTimeout(120000);
            connection.setRequestMethod("POST");
            connection.setRequestProperty("Content-Type", "application/json");
            if (key != null) connection.setRequestProperty("Authorization", "Bearer " + key);
            connection.setDoOutput(true);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(("{\"messages\":[{\"role\":\"user\",\"content\":\"Hi\"}],"
                        + "\"max_tokens\":1}").getBytes(java.nio.charset.StandardCharsets.UTF_8));
            }
            return connection.getResponseCode();
        } finally {
            connection.disconnect();
        }
    }

    private boolean healthy() {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL("http://127.0.0.1:" + PORT + "/health").openConnection();
            connection.setConnectTimeout(400);
            connection.setReadTimeout(400);
            return connection.getResponseCode() == 200;
        } catch (IOException error) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    @Override public synchronized void onDestroy() {
        stopping = true;
        if (child != null) child.destroyForcibly();
        if (worker != null) worker.interrupt();
        if (status.startsWith("Ready") || status.equals("Validating model")) status = "Stopped";
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
