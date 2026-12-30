package app.plateful;

import android.content.Context;
import android.content.Intent;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.util.Log;

import java.io.File;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URL;
import java.security.SecureRandom;
import java.util.Map;
import java.util.TimeZone;

/**
 * Local mode: start the Plateful backend (Python) in its own process, on 127.0.0.1 only, like the
 * desktop app (apps/tauri/src-tauri/src/local.rs). Python and Orca run with a bundled glibc through
 * its loader (libold.so), see apps/android/README.md. While it runs, LocalService keeps the app
 * in the foreground with a notification so Android doesn't kill the process.
 */
final class LocalServer {
    static final String TAG = "Plateful";
    /** Fixed port so the web app's settings (localStorage per address) are kept; taken → free port */
    static final int PORT = 38321;

    static final class Started {
        final int port;
        final String key;

        Started(int port, String key) {
            this.port = port;
            this.key = key;
        }
    }

    private static Process process;
    private static Started running;

    static synchronized Started start(Context ctx) throws Exception {
        Context c = ctx.getApplicationContext();
        if (process != null && process.isAlive() && healthy(running.port)) return running;
        stop();
        Runtime rt = Runtime.prepare(c);
        File data = new File(c.getFilesDir(), "local");
        data.mkdirs();
        int port = freePort();
        String key = randomKey();
        writeResolv(c);

        String nat = rt.nativeDir;
        String r = rt.root.getPath();
        // Python's own libraries (p) first: Orca's libexpat is too old for pyexpat (#160). Orca itself only gets o.
        ProcessBuilder pb = new ProcessBuilder(nat + "/libold.so", "--library-path", r + "/p:" + r + "/o",
                nat + "/libpython.so", r + "/backend/local_main.py")
                .directory(data).redirectErrorStream(true).redirectOutput(new File(data, "server.log"));
        Map<String, String> e = pb.environment();
        e.put("HOME", data.getPath());
        e.put("TMPDIR", c.getCacheDir().getPath());
        // not C.UTF-8: the bundled glibc has no locale files, Orca then aborts right away
        // ("locale::facet::_S_create_c_locale name not valid"). Python stays on UTF-8 through PYTHONUTF8.
        e.put("LANG", "C");
        e.put("PYTHONUTF8", "1");
        e.put("PYTHONHOME", r + "/py");
        e.put("PYTHONPATH", r + "/backend:" + r + "/py/site");
        e.put("PYTHONPYCACHEPREFIX", new File(c.getCacheDir(), "pyc").getPath());
        e.put("SSL_CERT_FILE", r + "/py/site/certifi/cacert.pem");
        e.put("TZDIR", r + "/zoneinfo");
        e.put("TZ", TimeZone.getDefault().getID());
        e.put("PLATEFUL_RESOLV", resolvFile(c).getPath());
        e.put("DATA_DIR", data.getPath());
        e.put("STATIC_DIR", r + "/web");
        e.put("ORCA_PREFIX", "[\"" + nat + "/libold.so\",\"--library-path\",\"" + r + "/o\"]");
        e.put("ORCA_BIN", nat + "/liborca.so");
        e.put("ORCA_PROFILES", r + "/profiles");
        e.put("ORCA_VERSION", BuildInfo.ORCA_VERSION);
        e.put("PLATEFUL_VERSION", BuildInfo.VERSION);
        e.put("PLATEFUL_LOCAL_KEY", key);
        e.put("PLATEFUL_LOCAL_PORT", String.valueOf(port));
        e.put("PLATEFUL_PARENT_PID", String.valueOf(android.os.Process.myPid()));
        e.put("SLICE_PARALLEL", "1");

        c.startForegroundService(new Intent(c, LocalService.class));
        Process p = pb.start();
        long deadline = System.currentTimeMillis() + 120_000;
        while (!healthy(port)) {
            if (!p.isAlive()) {
                String log = Runtime.read(new File(data, "server.log"));
                Log.e(TAG, "Backend beendet: " + log);
                c.stopService(new Intent(c, LocalService.class));
                throw new IOException("exited " + p.exitValue() + ": " + tail(log));
            }
            if (System.currentTimeMillis() > deadline) {
                p.destroy();
                c.stopService(new Intent(c, LocalService.class));
                throw new IOException("timeout");
            }
            Thread.sleep(300);
        }
        process = p;
        running = new Started(port, key);
        Log.i(TAG, "Backend running on port " + port);
        return running;
    }

    static synchronized boolean isRunning() {
        return process != null && process.isAlive();
    }

    static synchronized void stop() {
        if (process != null) {
            process.destroy();
            try {
                process.waitFor();
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
        process = null;
        running = null;
    }

    static File resolvFile(Context c) {
        return new File(c.getFilesDir(), "resolv.conf");
    }

    /** DNS servers of the current network for the backend (backend/app/android_dns.py) */
    static void writeResolv(Context c) {
        StringBuilder sb = new StringBuilder("# written by the app (LocalServer.writeResolv)\n");
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        Network n = cm == null ? null : cm.getActiveNetwork();
        LinkProperties lp = n == null ? null : cm.getLinkProperties(n);
        if (lp != null) {
            for (InetAddress a : lp.getDnsServers()) sb.append("nameserver ").append(a.getHostAddress()).append('\n');
        }
        try {
            Runtime.write(resolvFile(c), sb.toString());
        } catch (IOException e) {
            Log.w(TAG, "resolv.conf: " + e);
        }
    }

    private static boolean healthy(int port) {
        try {
            HttpURLConnection h = (HttpURLConnection) new URL("http://127.0.0.1:" + port + "/api/health").openConnection();
            h.setConnectTimeout(500);
            h.setReadTimeout(2000);
            int code = h.getResponseCode();
            h.disconnect();
            return code == 200;
        } catch (IOException e) {
            return false;
        }
    }

    private static int freePort() throws IOException {
        for (int p : new int[] {PORT, 0}) {
            try (ServerSocket s = new ServerSocket()) {
                s.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), p));
                return s.getLocalPort();
            } catch (IOException ignored) {
                // belegt
            }
        }
        throw new IOException("no_port");
    }

    private static String randomKey() {
        byte[] b = new byte[32];
        new SecureRandom().nextBytes(b);
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format("%02x", x));
        return sb.toString();
    }

    private static String tail(String s) {
        return s.length() > 600 ? s.substring(s.length() - 600) : s;
    }
}
