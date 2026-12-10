package app.plateful;

import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/**
 * Foreground service while a printer is busy: shows the progress in a quiet notification and asks the server for
 * its messages every few seconds (Notices), so "finished" and errors arrive at once, also with the app closed.
 * MainActivity starts it when the web app is open and a printer prints; it ends by itself once all are idle.
 */
public class PrintWatch extends Service {
    static final String CHANNEL = "watch";
    static final String BASE = "base";
    private static final int ID = 2;
    private static final long EVERY_MS = 10000;
    static volatile boolean running;

    private volatile String base;
    private volatile boolean stop;
    private Thread loop;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String b = intent != null ? intent.getStringExtra(BASE) : null;
        if (b == null) b = Notices.base(this);
        Notices.channels(this);
        Notification n = ongoing(Notices.de(this) ? "Drucker werden beobachtet" : "Watching printers", null, -1);
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(ID, n);
        }
        if (b == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        base = b;
        Notices.remember(this, b);
        running = true;
        if (loop == null) {
            loop = new Thread(this::watch, "PrintWatch");
            loop.start();
        }
        return START_NOT_STICKY;
    }

    private void watch() {
        int idle = 0, fails = 0;
        while (!stop) {
            try {
                Notices.poll(this, base);
                JSONArray printers = Notices.get(base, "/api/printers").optJSONArray("printers");
                List<String> lines = new ArrayList<>();
                int progress = -1;
                for (int i = 0; printers != null && i < printers.length(); i++) {
                    JSONObject p = printers.optJSONObject(i);
                    JSONObject s = p == null ? null : p.optJSONObject("state");
                    if (s == null) continue;
                    String st = s.optString("status");
                    if (!st.equals("printing") && !st.equals("paused") && !st.equals("preparing")) continue;
                    lines.add(line(p.optString("name"), s, st));
                    progress = lines.size() == 1 && !s.isNull("progress") ? (int) Math.round(s.optDouble("progress") * 100) : -1;
                }
                fails = 0;
                if (lines.isEmpty()) {
                    // a few rounds more: "finished" comes right after the printer stops
                    if (++idle >= 3) break;
                } else {
                    idle = 0;
                    boolean de = Notices.de(this);
                    String title = lines.size() == 1 ? lines.get(0).split(": ", 2)[0]
                            : (de ? lines.size() + " Drucker laufen" : lines.size() + " printers running");
                    String text = lines.size() == 1 ? lines.get(0).split(": ", 2)[1] : String.join("\n", lines);
                    getSystemService(NotificationManager.class).notify(ID, ongoing(title, text, progress));
                }
                ProgressWidget.refresh(this, base);  // home screen widget, if there is one
            } catch (Notices.AuthFailed e) {
                break;  // signed out: nothing to watch
            } catch (IOException e) {
                Log.d(LocalServer.TAG, "PrintWatch: " + e);
                if (++fails >= 90) break;  // server gone for 15 minutes
            }
            try {
                Thread.sleep(EVERY_MS);
            } catch (InterruptedException e) {
                break;
            }
        }
        running = false;
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private String line(String name, JSONObject s, String st) {
        boolean de = Notices.de(this);
        StringBuilder b = new StringBuilder(name).append(": ");
        if (st.equals("paused")) b.append(de ? "pausiert" : "paused");
        else if (st.equals("preparing")) b.append(de ? "bereitet vor" : "preparing");
        else b.append(s.isNull("progress") ? "" : Math.round(s.optDouble("progress") * 100) + " %");
        long rem = s.isNull("remaining") ? 0 : s.optLong("remaining");
        if (rem > 0 && !st.equals("paused")) {
            long h = rem / 3600, m = rem % 3600 / 60;
            b.append(de ? " · noch " : " · ").append(h > 0 ? h + " h " : "").append(m).append(" min")
                    .append(de ? "" : " left");
        }
        return b.toString();
    }

    private Notification ongoing(String title, String text, int progress) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle(title)
                .setContentIntent(open)
                .setOngoing(true)
                .setOnlyAlertOnce(true);
        if (text != null) b.setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text));
        if (progress >= 0) b.setProgress(100, progress, false);
        return b.build();
    }

    @Override
    public void onDestroy() {
        stop = true;
        running = false;
        if (loop != null) loop.interrupt();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
