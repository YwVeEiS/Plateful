package app.plateful;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import android.text.format.DateFormat;
import android.util.Log;
import android.view.View;
import android.webkit.CookieManager;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * Home screen widget: progress, remaining time and preview of the running prints, from 2×1 (one printer) to 4×2
 * (up to four). Data: GET /api/printers/summary with the web app's session cookie. PrintWatch refreshes it every
 * 10 s while printing, NoticeJob about every 15 minutes otherwise; in between it shows the last state with its time.
 * Tap on a printer: its page in the app.
 */
public class ProgressWidget extends AppWidgetProvider {
    private static final String PREFS = "widget";
    /** older than this (or the last fetch failed): the time is shown so it's clear it's not live */
    private static final long STALE_MS = 2 * 60 * 1000L;
    private static final int THUMB_PX = 144;
    private static final Object LOCK = new Object();

    // --- Android calls ---

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        render(c);
        refreshAsync(c);
    }

    @Override
    public void onAppWidgetOptionsChanged(Context c, AppWidgetManager m, int id, Bundle options) {
        render(c);  // size changed: other number of rows
    }

    @Override
    public void onEnabled(Context c) {
        NoticeJob.schedule(c);  // keeps it fresh without the app being opened
    }

    // --- refresh ---

    static boolean present(Context c) {
        AppWidgetManager m = AppWidgetManager.getInstance(c);
        return m != null && m.getAppWidgetIds(new ComponentName(c, ProgressWidget.class)).length > 0;
    }

    private void refreshAsync(Context c) {
        String base = Notices.base(c);
        if (base == null || PrintWatch.running) return;  // PrintWatch refreshes every 10 s anyway
        PendingResult done = goAsync();
        Context app = c.getApplicationContext();
        new Thread(() -> {
            try {
                refresh(app, base);
            } finally {
                done.finish();
            }
        }, "ProgressWidget").start();
    }

    /**
     * Fetch the state from the server and show it (blocking, not on the main thread). Does nothing without a widget.
     * Returns the number of busy printers, or -1 if the server couldn't be asked.
     */
    static int refresh(Context c, String base) {
        if (base == null || !present(c)) return -1;
        synchronized (LOCK) {
            SharedPreferences p = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            try {
                JSONObject r = Notices.get(base, "/api/printers/summary");
                thumbs(c, base, r.optJSONArray("printers"));
                p.edit().putString("data", r.toString()).putString("base", base)
                        .putLong("at", System.currentTimeMillis()).putBoolean("failed", false)
                        .putBoolean("signed_out", false).apply();
                render(c);
                return r.optInt("busy");
            } catch (Notices.AuthFailed e) {
                p.edit().putBoolean("signed_out", true).apply();
            } catch (IOException e) {
                Log.d(LocalServer.TAG, "ProgressWidget: " + e);
                p.edit().putBoolean("failed", true).apply();
            }
            render(c);
            return -1;
        }
    }

    // --- pictures ---

    private static File thumbDir(Context c) {
        return new File(c.getCacheDir(), "widget");
    }

    private static File thumbFile(Context c, String url) {
        return new File(thumbDir(c), Integer.toHexString(url.hashCode()) + ".png");
    }

    /** Load each preview once (the URL carries the slice), small, and drop the ones no longer needed */
    private static void thumbs(Context c, String base, JSONArray printers) {
        File dir = thumbDir(c);
        if (!dir.isDirectory() && !dir.mkdirs()) return;
        Set<String> keep = new HashSet<>();
        for (int i = 0; printers != null && i < printers.length(); i++) {
            JSONObject pr = printers.optJSONObject(i);
            String url = pr == null || pr.isNull("thumb_url") ? null : pr.optString("thumb_url");
            if (url == null || !url.startsWith("/api/")) continue;
            File f = thumbFile(c, base + url);
            keep.add(f.getName());
            if (f.exists()) continue;
            Bitmap b = download(base, url);
            if (b == null) continue;
            try (FileOutputStream out = new FileOutputStream(f)) {
                b.compress(Bitmap.CompressFormat.PNG, 100, out);
            } catch (IOException e) {
                f.delete();
            }
        }
        File[] old = dir.listFiles();
        for (int i = 0; old != null && i < old.length; i++) {
            if (!keep.contains(old[i].getName())) old[i].delete();
        }
    }

    private static Bitmap download(String base, String path) {
        try {
            HttpURLConnection con = (HttpURLConnection) new URL(base + path).openConnection();
            try {
                con.setConnectTimeout(10000);
                con.setReadTimeout(15000);
                con.setRequestProperty("X-Plateful", "1");
                String cookie = CookieManager.getInstance().getCookie(base);
                if (cookie != null) con.setRequestProperty("Cookie", cookie);
                if (con.getResponseCode() != 200) return null;
                Bitmap full;
                try (InputStream in = con.getInputStream()) {
                    full = BitmapFactory.decodeStream(in);
                }
                if (full == null) return null;
                float s = Math.min(1f, (float) THUMB_PX / Math.max(full.getWidth(), full.getHeight()));
                return s >= 1f ? full : Bitmap.createScaledBitmap(full, Math.max(1, Math.round(full.getWidth() * s)),
                        Math.max(1, Math.round(full.getHeight() * s)), true);
            } finally {
                con.disconnect();
            }
        } catch (IOException | RuntimeException e) {
            return null;
        }
    }

    // --- drawing ---

    /** Draw all widgets from the last saved state */
    static void render(Context c) {
        AppWidgetManager m = AppWidgetManager.getInstance(c);
        if (m == null) return;
        int[] ids = m.getAppWidgetIds(new ComponentName(c, ProgressWidget.class));
        for (int id : ids) {
            try {
                m.updateAppWidget(id, views(c, m.getAppWidgetOptions(id)));
            } catch (RuntimeException e) {  // e.g. pictures too large for the launcher
                Log.w(LocalServer.TAG, "ProgressWidget", e);
            }
        }
    }

    private static final class Row {
        final int id;
        final String name, status, job, thumb;
        final double progress;
        final long remaining;

        Row(JSONObject p) {
            id = p.optInt("id");
            name = p.optString("name");
            status = p.optString("status", "offline");
            job = p.isNull("job_name") ? null : p.optString("job_name");
            thumb = p.isNull("thumb_url") ? null : p.optString("thumb_url");
            progress = p.isNull("progress") ? -1 : p.optDouble("progress", -1);
            remaining = p.isNull("remaining") ? 0 : p.optLong("remaining");
        }
    }

    private static RemoteViews views(Context c, Bundle options) {
        boolean de = Notices.de(c);
        SharedPreferences p = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String base = p.getString("base", Notices.base(c));
        long at = p.getLong("at", 0);
        boolean stale = p.getBoolean("failed", false) || System.currentTimeMillis() - at > STALE_MS;
        String time = at > 0 ? WidgetModel.asOf(DateFormat.getTimeFormat(c).format(new Date(at)), de) : null;

        List<Row> rows = new ArrayList<>();
        int total = 0, offline = 0;
        try {
            JSONArray ps = new JSONObject(p.getString("data", "{}")).optJSONArray("printers");
            for (int i = 0; ps != null && i < ps.length(); i++) {
                JSONObject o = ps.optJSONObject(i);
                if (o == null) continue;
                Row r = new Row(o);
                total++;
                if ("offline".equals(r.status)) offline++;
                if (WidgetModel.shown(r.status)) rows.add(r);
            }
        } catch (JSONException e) {
            rows.clear();
        }
        rows.sort((a, b) -> Integer.compare(WidgetModel.rank(a.status), WidgetModel.rank(b.status)));

        int w = options == null ? 0 : options.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH);
        int h = options == null ? 0 : options.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT);
        if (w <= 0) w = 110;
        if (h <= 0) h = 60;
        WidgetModel.Layout lay = WidgetModel.layout(w, h, rows.size());

        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);
        v.setOnClickPendingIntent(R.id.root, open(c, base, "#/", 0));
        v.removeAllViews(R.id.list);
        v.setViewVisibility(R.id.header, lay.header ? View.VISIBLE : View.GONE);
        int hidden = Math.max(0, rows.size() - lay.rows);
        v.setTextViewText(R.id.title, hidden > 0 ? "Plateful · +" + hidden : "Plateful");
        v.setTextViewText(R.id.time, time != null && (stale || rows.isEmpty()) ? time : "");

        boolean signedOut = p.getBoolean("signed_out", false);
        if (base == null || signedOut || rows.isEmpty()) {
            v.setViewVisibility(R.id.list, View.GONE);
            v.setViewVisibility(R.id.empty, View.VISIBLE);
            String title, sub;
            int icon;
            if (base == null || signedOut) {
                title = de ? "Plateful öffnen" : "Open Plateful";
                sub = de ? "und anmelden" : "and sign in";
                icon = R.drawable.ic_w_idle;
                v.setTextViewText(R.id.time, "");
            } else if (at == 0 && !p.getBoolean("failed", false)) {
                title = de ? "Wird geladen …" : "Loading …";
                sub = null;
                icon = R.drawable.ic_w_idle;
            } else if (at == 0) {
                title = de ? "Keine Verbindung" : "No connection";
                sub = de ? "zum Plateful-Server" : "to the Plateful server";
                icon = R.drawable.ic_w_offline;
            } else if (total > 0 && offline == total) {
                title = de ? "Drucker offline" : "Printers offline";
                sub = lay.header ? null : time;  // with header the time stands up there
                icon = R.drawable.ic_w_offline;
            } else {
                title = de ? "Alle Drucker frei" : "All printers idle";
                sub = lay.header ? null : time;
                icon = R.drawable.ic_w_finished;
            }
            v.setTextViewText(R.id.empty_title, title);
            v.setTextViewText(R.id.empty_sub, sub == null ? "" : sub);
            v.setViewVisibility(R.id.empty_sub, sub == null ? View.GONE : View.VISIBLE);
            v.setImageViewResource(R.id.empty_icon, icon);
            return v;
        }

        v.setViewVisibility(R.id.list, View.VISIBLE);
        v.setViewVisibility(R.id.empty, View.GONE);
        for (int i = 0; i < lay.rows; i++) {
            Row r = rows.get(i);
            RemoteViews row = new RemoteViews(c.getPackageName(), lay.large ? R.layout.widget_row : R.layout.widget_row_small);
            row.setImageViewResource(R.id.icon, icon(r.status));
            row.setTextViewText(R.id.name, r.name);
            row.setTextViewText(R.id.pct, WidgetModel.side(r.status, r.progress, r.remaining, de, lay.large, lay.wide));
            if (WidgetModel.busy(r.status) || "finished".equals(r.status)) {
                boolean unknown = r.progress < 0;
                double prog = "finished".equals(r.status) ? 1 : Math.max(0, r.progress);
                row.setViewVisibility(R.id.bar, View.VISIBLE);
                row.setProgressBar(R.id.bar, 1000, (int) Math.round(prog * 1000),
                        unknown && "preparing".equals(r.status));
            } else {
                row.setViewVisibility(R.id.bar, View.GONE);
            }
            if (lay.large) {
                String detail = WidgetModel.detail(r.status, r.remaining, r.job, de);
                // one row without header: the time goes here, so an old state is recognisable
                if (!lay.header && stale && time != null) detail = detail.isEmpty() ? time : time + " · " + detail;
                row.setTextViewText(R.id.detail, detail);
                Bitmap b = lay.thumbs && r.thumb != null ? BitmapFactory.decodeFile(thumbFile(c, base + r.thumb).getPath()) : null;
                if (b != null) {
                    row.setImageViewBitmap(R.id.thumb, b);
                    row.setViewVisibility(R.id.thumb, View.VISIBLE);
                } else {
                    row.setViewVisibility(R.id.thumb, View.GONE);
                }
            }
            row.setOnClickPendingIntent(R.id.row, open(c, base, "#/printer/" + r.id, r.id));
            v.addView(R.id.list, row);
        }
        return v;
    }

    private static int icon(String status) {
        switch (status) {
            case "printing": return R.drawable.ic_w_printing;
            case "preparing": return R.drawable.ic_w_preparing;
            case "paused": return R.drawable.ic_w_paused;
            case "finished": return R.drawable.ic_w_finished;
            case "error": return R.drawable.ic_w_error;
            case "idle": return R.drawable.ic_w_idle;
            default: return R.drawable.ic_w_offline;
        }
    }

    /** Open a page of the web app (like a tapped notification) */
    private static PendingIntent open(Context c, String base, String page, int printerId) {
        Intent i = new Intent(c, MainActivity.class)
                .setAction(Intent.ACTION_VIEW)
                .putExtra(MainActivity.OPEN, page)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        if (base != null) i.putExtra(MainActivity.OPEN_BASE, base);
        return PendingIntent.getActivity(c, 50000 + printerId, i,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }
}
