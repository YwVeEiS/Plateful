package app.plateful;

import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;
import android.webkit.CookieManager;

import java.io.IOException;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Button of a server notification (failure detection: "resume (false alarm)", "cancel"): sends the POST the notice
 * names, with the web app's session cookie, then closes the notification. If that fails, a notification says so and
 * opens the printer page.
 */
public class NoticeAction extends BroadcastReceiver {
    static final String ACTION = "app.plateful.NOTICE_ACTION";
    static final String BASE = "base";
    static final String POST = "post";
    static final String BODY = "body";
    static final String ID = "id";
    static final String OPEN = "open";

    @Override
    public void onReceive(Context c, Intent intent) {
        String base = intent.getStringExtra(BASE);
        String post = intent.getStringExtra(POST);
        String body = intent.getStringExtra(BODY);
        int id = intent.getIntExtra(ID, 0);
        String open = intent.getStringExtra(OPEN);
        if (base == null || post == null || !post.startsWith("/api/")) return;
        PendingResult result = goAsync();
        new Thread(() -> {
            try {
                send(base, post, body == null ? "{}" : body);
                c.getSystemService(NotificationManager.class).cancel(id);
            } catch (IOException e) {
                Log.d(LocalServer.TAG, "NoticeAction: " + e);
                failed(c, base, id, open);
            } finally {
                result.finish();
            }
        }, "NoticeAction").start();
    }

    static void send(String base, String path, String json) throws IOException {
        HttpURLConnection con = (HttpURLConnection) new URL(base + path).openConnection();
        try {
            con.setConnectTimeout(10000);
            con.setReadTimeout(30000);
            con.setRequestMethod("POST");
            con.setDoOutput(true);
            con.setRequestProperty("X-Plateful", "1");
            con.setRequestProperty("Content-Type", "application/json");
            String cookie = CookieManager.getInstance().getCookie(base);
            if (cookie != null) con.setRequestProperty("Cookie", cookie);
            try (OutputStream out = con.getOutputStream()) {
                out.write(json.getBytes(StandardCharsets.UTF_8));
            }
            int code = con.getResponseCode();
            if (code < 200 || code >= 300) throw new IOException("HTTP " + code);
        } finally {
            con.disconnect();
        }
    }

    private static void failed(Context c, String base, int id, String open) {
        boolean de = Notices.de(c);
        Notices.channels(c);
        Intent page = new Intent(c, MainActivity.class)
                .setAction(Intent.ACTION_VIEW)
                .putExtra(MainActivity.OPEN, open == null ? "#/" : open)
                .putExtra(MainActivity.OPEN_BASE, base)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        PendingIntent pi = PendingIntent.getActivity(c, id, page,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification note = new Notification.Builder(c, Notices.CH_EVENTS)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle("Plateful")
                .setContentText(de ? "Das hat nicht geklappt. Bitte in der App nachsehen."
                        : "That didn't work. Please check in the app.")
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build();
        c.getSystemService(NotificationManager.class).notify(id, note);
    }
}
