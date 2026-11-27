package net.lazoo.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

/**
 * App 4: mantiene LaZoo despierto en el bolsillo, con el Wi-Fi, para avisar al PC
 * si te llaman. No usa el micrófono ni lee contactos. El aviso es silencioso.
 */
public class LlamadaService extends Service {
    static final String CHANNEL = "lazoo-llamada";
    static final int NOTE = 80;

    PowerManager.WakeLock wake;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && "parar".equals(intent.getAction())) {
            holdWake(false);
            if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE);
            else stopForeground(true);
            stopSelf();
            return START_NOT_STICKY;
        }
        Notification n = nota();
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(NOTE, n);
        }
        holdWake(true);
        return START_STICKY;
    }

    Notification nota() {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        Notification.Builder b;
        if (Build.VERSION.SDK_INT >= 26) {
            if (nm != null) {
                NotificationChannel ch = new NotificationChannel(CHANNEL, "Llamadas", NotificationManager.IMPORTANCE_LOW);
                ch.setDescription("Avisa al PC para pausar YouTube y la música si te llaman. Sin micrófono ni contactos.");
                ch.setSound(null, null);
                ch.enableVibration(false);
                nm.createNotificationChannel(ch);
            }
            b = new Notification.Builder(this, CHANNEL);
        } else {
            b = new Notification.Builder(this).setPriority(Notification.PRIORITY_LOW);
        }
        Intent open = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(this, 1, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        b.setSmallIcon(R.drawable.ic_notif)
                .setContentTitle("LaZoo está conectado")
                .setContentText("Si te llaman, el PC pausará YouTube y la música.")
                .setOngoing(true).setOnlyAlertOnce(true).setContentIntent(pi)
                .setCategory(Notification.CATEGORY_SERVICE);
        if (Build.VERSION.SDK_INT >= 21) b.setVisibility(Notification.VISIBILITY_SECRET);
        return b.build();
    }

    @SuppressWarnings("deprecation")
    void holdWake(boolean on) {
        try {
            if (on) {
                if (wake == null) {
                    PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                    if (pm == null) return;
                    wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "LaZoo:llamada");
                    wake.setReferenceCounted(false);
                }
                if (!wake.isHeld()) wake.acquire();
            } else if (wake != null && wake.isHeld()) {
                wake.release();
            }
        } catch (Exception e) {
            // sigue sin el bloqueo
        }
    }

    @Override
    public void onDestroy() {
        holdWake(false);
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
