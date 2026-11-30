package app.plateful;

import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * „Teilen“ und „Öffnen mit“ an Plateful: Text mit Link (MakerWorld, Printables …) geht an „Öffnen per Link“
 * der WebApp, Dateien (3MF, STL, OBJ, ZIP) lädt die App mit der Anmeldung der WebView in die Bibliothek hoch.
 */
final class Share {
    /** Geteilte Datei, schon in den Cache kopiert (die Leseerlaubnis für content:// gilt nicht ewig) */
    static final class Item {
        final File file;
        final String name;

        Item(File file, String name) {
            this.file = file;
            this.name = name;
        }
    }

    static final class Failed extends Exception {
        Failed(String message) {
            super(message);
        }
    }

    private Share() {
    }

    /** Geteilte bzw. geöffnete Dateien (SEND, SEND_MULTIPLE, VIEW mit content://) */
    @SuppressWarnings("deprecation")
    static List<Uri> uris(Intent intent) {
        List<Uri> out = new ArrayList<>();
        if (intent == null || intent.getAction() == null) return out;
        // Text mit Link: Viele Apps hängen dazu ein Vorschaubild an (EXTRA_STREAM/ClipData), das ist kein Modell
        String type = intent.getType() == null ? "" : intent.getType().toLowerCase(Locale.ROOT);
        if (Intent.ACTION_SEND.equals(intent.getAction()) && type.startsWith("text/") && text(intent) != null) return out;
        switch (intent.getAction()) {
            case Intent.ACTION_SEND: {
                Uri u = intent.getParcelableExtra(Intent.EXTRA_STREAM);
                if (u != null) out.add(u);
                break;
            }
            case Intent.ACTION_SEND_MULTIPLE: {
                List<Uri> list = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                if (list != null) for (Uri u : list) if (u != null) out.add(u);
                break;
            }
            case Intent.ACTION_VIEW:
                if (intent.getData() != null && "content".equals(intent.getData().getScheme())) out.add(intent.getData());
                break;
            default:
                break;
        }
        ClipData clip = intent.getClipData();
        if (out.isEmpty() && clip != null && !Intent.ACTION_VIEW.equals(intent.getAction())) {
            for (int k = 0; k < clip.getItemCount(); k++) {
                Uri u = clip.getItemAt(k).getUri();
                if (u != null) out.add(u);
            }
        }
        return out;
    }

    /** Geteilter Text (oft „Titel https://…“), sonst null */
    static String text(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return null;
        CharSequence t = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        if (t == null || t.toString().trim().isEmpty()) return null;
        return t.toString().trim();
    }

    /** Datei in den Cache kopieren; Name aus dem Anbieter, Endung notfalls aus dem MIME-Typ */
    static Item copy(Context c, Uri uri) throws IOException, Failed {
        String name = displayName(c, uri);
        String ext = ext(name);
        if (ext == null) {
            ext = extFor(c.getContentResolver().getType(uri));
            if (ext == null) throw new Failed("Dateityp wird nicht unterstützt: " + name);
            name = name + ext;
        }
        File dir = new File(c.getCacheDir(), "share");
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("mkdir " + dir);
        File f = new File(dir, System.nanoTime() + ext);
        try (InputStream in = c.getContentResolver().openInputStream(uri);
             OutputStream out = new FileOutputStream(f)) {
            if (in == null) throw new IOException("kein Inhalt");
            byte[] buf = new byte[1 << 16];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        } catch (IOException | SecurityException e) {
            f.delete();
            throw new IOException(name + ": " + e.getMessage(), e);
        }
        return new Item(f, name);
    }

    private static String displayName(Context c, Uri uri) {
        String name = null;
        try (Cursor cur = c.getContentResolver().query(uri, new String[] {OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cur != null && cur.moveToFirst() && !cur.isNull(0)) name = cur.getString(0);
        } catch (RuntimeException e) {
            // manche Anbieter kennen keine Spalten
        }
        if (name == null || name.trim().isEmpty()) name = uri.getLastPathSegment();
        if (name == null || name.trim().isEmpty()) name = "modell";
        name = name.substring(name.lastIndexOf('/') + 1).replace("\"", "").replace("\r", "").replace("\n", "").trim();
        return name.isEmpty() ? "modell" : name.length() > 200 ? name.substring(name.length() - 200) : name;
    }

    static String ext(String name) {
        String n = name.toLowerCase(Locale.ROOT);
        for (String e : new String[] {".3mf", ".stl", ".obj", ".zip"}) if (n.endsWith(e)) return e;
        return null;
    }

    private static String extFor(String mime) {
        if (mime == null) return null;
        switch (mime.toLowerCase(Locale.ROOT)) {
            case "model/3mf":
            case "application/vnd.ms-package.3dmanufacturing-3dmodel+xml":
                return ".3mf";
            case "model/stl":
            case "model/x.stl-binary":
            case "model/x.stl-ascii":
            case "application/sla":
            case "application/vnd.ms-pki.stl":
                return ".stl";
            case "model/obj":
                return ".obj";
            case "application/zip":
            case "application/x-zip-compressed":
                return ".zip";
            default:
                return null;
        }
    }

    /**
     * Hochladen wie die WebApp (POST /api/files, ZIP an /api/import/upload) mit ihren Cookies.
     * Ergebnis: Datei-ID; 0 bei einer ZIP mit mehreren Modellen (Auswahl geht nur in der WebApp).
     */
    static long upload(String base, String cookie, String agent, Item it) throws IOException, Failed {
        boolean zip = it.name.toLowerCase(Locale.ROOT).endsWith(".zip");
        HttpURLConnection con = (HttpURLConnection) new URL(base + (zip ? "api/import/upload" : "api/files")).openConnection();
        byte[] rnd = new byte[12];
        new SecureRandom().nextBytes(rnd);
        StringBuilder b = new StringBuilder("----plateful");
        for (byte x : rnd) b.append(String.format("%02x", x));
        String boundary = b.toString();
        byte[] head = ("--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" + it.name
                + "\"\r\nContent-Type: application/octet-stream\r\n\r\n").getBytes(StandardCharsets.UTF_8);
        byte[] tail = ("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8);
        try {
            con.setRequestMethod("POST");
            con.setConnectTimeout(15000);
            con.setReadTimeout(300000);
            con.setDoOutput(true);
            con.setFixedLengthStreamingMode(head.length + it.file.length() + tail.length);
            con.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + boundary);
            con.setRequestProperty("X-Plateful", "1");
            con.setRequestProperty("User-Agent", agent);
            if (cookie != null) con.setRequestProperty("Cookie", cookie);
            try (OutputStream out = con.getOutputStream(); InputStream in = new FileInputStream(it.file)) {
                out.write(head);
                byte[] buf = new byte[1 << 16];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                out.write(tail);
            }
            int code = con.getResponseCode();
            InputStream in = code < 400 ? con.getInputStream() : con.getErrorStream();
            String body = "";
            if (in != null) try (InputStream r = in) {
                body = new String(r.readAllBytes(), StandardCharsets.UTF_8);
            }
            if (code == 401) throw new Failed("Bitte zuerst in Plateful anmelden und dann erneut teilen.");
            if (code == 413) throw new Failed("Datei zu groß: " + it.name);
            if (code >= 400) {
                String detail = "";
                try {
                    JSONObject d = new JSONObject(body).optJSONObject("detail");
                    if (d != null) detail = d.optString("code");
                } catch (JSONException e) {
                    // kein JSON
                }
                if (detail.equals("file_type")) throw new Failed("Dateityp wird nicht unterstützt: " + it.name);
                throw new Failed(it.name + ": Hochladen fehlgeschlagen (HTTP " + code
                        + (detail.isEmpty() ? "" : ", " + detail) + ")");
            }
            try {
                JSONObject r = new JSONObject(body);
                if (zip) {
                    JSONObject f = r.optJSONObject("file");
                    return f == null ? 0 : f.getLong("id");
                }
                return r.getLong("id");
            } catch (JSONException e) {
                throw new Failed(it.name + ": unerwartete Antwort");
            }
        } finally {
            con.disconnect();
        }
    }
}
