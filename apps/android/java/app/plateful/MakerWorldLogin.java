package app.plateful;

import android.content.Context;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;
import java.util.function.Consumer;

/**
 * Sign-in to MakerWorld in a window of the app (More → Accounts → "Sign in to MakerWorld").
 *
 * After sign-in MakerWorld stores the Bambu account's token as the cookie "token"; the window reads it
 * and passes it to Plateful (like pasting it by hand, just without developer tools). MakerWorld's cookies
 * are deleted before and after: the app keeps no Bambu sign-in, and an old token isn't
 * taken over by accident. Google doesn't allow sign-in in embedded windows; the bar at the top
 * points that out.
 */
final class MakerWorldLogin {
    /** Languages MakerWorld offers (makerworld.com/<lang>); same list as the backend (importer.SITE_LANGS). */
    static final Set<String> SITE_LANGS = new HashSet<>(Arrays.asList("en", "de", "fr", "es", "it", "ja", "ko"));

    /** Start page in the device language, English if MakerWorld doesn't offer it. */
    static String startUrl(Locale locale) {
        String lang = locale == null ? "" : locale.getLanguage().toLowerCase(Locale.ROOT);
        return "https://makerworld.com/" + (SITE_LANGS.contains(lang) ? lang : "en");
    }
    private static final String[] SITES = {"https://makerworld.com", "https://bambulab.com", "https://api.bambulab.com"};

    final View view;
    private final WebView web;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Consumer<String> onToken;
    private boolean done;

    MakerWorldLogin(Context c, boolean dark, Runnable onClose, Consumer<String> onToken) {
        this.onToken = onToken;
        clearCookies();
        int bg = dark ? Color.rgb(0x1c, 0x1c, 0x1e) : Color.WHITE;
        int fg = dark ? Color.WHITE : Color.BLACK;
        float dp = c.getResources().getDisplayMetrics().density;

        LinearLayout box = new LinearLayout(c);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackgroundColor(bg);
        box.setClickable(true); // let nothing through to the web app underneath

        LinearLayout bar = new LinearLayout(c);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        int pad = (int) (12 * dp);
        bar.setPadding(pad, pad / 2, pad / 2, pad / 2);
        TextView text = new TextView(c);
        text.setTextColor(fg);
        text.setTextSize(13);
        text.setText("Bei MakerWorld anmelden. Danach übernimmt Plateful die Anmeldung selbst.\n"
                + "„Mit Google anmelden“ geht hier nicht: Bitte E-Mail und Passwort, den Code per E-Mail oder Apple nehmen.");
        bar.addView(text, new LinearLayout.LayoutParams(0, -2, 1));
        Button close = new Button(c);
        close.setText("Schließen");
        close.setOnClickListener(v -> onClose.run());
        bar.addView(close, new LinearLayout.LayoutParams(-2, -2));
        box.addView(bar, new LinearLayout.LayoutParams(-1, -2));

        web = new WebView(c);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setSupportMultipleWindows(false); // sign-in pop-ups in the same window
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                String host = req.getUrl().getHost() == null ? "" : req.getUrl().getHost();
                String scheme = req.getUrl().getScheme() == null ? "" : req.getUrl().getScheme();
                if (host.equals("accounts.google.com") || host.endsWith(".google.com") && host.startsWith("accounts")) {
                    Toast.makeText(c, "Google-Anmeldung geht in der App nicht. Bitte E-Mail und Passwort oder Apple nehmen.",
                            Toast.LENGTH_LONG).show();
                    return true;
                }
                return !scheme.equals("https") && !scheme.equals("http");
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                check();
            }
        });
        box.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        view = box;
        web.loadUrl(startUrl(Locale.getDefault()));
        poll();
    }

    /** Back in the sign-in window; false = already on the first page */
    boolean back() {
        if (web.canGoBack()) {
            web.goBack();
            return true;
        }
        return false;
    }

    void destroy() {
        done = true;
        handler.removeCallbacksAndMessages(null);
        web.stopLoading();
        web.destroy();
        clearCookies();
    }

    private void poll() {
        handler.postDelayed(() -> {
            if (done) return;
            check();
            poll();
        }, 1000);
    }

    private void check() {
        if (done) return;
        String token = cookie(CookieManager.getInstance().getCookie(SITES[0]), "token");
        if (token == null || token.length() < 20) return;
        done = true;
        onToken.accept(token);
    }

    private static String cookie(String header, String name) {
        if (header == null) return null;
        for (String part : header.split(";")) {
            String p = part.trim();
            if (p.startsWith(name + "=")) {
                String v = p.substring(name.length() + 1).trim();
                return v.isEmpty() ? null : v;
            }
        }
        return null;
    }

    /** Delete the cookies of MakerWorld and Bambu Lab (CookieManager can only do that per name) */
    private static void clearCookies() {
        CookieManager cm = CookieManager.getInstance();
        for (String site : SITES) {
            String all = cm.getCookie(site);
            if (all == null) continue;
            String host = site.substring(site.indexOf("://") + 3);
            String root = host.substring(host.indexOf('.') == host.lastIndexOf('.') ? 0 : host.indexOf('.') + 1);
            for (String part : all.split(";")) {
                int eq = part.indexOf('=');
                String name = (eq < 0 ? part : part.substring(0, eq)).trim();
                if (name.isEmpty()) continue;
                String gone = name + "=; Max-Age=0; Path=/";
                cm.setCookie(site, gone);
                cm.setCookie(site, gone + "; Domain=" + host);
                cm.setCookie(site, gone + "; Domain=." + root);
            }
        }
        cm.flush();
    }

    /** PUT /api/import/accounts/makerworld with the web app's sign-in; HTTP status */
    static int save(String base, String cookie, String agent, String token) throws IOException {
        HttpURLConnection con = (HttpURLConnection) new URL(base + "api/import/accounts/makerworld").openConnection();
        try {
            byte[] body = new JSONObject().put("token", token).toString().getBytes(StandardCharsets.UTF_8);
            con.setRequestMethod("PUT");
            con.setConnectTimeout(15000);
            con.setReadTimeout(30000);
            con.setDoOutput(true);
            con.setFixedLengthStreamingMode(body.length);
            con.setRequestProperty("Content-Type", "application/json");
            con.setRequestProperty("X-Plateful", "1");
            con.setRequestProperty("User-Agent", agent);
            if (cookie != null) con.setRequestProperty("Cookie", cookie);
            try (OutputStream out = con.getOutputStream()) {
                out.write(body);
            }
            return con.getResponseCode();
        } catch (JSONException e) {
            throw new IOException(e);
        } finally {
            con.disconnect();
        }
    }
}
