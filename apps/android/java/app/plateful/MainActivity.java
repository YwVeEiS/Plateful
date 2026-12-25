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
import android.os.SystemClock;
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
 * Plateful for Android: a WebView with the start page of the desktop app (apps/tauri/src, server address or
 * "Local on this device") and after that the web app from the server or from the local backend.
 *
 * The start page lives in the APK (assets/start) and appears under https://appassets.androidplatform.net/. Its
 * Tauri calls (local_start …) go through a message channel to handle(); only this page gets the channel
 * (postWebMessage with a target origin), pages from the server can't reach the app.
 */
public class MainActivity extends Activity {
    static final String ORIGIN = "https://appassets.androidplatform.net";
    /** Extras of a tapped notification: page of the web app (#/printer/2) and the server it came from */
    static final String OPEN = "open";
    static final String OPEN_BASE = "open_base";
    private static final long WATCH_CHECK_MS = 30000;
    private boolean askedNotifications;
    private static final int PICK = 1;

    private WebView web;
    private FrameLayout frame;
    private boolean dark;
    /** Sign-in window for MakerWorld (above the web app), otherwise null */
    private MakerWorldLogin mwLogin;
    private ValueCallback<Uri[]> picking;
    private final ExecutorService work = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    /** Shared files that are uploaded as soon as the web app is open (main thread only) */
    private final List<Share.Item> pending = new ArrayList<>();
    private boolean uploading;
    /** Time of the last back press that only showed the exit hint (0 = none) */
    private long backHintAt;
    private Toast backHint;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        WebView.setWebContentsDebuggingEnabled(BuildInfo.DEBUG);
        web = new WebView(this);
        // Android 15 draws edge to edge: leave room for the status and navigation bars and the keyboard. The WebView
        // itself ignores padding, so it sits in a frame that gets it.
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
        NoticeJob.schedule(this);
    }

    // --- Notifications while printing (PrintWatch) ---

    private final Runnable watchCheck = new Runnable() {
        @Override
        public void run() {
            main.removeCallbacks(this);
            String page = appPage();
            if (page != null && !PrintWatch.running) {
                String base = origin(Uri.parse(page));
                Notices.remember(MainActivity.this, base);
                work.execute(() -> {
                    if (anyBusy(base)) {
                        main.post(() -> startWatch(base));
                        return;
                    }
                    // nothing printing: still show new messages while the app is open (e.g. a test notification)
                    try {
                        Notices.poll(MainActivity.this, base);
                    } catch (IOException e) {
                        Log.d(LocalServer.TAG, "notices: " + e);
                    }
                    ProgressWidget.refresh(MainActivity.this, base);  // e.g. right after signing in
                });
            }
            main.postDelayed(this, WATCH_CHECK_MS);
        }
    };

    private static boolean anyBusy(String base) {
        try {
            org.json.JSONArray ps = Notices.get(base, "/api/printers").optJSONArray("printers");
            for (int i = 0; ps != null && i < ps.length(); i++) {
                org.json.JSONObject s = ps.optJSONObject(i) == null ? null : ps.optJSONObject(i).optJSONObject("state");
                String st = s == null ? "" : s.optString("status");
                if (st.equals("printing") || st.equals("paused") || st.equals("preparing")) return true;
            }
        } catch (IOException e) {
            Log.d(LocalServer.TAG, "printers: " + e);
        }
        return false;
    }

    private void startWatch(String base) {
        if (PrintWatch.running) return;
        if (!askedNotifications) {
            askedNotifications = true;
            askNotifications();
        }
        try {
            startForegroundService(new Intent(this, PrintWatch.class).putExtra(PrintWatch.BASE, base));
        } catch (RuntimeException e) {  // not allowed right now (e.g. app went to the background)
            Log.w(LocalServer.TAG, "PrintWatch", e);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        main.postDelayed(watchCheck, 3000);
    }

    @Override
    protected void onPause() {
        main.removeCallbacks(watchCheck);
        super.onPause();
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

    /** Start, slicer link, shared text or shared/opened files */
    private void handleIntent(Intent intent) {
        String open = intent != null ? intent.getStringExtra(OPEN) : null;
        if (open != null && open.startsWith("#/")) {
            // tapped notification: that page of the web app, if it's open on the same server
            String page = appPage();
            String base = intent.getStringExtra(OPEN_BASE);
            if (page != null && (base == null || origin(Uri.parse(page)).equals(base))) {
                web.loadUrl(strip(page) + open);
            } else if (web.getUrl() == null) {
                web.loadUrl(startUrl(null));
            }
            return;
        }
        List<Uri> files = Share.uris(intent);
        String text = files.isEmpty() ? Share.text(intent) : null;
        if (!files.isEmpty()) {
            receive(files);
        } else if (text != null) {
            // web app open: straight to "Open from link", otherwise through the start page (connects and forwards)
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
                    Log.w(LocalServer.TAG, "Share", e);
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
                else if (web.getUrl() == null) web.loadUrl(startUrl(null)); // the start page connects, then it goes on
            });
        });
    }

    /** Current page if it is the web app (server or local backend), otherwise null */
    private String appPage() {
        String cur = web.getUrl();
        if (cur == null || cur.startsWith(ORIGIN) || !(cur.startsWith("http://") || cur.startsWith("https://"))) return null;
        return Uri.parse(cur).getPath() != null && Uri.parse(cur).getPath().startsWith("/api/") ? null : cur;
    }

    /** Address without #… */
    private static String strip(String url) {
        int i = url.indexOf('#');
        return i < 0 ? url : url.substring(0, i);
    }

    /** Folder of the web app (without ?… and #…, with / at the end) */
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

    /** Start page; a slicer link (bambustudioopen://, prusaslicer://, orcaslicer://, snapmaker-orca://) goes along as ?open=… */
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
        // the start page would only forward again: like other apps, back once more to leave
        // (the server choice stays under More → About and on the sign-in page)
        WebBackForwardList h = web.copyBackForwardList();
        int i = h.getCurrentIndex();
        String cur = web.getUrl();
        boolean prevIsStart = i > 0 && cur != null && !cur.startsWith(ORIGIN)
                && h.getItemAtIndex(i - 1).getUrl().startsWith(ORIGIN + "/");
        if (!prevIsStart && web.canGoBack()) {
            backHintAt = 0;
            web.goBack();
            return;
        }
        long now = SystemClock.uptimeMillis();
        if (backHintAt != 0 && now - backHintAt < 2000) {
            backHintAt = 0;
            if (backHint != null) backHint.cancel();
            super.onBackPressed();
            return;
        }
        backHintAt = now;
        if (backHint != null) backHint.cancel();
        backHint = Toast.makeText(this, Notices.de(this) ? "Zum Beenden nochmal zurück" : "Press back again to exit",
                Toast.LENGTH_SHORT);
        backHint.show();
    }

    // --- MakerWorld sign-in ---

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

    /** Token to PUT /api/import/accounts/makerworld (checks it with Bambu), then reload the accounts */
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

    // --- Bridge to the start page ---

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
                // Orca is built into the app, a download is never needed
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

    // --- Loading and navigation ---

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
                // More → Accounts: "Sign in to MakerWorld" (only on tap, only from the web app)
                if ("makerworld-login".equals(u.getHost()) && req.hasGesture() && appPage() != null) openMakerWorldLogin();
                // More → Notifications: Android's notification settings of the app
                if ("notification-settings".equals(u.getHost()) && req.hasGesture() && appPage() != null) {
                    startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, getPackageName()));
                }
                return true;
            }
            if (scheme.equals("bambustudioopen") || scheme.equals("prusaslicer") || scheme.equals("orcaslicer")
                    || scheme.equals("snapmaker-orca")) {
                view.loadUrl(ORIGIN + "/index.html?open=" + Uri.encode(u.toString()));
                return true;
            }
            if (!scheme.equals("http") && !scheme.equals("https")) {
                external(u);
                return true;
            }
            // start page → server, local backend, switching back to the start page and pages of the same server
            // stay in the app; links to other sites (MakerWorld …) open in the browser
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
            // .3mf/.stl often have no matching MIME type: offer every file. The accept list would
            // otherwise arrive as EXTRA_MIME_TYPES and grey them out; the page checks the file itself.
            i.setType("*/*");
            i.removeExtra(Intent.EXTRA_MIME_TYPES);
            i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try {
                startActivityForResult(i, PICK);
            } catch (ActivityNotFoundException e) {
                picking = null;
                return false;
            }
            return true;
        }

        /** target=_blank and window.open: open in the browser */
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

    /** Downloads (e.g. timelapses) through the download manager, with the web app's sign-in */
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
