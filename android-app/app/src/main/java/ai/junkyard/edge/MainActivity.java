package ai.junkyard.edge;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.AlertDialog;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.widget.*;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.util.*;

public final class MainActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private LinearLayout content;
    private TextView status;
    private TextView modelStatus;
    private Spinner models;
    private CheckBox lan;
    private volatile boolean transferring;
    private String importing;
    private JSONObject catalogue;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (state != null) importing = state.getString("importing");
        ScrollView scroll = new ScrollView(this);
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(32, 28, 32, 28);
        scroll.addView(content);
        setContentView(scroll);
        text("Junkyard Edge AI", 27);
        text("Device check", 21);
        boolean arm = Arrays.asList(Build.SUPPORTED_ABIS).contains("arm64-v8a");
        text(Build.MODEL + " · Android " + Build.VERSION.RELEASE + " · "
                + (arm ? "ARM64" : "ARM64 runtime unavailable"), 16);
        text("AI models", 21);
        try {
            catalogue = ModelFile.catalogue(this);
            models = new Spinner(this);
            List<String> profiles = new ArrayList<>();
            catalogue.keys().forEachRemaining(profiles::add);
            models.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, profiles));
            models.setSelection(profiles.indexOf("qwen3-1.7b"));
            content.addView(models);
        } catch (Exception error) {
            text("Model catalogue unavailable", 16);
            return;
        }
        modelStatus = text("Select a model. Files are verified against the project manifest.", 16);
        button("Import GGUF", () -> {
            if (transferring) return;
            importing = profile();
            Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            intent.setType("*/*");
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            startActivityForResult(intent, 1);
        });
        button("Download selected GGUF", () -> {
            if (transferring) return;
            String selected = profile();
            new AlertDialog.Builder(this).setTitle("Download " + selected)
                    .setMessage("Downloads the selected model over HTTPS. Use trusted Wi-Fi.")
                    .setNegativeButton("Cancel", null)
                    .setPositiveButton("Download", (d, w) -> transfer(selected, null)).show();
        });
        text("AI server", 21);
        lan = new CheckBox(this);
        lan.setText("Listen on trusted Wi-Fi (authenticated HTTP)");
        content.addView(lan);
        button("Start AI Server", () -> {
            if (!arm || transferring) return;
            Intent intent = new Intent(this, InferenceService.class);
            intent.putExtra("profile", profile());
            intent.putExtra("lan", lan.isChecked());
            startForegroundService(intent);
        });
        button("Stop Server", () -> stopService(new Intent(this, InferenceService.class)));
        button("View API key", () -> {
            try (InputStream input = openFileInput("api-key")) {
                String key = new String(ModelFile.readSmall(input), java.nio.charset.StandardCharsets.US_ASCII);
                new AlertDialog.Builder(this).setTitle("Pairing key")
                        .setMessage(key.trim()).setPositiveButton("Done", null).show();
            } catch (IOException error) {
                Toast.makeText(this, "Key not generated yet", Toast.LENGTH_SHORT).show();
            }
        });
        text("Monitoring", 21);
        status = text("", 16);
        refresh.run();
    }

    private String profile() { return (String) models.getSelectedItem(); }

    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
            getSystemService(ActivityManager.class).getMemoryInfo(memory);
            long mib = 1024 * 1024;
            status.setText(InferenceService.status + "\n"
                    + memory.availMem / mib + " MiB available RAM · "
                    + getFilesDir().getUsableSpace() / mib + " MiB free storage\n"
                    + "API: " + address() + "\nGeneration speed and receipt sync pending validation.");
            handler.postDelayed(this, 1500);
        }
    };

    private String address() {
        if (InferenceService.status.equals("Ready on loopback")) return "http://127.0.0.1:8081";
        if (!InferenceService.status.equals("Ready on private Wi-Fi")) return "Unavailable";
        try {
            for (NetworkInterface network : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                for (InetAddress address : Collections.list(network.getInetAddresses())) {
                    if (address instanceof Inet4Address && address.isSiteLocalAddress()) {
                        return "http://" + address.getHostAddress() + ":8081";
                    }
                }
            }
        } catch (SocketException ignored) { }
        return "Check Android Wi-Fi settings";
    }

    private TextView text(String value, int size) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        view.setText(value);
        view.setPadding(0, 12, 0, 12);
        content.addView(view);
        return view;
    }

    private void button(String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setOnClickListener(view -> action.run());
        content.addView(button);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == 1 && result == RESULT_OK && data != null && data.getData() != null) {
            transfer(importing, data.getData());
        }
    }

    private void transfer(String selected, android.net.Uri uri) {
        transferring = true;
        modelStatus.setText("Verifying selected model…");
        new Thread(() -> {
            try {
                JSONObject info = catalogue.getJSONObject(selected);
                URLConnection connection = uri == null ? ModelFile.url(info).openConnection() : null;
                if (connection != null) {
                    connection.setConnectTimeout(15000);
                    connection.setReadTimeout(60000);
                }
                try (InputStream input = connection == null ? getContentResolver().openInputStream(uri)
                                                            : connection.getInputStream()) {
                    if (input == null) throw new IOException("Cannot open selected file");
                    int[] last = {-1};
                    ModelFile.importFile(input, ModelFile.path(this, info), info, (bytes, total) -> {
                        int percent = (int) (bytes * 100 / total);
                        if (percent != last[0]) {
                            last[0] = percent;
                            runOnUiThread(() -> modelStatus.setText("Verifying " + percent + "%"));
                        }
                    });
                }
                runOnUiThread(() -> modelStatus.setText(selected + " verified"));
            } catch (Exception error) {
                runOnUiThread(() -> modelStatus.setText("Import failed. Check profile, disk or network."));
            } finally { transferring = false; }
        }, "junkyard-model-import").start();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putString("importing", importing);
    }

    @Override protected void onDestroy() {
        handler.removeCallbacks(refresh);
        super.onDestroy();
    }
}
