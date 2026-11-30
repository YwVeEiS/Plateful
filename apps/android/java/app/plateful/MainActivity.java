package app.plateful;

import android.Manifest;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.util.Log;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebBackForwardList;
import android.webkit.WebChromeClient;
import android.webkit.WebMessage;
import android.webkit.WebMessagePort;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Plateful für Android: eine WebView mit der Startseite der Desktop-App (apps/tauri/src, Server-Adresse oder
 * „Lokal auf diesem Gerät“) und danach der WebApp vom Server bzw. vom lokalen Backend.
 *
 * Die Startseite liegt im APK (assets/start) und erscheint unter https://appassets.androidplatform.net/. Ihre
 * Tauri-Aufrufe (local_start …) gehen über einen Nachrichtenkanal an handle(); den Kanal bekommt nur diese Seite
 * (postWebMessage mit Ziel-Origin), Seiten vom Server erreichen die App nicht.
 */
public class MainActivity extends Activity {
    static final String ORIGIN = "https://appassets.androidplatform.net";
    private static final int PICK = 1;

    private WebView web;
    private FrameLayout frame;
    private boolean dark;
    /** Anmeldefenster für MakerWorld (über der WebApp), sonst null */
    private MakerWorldLogin mwLogin;
    private ValueCallback<Uri[]> picking;
    private final ExecutorService work = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    /** Geteilte Dateien, die hochgeladen werden, sobald die WebApp offen ist (nur im Haupt-Thread) */
    private final List<Share.Item> pending = new ArrayList<>();
    private boolean uploading;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        WebView.setWebContentsDebuggingEnabled(BuildInfo.DEBUG);
        web = new WebView(this);
        // Android 15 zeichnet randlos: Platz für Status- und Navigationsleiste und Tastatur lassen. Die WebView
        // selbst beachtet kein Padding, deshalb liegt sie in einem Rahmen, der es bekommt.
        dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
        frame = new FrameLayout(this);
        frame.setBackgroundColor(dark ? Color.BLACK : Color.rgb(0xf5, 0xf5, 0xf7));
        frame.addView(web, new FrameLayout.LayoutParams(-1, -1));
        frame.setOnApplyWindowInsetsListener((v, insets) -> {
            Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                    | WindowInsets.Type.ime());
            v.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
        setContentView(frame);
        WindowInsetsController bars = getWindow().getInsetsController();
        if (bars != null) {
            int light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            bars.setSystemBarsAppearance(dark ? 0 : light, light);
        }
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setSupportMultipleWindows(true);
        s.setJavaScriptCanOpenWindowsAutomatically(true);
        s.setUserAgentString(s.getUserAgentString() + " Plateful-Android/" + BuildInfo.VERSION);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new Client());
        web.setWebChromeClient(new Chrome());
        web.setDownloadListener(this::download);
        if (state == null || !restore(state)) handleIntent(getIntent());
    }

    private boolean restore(Bundle state) {
        return web.restoreState(state) != null;
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    /** Start, Slicer-Link, geteilter Text oder geteilte bzw. geöffnete Dateien */
    private void handleIntent(Intent intent) {
        List<Uri> files = Share.uris(intent);
        String text = files.isEmpty() ? Share.text(intent) : null;
        if (!files.isEmpty()) {
            receive(files);
        } else if (text != null) {
            // WebApp offen: direkt zu „Öffnen per Link“, sonst über die Startseite (verbindet sich und leitet weiter)
            String page = appPage();
            web.loadUrl(page != null ? strip(page) + "#/print?link=" + Uri.encode(text)
                    : ORIGIN + "/index.html?share=" + Uri.encode(text));
        } else if (intent != null && intent.getData() != null) {
            web.loadUrl(startUrl(intent));
        } else if (web.getUrl() == null) {
            web.loadUrl(startUrl(null));
        }
    }

    private void receive(List<Uri> uris) {
        Toast.makeText(this, uris.size() == 1 ? "Datei wird übernommen …" : uris.size() + " Dateien werden übernommen …",
                Toast.LENGTH_SHORT).show();
        work.execute(() -> {
            List<Share.Item> got = new ArrayList<>();
            List<String> errors = new ArrayList<>();
            for (Uri u : uris) {
                try {
                    got.add(Share.copy(this, u));
                } catch (Share.Failed | IOException e) {
                    Log.w(LocalServer.TAG, "Teilen", e);
                    errors.add(e.getMessage());
                }
            }
            main.post(() -> {
                if (!errors.isEmpty()) Toast.makeText(this, String.join("\n", errors), Toast.LENGTH_LONG).show();
                if (got.isEmpty()) {
                    if (web.getUrl() == null) web.loadUrl(startUrl(null));
                    return;
                }
                pending.addAll(got);
                if (appPage() != null) uploadPending();
                else if (web.getUrl() == null) web.loadUrl(startUrl(null)); // Startseite verbindet sich, dann geht es weiter
            });
        });
    }

    /** Aktuelle Seite, wenn es die WebApp ist (Server oder lokales Backend), sonst null */
    private String appPage() {
        String cur = web.getUrl();
        if (cur == null || cur.startsWith(ORIGIN) || !(cur.startsWith("http://") || cur.startsWith("https://"))) return null;
        return Uri.parse(cur).getPath() != null && Uri.parse(cur).getPath().startsWith("/api/") ? null : cur;
    }

    /** Adresse ohne #… */
    private static String strip(String url) {
        int i = url.indexOf('#');
        return i < 0 ? url : url.substring(0, i);
    }

    /** Ordner der WebApp (ohne ?… und #…, mit / am Ende) */
    private static String base(String url) {
        String s = strip(url);
        int q = s.indexOf('?');
        if (q >= 0) s = s.substring(0, q);
        int scheme = s.indexOf("://") + 3;
        int slash = s.lastIndexOf('/');
        return slash < scheme ? s + "/" : s.substring(0, slash + 1);
    }

    private void uploadPending() {
        String page = appPage();
        if (uploading || pending.isEmpty() || page == null) return;
        uploading = true;
        List<Share.Item> todo = new ArrayList<>(pending);
        pending.clear();
        String base = base(page);
        String cookie = CookieManager.getInstance().getCookie(base);
        String agent = web.getSettings().getUserAgentString();
        work.execute(() -> {
            List<Long> ids = new ArrayList<>();
            List<String> errors = new ArrayList<>();
            boolean pack = false;
            for (Share.Item it : todo) {
                try {
                    long id = Share.upload(base, cookie, agent, it);
                    if (id > 0) ids.add(id);
                    else pack = true;
                } catch (Share.Failed | IOException e) {
                    Log.w(LocalServer.TAG, "Hochladen", e);
                    errors.add(e instanceof Share.Failed ? e.getMessage() : it.name + ": " + e.getMessage());
                } finally {
                    it.file.delete();
                }
            }
            boolean zipMany = pack;
            main.post(() -> {
                uploading = false;
                if (zipMany) errors.add("Die ZIP enthält mehrere Modelle. Bitte in Plateful unter „Drucken“ öffnen"
                        + " und dort das Modell wählen.");
                if (!errors.isEmpty()) Toast.makeText(this, String.join("\n", errors), Toast.LENGTH_LONG).show();
                String now = appPage();
                if (now == null || ids.isEmpty()) return;
                web.loadUrl(strip(now) + (ids.size() == 1 ? "#/print/" + ids.get(0) : "#/library"));
            });
        });
    }

    /** Startseite; ein Slicer-Link (bambustudioopen://, prusaslicer://, orcaslicer://) geht als ?open=… mit */
    private static String startUrl(Intent intent) {
        Uri data = intent == null ? null : intent.getData();
        String url = ORIGIN + "/index.html";
        return data != null ? url + "?open=" + Uri.encode(data.toString()) : url;
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (mwLogin != null) {
            if (!mwLogin.back()) closeMakerWorldLogin();
            return;
        }
        // Zurück auf die Startseite: dort die Serverauswahl zeigen, sonst leitet sie gleich wieder weiter
        WebBackForwardList h = web.copyBackForwardList();
        int i = h.getCurrentIndex();
        String cur = web.getUrl();
        if (i > 0 && cur != null && !cur.startsWith(ORIGIN) && h.getItemAtIndex(i - 1).getUrl().startsWith(ORIGIN + "/")) {
            web.loadUrl(ORIGIN + "/index.html?change=1");
        } else if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    // --- MakerWorld-Anmeldung ---

    private void openMakerWorldLogin() {
        if (mwLogin != null) return;
        mwLogin = new MakerWorldLogin(this, dark, this::closeMakerWorldLogin, this::saveMakerWorldToken);
        frame.addView(mwLogin.view, new FrameLayout.LayoutParams(-1, -1));
    }

    private void closeMakerWorldLogin() {
        if (mwLogin == null) return;
        frame.removeView(mwLogin.view);
        mwLogin.destroy();
        mwLogin = null;
    }

    /** Token an PUT /api/import/accounts/makerworld (prüft ihn bei Bambu), danach Konten neu laden */
    private void saveMakerWorldToken(String token) {
        closeMakerWorldLogin();
        String page = appPage();
        if (page == null) return;
        String base = base(page);
        String cookie = CookieManager.getInstance().getCookie(base);
        String agent = web.getSettings().getUserAgentString();
        work.execute(() -> {
            String msg;
            boolean ok = false;
            try {
                int code = MakerWorldLogin.save(base, cookie, agent, token);
                ok = code < 300;
                msg = ok ? "MakerWorld verbunden"
                        : code == 401 ? "Bitte zuerst in Plateful anmelden."
                        : code == 400 ? "Bambu hat die Anmeldung nicht angenommen. Bitte noch einmal versuchen."
                        : "Speichern fehlgeschlagen (HTTP " + code + ")";
            } catch (IOException e) {
                msg = "Speichern fehlgeschlagen: " + e.getMessage();
            }
            String text = msg;
            boolean reload = ok;
            main.post(() -> {
                Toast.makeText(this, text, Toast.LENGTH_LONG).show();
                if (reload) web.reload();
            });
        });
    }

    @Override
    protected void onDestroy() {
        work.shutdownNow();
        web.destroy();
        super.onDestroy();
    }

    // --- Brücke zur Startseite ---

    private void connect() {
        WebMessagePort[] ch = web.createWebMessageChannel();
        ch[0].setWebMessageCallback(new WebMessagePort.WebMessageCallback() {
            @Override
            public void onMessage(WebMessagePort port, WebMessage m) {
                work.execute(() -> {
                    String reply = handle(m.getData());
                    main.post(() -> port.postMessage(new WebMessage(reply)));
                });
            }
        }, main);
        web.postWebMessage(new WebMessage("plateful-bridge", new WebMessagePort[] {ch[1]}), Uri.parse(ORIGIN));
    }

    private String handle(String raw) {
        JSONObject out = new JSONObject();
        try {
            JSONObject req = new JSONObject(raw);
            out.put("id", req.getInt("id"));
            try {
                out.put("value", call(req.getString("cmd")));
                out.put("ok", true);
            } catch (Exception e) {
                Log.e(LocalServer.TAG, "Aufruf " + req.optString("cmd"), e);
                out.put("ok", false);
                out.put("error", e.getMessage() == null ? e.toString() : e.getMessage());
            }
        } catch (JSONException e) {
            return "{\"id\":0,\"ok\":false,\"error\":\"bad_request\"}";
        }
        return out.toString();
    }

    private Object call(String cmd) throws Exception {
        switch (cmd) {
            case "local_available":
                return true;
            case "orca_status":
                // Orca ist in der App eingebaut, Laden ist nie nötig
                return new JSONObject().put("installed", true).put("can_download", false).put("size", 0)
                        .put("version", BuildInfo.ORCA_VERSION).put("progress", JSONObject.NULL);
            case "local_start": {
                askNotifications();
                LocalServer.Started s = LocalServer.start(this);
                return new JSONObject().put("port", s.port).put("key", s.key);
            }
            default:
                throw new IllegalArgumentException("not_supported");
        }
    }

    private void askNotifications() {
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            main.post(() -> requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 2));
        }
    }

    // --- Laden und Navigation ---

    private final class Client extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
            Uri u = req.getUrl();
            if (!"appassets.androidplatform.net".equals(u.getHost())) return null;
            String path = u.getPath() == null || u.getPath().equals("/") ? "/index.html" : u.getPath();
            if (path.contains("..")) return null;
            try {
                InputStream in = getAssets().open("start" + path);
                String type = path.endsWith(".html") ? "text/html" : path.endsWith(".js") ? "text/javascript"
                        : path.endsWith(".png") ? "image/png" : path.endsWith(".css") ? "text/css"
                        : "application/octet-stream";
                return new WebResourceResponse(type, "utf-8", in);
            } catch (IOException e) {
                return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", null, null);
            }
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
            Uri u = req.getUrl();
            String scheme = u.getScheme() == null ? "" : u.getScheme();
            if (scheme.equals("plateful-app")) {
                // Mehr → Konten: „Bei MakerWorld anmelden“ (nur auf Tippen, nur aus der WebApp)
                if ("makerworld-login".equals(u.getHost()) && req.hasGesture() && appPage() != null) openMakerWorldLogin();
                return true;
            }
            if (scheme.equals("bambustudioopen") || scheme.equals("prusaslicer") || scheme.equals("orcaslicer")) {
                view.loadUrl(ORIGIN + "/index.html?open=" + Uri.encode(u.toString()));
                return true;
            }
            if (!scheme.equals("http") && !scheme.equals("https")) {
                external(u);
                return true;
            }
            // Startseite → Server, lokales Backend, Wechsel zurück zur Startseite und Seiten desselben Servers
            // bleiben in der App; Links auf fremde Seiten (MakerWorld …) öffnet der Browser
            String cur = view.getUrl();
            if (cur == null || cur.startsWith(ORIGIN) || u.toString().startsWith(ORIGIN)
                    || !req.isForMainFrame() || origin(Uri.parse(cur)).equals(origin(u)) || !req.hasGesture()) {
                return false;
            }
            external(u);
            return true;
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (url != null && url.startsWith(ORIGIN + "/")) connect();
            else uploadPending();
        }
    }

    private static String origin(Uri u) {
        return u.getScheme() + "://" + u.getAuthority();
    }

    private void external(Uri u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, u.toString(), Toast.LENGTH_SHORT).show();
        }
    }

    private final class Chrome extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (picking != null) picking.onReceiveValue(null);
            picking = callback;
            Intent i = params.createIntent();
            i.setType("*/*"); // .3mf/.stl haben oft keinen passenden MIME-Typ
            i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try {
                startActivityForResult(i, PICK);
            } catch (ActivityNotFoundException e) {
                picking = null;
                return false;
            }
            return true;
        }

        /** target=_blank und window.open: im Browser öffnen */
        @Override
        public boolean onCreateWindow(WebView view, boolean dialog, boolean gesture, Message result) {
            WebView tmp = new WebView(MainActivity.this);
            tmp.setWebViewClient(new WebViewClient() {
                @Override
                public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                    external(req.getUrl());
                    v.destroy();
                    return true;
                }
            });
            ((WebView.WebViewTransport) result.obj).setWebView(tmp);
            result.sendToTarget();
            return true;
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    protected void onActivityResult(int request, int code, Intent data) {
        if (request == PICK && picking != null) {
            Uri[] res = null;
            if (code == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    res = new Uri[data.getClipData().getItemCount()];
                    for (int k = 0; k < res.length; k++) res[k] = data.getClipData().getItemAt(k).getUri();
                } else if (data.getData() != null) {
                    res = new Uri[] {data.getData()};
                }
            }
            picking.onReceiveValue(res);
            picking = null;
            return;
        }
        super.onActivityResult(request, code, data);
    }

    /** Downloads (z. B. Zeitraffer) über den Download-Manager, mit der Anmeldung der WebApp */
    private void download(String url, String agent, String disposition, String mime, long length) {
        Uri u = Uri.parse(url);
        if (!"http".equals(u.getScheme()) && !"https".equals(u.getScheme())) {
            Toast.makeText(this, "Download nicht möglich", Toast.LENGTH_SHORT).show();
            return;
        }
        String name = URLUtil.guessFileName(url, disposition, mime);
        DownloadManager.Request r = new DownloadManager.Request(u)
                .addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url))
                .addRequestHeader("User-Agent", agent)
                .setMimeType(mime)
                .setTitle(name)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
        getSystemService(DownloadManager.class).enqueue(r);
        Toast.makeText(this, name, Toast.LENGTH_SHORT).show();
    }
}
