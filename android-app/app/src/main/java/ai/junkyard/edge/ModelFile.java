package ai.junkyard.edge;

import android.content.Context;
import android.util.AtomicFile;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.security.MessageDigest;

final class ModelFile {
    static JSONObject catalogue(Context context) throws Exception {
        try (InputStream input = context.getAssets().open("manifest.json")) {
            return new JSONObject(new String(readSmall(input), java.nio.charset.StandardCharsets.UTF_8))
                    .getJSONObject("models");
        }
    }

    static byte[] readSmall(InputStream input) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] buffer = new byte[4096];
        int bytes;
        while ((bytes = input.read(buffer)) != -1) {
            if (output.size() + bytes > 65536) throw new IOException("Metadata exceeds 64 KiB");
            output.write(buffer, 0, bytes);
        }
        return output.toByteArray();
    }

    static File path(Context context, JSONObject profile) throws Exception {
        return new File(context.getFilesDir(), profile.getString("filename"));
    }

    static URL url(JSONObject profile) throws Exception {
        return new URL("https://huggingface.co/" + profile.getString("repo") + "/resolve/"
                + profile.getString("revision") + "/" + profile.getString("filename"));
    }

    interface Progress { void update(long bytes, long expected); }

    static void importFile(InputStream input, File destination, JSONObject profile, Progress progress)
            throws Exception {
        long expected = profile.getLong("size");
        if (destination.getParentFile().getUsableSpace() < expected + 128L * 1024 * 1024)
            throw new IOException("Not enough storage for a verified import");
        AtomicFile atomic = new AtomicFile(destination);
        FileOutputStream output = atomic.startWrite();
        try {
            verify(input, profile, output, progress);
            atomic.finishWrite(output);
        } catch (Exception error) {
            atomic.failWrite(output);
            throw error;
        }
    }

    static void verify(InputStream input, JSONObject profile, FileOutputStream output, Progress progress)
            throws Exception {
        long expected = profile.getLong("size");
        long count = 0;
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        byte[] magic = new byte[4];
        for (int index = 0; index < magic.length; index++) {
            int value = input.read();
            if (value == -1) throw new IOException("Incomplete GGUF");
            magic[index] = (byte) value;
        }
        if (magic[0] != 'G' || magic[1] != 'G' || magic[2] != 'U' || magic[3] != 'F')
            throw new IOException("This file has no GGUF header");
        digest.update(magic);
        if (output != null) output.write(magic);
        count += magic.length;
        byte[] buffer = new byte[1024 * 1024];
        int read;
        while ((read = input.read(buffer)) != -1) {
            count += read;
            if (count > expected) throw new IOException("Model exceeds expected size");
            digest.update(buffer, 0, read);
            if (output != null) output.write(buffer, 0, read);
            if (progress != null) progress.update(count, expected);
        }
        if (count != expected || !hex(digest.digest()).equals(profile.getString("sha256")))
            throw new IOException("Model size or SHA256 does not match the selected profile");
    }

    static String hex(byte[] bytes) {
        StringBuilder result = new StringBuilder();
        for (byte value : bytes) result.append(String.format(java.util.Locale.ROOT, "%02x", value & 255));
        return result.toString();
    }
}
