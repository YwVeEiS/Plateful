package app.plateful;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.Icon;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Notifications of the server (print finished, problem, paused) for the app. A WebView has no Web Push and the app
 * has no Google push, so it asks the server: GET /api/push/notices?after=<id> with the web app's session cookie.
 * PrintWatch does this every few seconds while a printer is busy, NoticeJob every 15 minutes otherwise.
 */
final class Notices {
    static final String PREFS = "notices";
    static final String CH_EVENTS = "events";
    private static final Object LOCK = new Object();

    private Notices() {}

    static final class AuthFailed extends IOException {
        AuthFailed() {
            super("not signed in");
        }
    }

    static boolean de(Context c) {
        return c.getResources().getConfiguration().getLocales().get(0).getLanguage().equals("de");
    }

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    /** Server (or local backend) of the web app, e.g. https://plateful.example.org, saved for NoticeJob */
    static void remember(Context c, String base) {
        prefs(c).edit().putString("base", base).apply();
    }

    static String base(Context c) {
        return prefs(c).getString("base", null);
    }

    static JSONObject get(String base, String path) throws IOException {
        HttpURLConnection con = (HttpURLConnection) new URL(base + path).openConnection();
        try {
            con.setConnectTimeout(10000);
            con.setReadTimeout(15000);
            con.setRequestProperty("X-Plateful", "1");
            con.setRequestProperty("Accept", "application/json");
            String cookie = CookieManager.getInstance().getCookie(base);
            if (cookie != null) con.setRequestProperty("Cookie", cookie);
            int code = con.getResponseCode();
            if (code == 401 || code == 403) throw new AuthFailed();
            if (code != 200) throw new IOException("HTTP " + code);
            try (InputStream in = con.getInputStream()) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                return new JSONObject(out.toString("UTF-8"));
            } catch (org.json.JSONException e) {
                throw new IOException(e);
            }
        } finally {
            con.disconnect();
        }
    }

    /** Fetch new notices and show them. The first time only remembers where to start (nothing old pops up). */
    static void poll(Context c, String base) throws IOException {
        synchronized (LOCK) {
            String key = "after:" + base;
            long after = prefs(c).getLong(key, -1);
            JSONObject r = get(base, "/api/push/notices?after=" + after);
            JSONArray items = r.optJSONArray("notices");
            if (after >= 0 && items != null) {
                for (int i = 0; i < items.length(); i++) show(c, base, items.optJSONObject(i));
            }
            prefs(c).edit().putLong(key, r.optLong("last", Math.max(after, 0))).apply();
        }
    }

    static void channels(Context c) {
        boolean de = de(c);
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        NotificationChannel ch = new NotificationChannel(CH_EVENTS, de ? "Drucker-Meldungen" : "Printer messages",
                NotificationManager.IMPORTANCE_HIGH);
        ch.setDescription(de ? "Druck fertig, Fehler, pausiert" : "Print finished, errors, paused");
        nm.createNotificationChannel(ch);
        nm.createNotificationChannel(new NotificationChannel(PrintWatch.CHANNEL,
                de ? "Laufender Druck" : "Running print", NotificationManager.IMPORTANCE_LOW));
    }

    /** Picture of a notice (failure detection: camera frame, signed URL that loads without sign-in), or null. */
    static Bitmap picture(String base, String path) {
        if (path == null || path.isEmpty() || !path.startsWith("/api/")) return null;
        try {
            HttpURLConnection con = (HttpURLConnection) new URL(base + path).openConnection();
            try {
                con.setConnectTimeout(10000);
                con.setReadTimeout(15000);
                if (con.getResponseCode() != 200) return null;
                try (InputStream in = con.getInputStream()) {
                    return BitmapFactory.decodeStream(in);
                }
            } finally {
                con.disconnect();
            }
        } catch (IOException e) {
            return null;
        }
    }

    static int notificationId(String tag) {
        return 100 + Math.abs(tag.hashCode() % 100000);
    }

    private static void show(Context c, String base, JSONObject n) {
        if (n == null) return;
        channels(c);
        String tag = n.optString("tag", n.optString("kind"));
        Intent open = new Intent(c, MainActivity.class)
                .setAction(Intent.ACTION_VIEW)
                .putExtra(MainActivity.OPEN, n.optString("url", "#/"))
                .putExtra(MainActivity.OPEN_BASE, base)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        int id = notificationId(tag);
        PendingIntent pi = PendingIntent.getActivity(c, id, open,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = new Notification.Builder(c, CH_EVENTS)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle(n.optString("title"))
                .setContentText(n.optString("body"))
                .setCategory("problem".equals(n.optString("kind")) ? Notification.CATEGORY_ERROR : Notification.CATEGORY_STATUS)
                .setContentIntent(pi)
                .setAutoCancel(true);
        Bitmap pic = picture(base, n.optString("image", null));
        if (pic != null) {
            b.setLargeIcon(pic).setStyle(new Notification.BigPictureStyle()
                    .bigPicture(pic).bigLargeIcon((Icon) null).setSummaryText(n.optString("body")));
        } else {
            b.setStyle(new Notification.BigTextStyle().bigText(n.optString("body")));
        }
        // buttons (failure detection): NoticeAction sends the POST with the web app's session cookie
        JSONArray acts = n.optJSONArray("actions");
        for (int i = 0; acts != null && i < acts.length() && i < 3; i++) {
            JSONObject a = acts.optJSONObject(i);
            if (a == null || !a.optString("post").startsWith("/api/")) continue;
            Intent act = new Intent(c, NoticeAction.class)
                    .setAction(NoticeAction.ACTION + "." + id + "." + i)
                    .putExtra(NoticeAction.BASE, base)
                    .putExtra(NoticeAction.POST, a.optString("post"))
                    .putExtra(NoticeAction.BODY, a.has("body") ? a.optJSONObject("body").toString() : "{}")
                    .putExtra(NoticeAction.ID, id)
                    .putExtra(NoticeAction.OPEN, n.optString("url", "#/"));
            PendingIntent api = PendingIntent.getBroadcast(c, id * 4 + i, act,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            b.addAction(new Notification.Action.Builder(null, a.optString("title"), api).build());
        }
        c.getSystemService(NotificationManager.class).notify(id, b.build());
    }
}
