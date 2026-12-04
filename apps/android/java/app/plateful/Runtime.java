package app.plateful;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.system.ErrnoException;
import android.system.Os;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Set up the runtime of local mode in the app data folder (files/rt).
 *
 * Programs and libraries are lib*.so files in the app's lib folder (only there may an app run code,
 * see apps/android/runtime/pack.py). Here links under their real names are added (rt/o, rt/p, and the
 * Python extensions in the Python tree) plus the unpacked assets (Python library, backend, web app, profiles,
 * Orca test models, time zones). Both are recreated after every update: the lib folder then has a new path.
 */
final class Runtime {
    final File root;
    final String nativeDir;

    private Runtime(File root, String nativeDir) {
        this.root = root;
        this.nativeDir = nativeDir;
    }

    static synchronized Runtime prepare(Context c) throws IOException {
        File root = new File(c.getFilesDir(), "rt");
        String nat = c.getApplicationInfo().nativeLibraryDir;
        String stamp = stamp(c) + "\n" + nat;
        File mark = new File(root, ".ready");
        if (mark.isFile() && read(mark).equals(stamp)) return new Runtime(root, nat);

        deleteTree(root);
        if (!root.mkdirs()) throw new IOException("mkdir " + root);
        for (String[] z : new String[][] {
                {"py.zip", "py"}, {"backend.zip", "backend"}, {"web.zip", "web"},
                {"profiles.zip", "profiles"}, {"handy_models.zip", "handy_models"}, {"zoneinfo.zip", "zoneinfo"}}) {
            unzip(c, z[0], new File(root, z[1]));
        }
        try (BufferedReader r = new BufferedReader(new InputStreamReader(c.getAssets().open("libmap.txt"),
                StandardCharsets.UTF_8))) {
            String line;
            while ((line = r.readLine()) != null) {
                int tab = line.indexOf('\t');
                if (tab < 0) continue;
                File dst = new File(root, line.substring(tab + 1));
                File parent = dst.getParentFile();
                if (parent != null) parent.mkdirs();
                try {
                    Os.symlink(nat + "/" + line.substring(0, tab), dst.getPath());
                } catch (ErrnoException e) {
                    throw new IOException("symlink " + dst + ": " + e.getMessage());
                }
            }
        }
        write(mark, stamp);
        return new Runtime(root, nat);
    }

    /** Version of the app (update = set up again) */
    private static String stamp(Context c) {
        try {
            PackageInfo p = c.getPackageManager().getPackageInfo(c.getPackageName(), 0);
            return p.getLongVersionCode() + "@" + p.lastUpdateTime;
        } catch (Exception e) {
            return "0";
        }
    }

    private static void unzip(Context c, String asset, File dir) throws IOException {
        String base = dir.getCanonicalPath() + File.separator;
        try (ZipInputStream z = new ZipInputStream(new BufferedInputStream(c.getAssets().open(asset), 1 << 16))) {
            ZipEntry e;
            byte[] buf = new byte[1 << 16];
            while ((e = z.getNextEntry()) != null) {
                File f = new File(dir, e.getName());
                if (!f.getCanonicalPath().startsWith(base)) throw new IOException("zip path " + e.getName());
                if (e.isDirectory()) {
                    f.mkdirs();
                    continue;
                }
                File parent = f.getParentFile();
                if (parent != null) parent.mkdirs();
                try (OutputStream out = new FileOutputStream(f)) {
                    int n;
                    while ((n = z.read(buf)) > 0) out.write(buf, 0, n);
                }
            }
        }
    }

    static String read(File f) {
        try {
            return new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8);
        } catch (IOException e) {
            return "";
        }
    }

    static void write(File f, String s) throws IOException {
        File tmp = new File(f.getPath() + ".tmp");
        try (OutputStream out = new FileOutputStream(tmp)) {
            out.write(s.getBytes(StandardCharsets.UTF_8));
        }
        if (!tmp.renameTo(f)) throw new IOException("rename " + f);
    }

    /** Delete a folder without following links */
    static void deleteTree(File f) {
        if (f.isDirectory() && !Files.isSymbolicLink(f.toPath())) {
            File[] list = f.listFiles();
            if (list != null) for (File x : list) deleteTree(x);
        }
        f.delete();
    }
}
