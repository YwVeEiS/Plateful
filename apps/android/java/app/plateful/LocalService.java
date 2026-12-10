package app.plateful;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;

/**
 * Foreground service while the local backend runs: notification "Plateful is running locally" with "Stop".
 * Without it Android soon kills the backend process when the app is in the background (running prints, timelapses).
 * It also keeps the DNS servers for the backend up to date (LocalServer.writeResolv) and holds a multicast lock:
 * without it Android drops SSDP/mDNS answers, and the printer search finds no Bambu printers and nothing via mDNS.
 */
public class LocalService extends Service {
    static final String STOP = "app.plateful.STOP";
    private static final String CHANNEL = "local";
    private ConnectivityManager.NetworkCallback net;
    private WifiManager.MulticastLock multicast;

    @Override
    public void onCreate() {
        super.onCreate();
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        net = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network n) {
                LocalServer.writeResolv(LocalService.this);
            }

            @Override
            public void onLinkPropertiesChanged(Network n, LinkProperties lp) {
                LocalServer.writeResolv(LocalService.this);
            }
        };
        if (cm != null) cm.registerDefaultNetworkCallback(net);
        WifiManager wifi = getApplicationContext().getSystemService(WifiManager.class);
        if (wifi != null) {
            multicast = wifi.createMulticastLock("plateful-discovery");
            multicast.setReferenceCounted(false);
            multicast.acquire();
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && STOP.equals(intent.getAction())) {
            LocalServer.stop();
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            return START_NOT_STICKY;
        }
        boolean de = getResources().getConfiguration().getLocales().get(0).getLanguage().equals("de");
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, de ? "Lokaler Modus" : "Local mode",
                NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, LocalService.class).setAction(STOP),
                PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle(de ? "Plateful läuft lokal" : "Plateful is running locally")
                .setContentText(de ? "Slicen und Drucker auf diesem Gerät" : "Slicing and printers on this device")
                .setContentIntent(open)
                .setOngoing(true)
                .addAction(new Notification.Action.Builder(null, de ? "Beenden" : "Stop", stop).build())
                .build();
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(1, n);
        }
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        if (cm != null && net != null) cm.unregisterNetworkCallback(net);
        if (multicast != null && multicast.isHeld()) multicast.release();
        LocalServer.stop();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
