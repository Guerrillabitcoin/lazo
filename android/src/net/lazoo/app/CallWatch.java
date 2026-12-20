package net.lazoo.app;

import android.content.Context;
import android.media.AudioManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

/**
 * App 4: detecta una llamada (teléfono, Telegram, WhatsApp u otras) mirando el modo
 * de audio del sistema (MODE_RINGTONE, MODE_IN_CALL, MODE_IN_COMMUNICATION).
 * No pide permiso de teléfono, contactos, SMS ni registro de llamadas.
 * Un recado de voz suele quedarse en MODE_NORMAL, así que no cuenta como llamada.
 * La señal tiene que mantenerse un instante para no disparar un blip.
 */
public final class CallWatch {
    public interface Emitter {
        void emit(boolean on);
    }

    static final int HOLD_MS = 700;
    static final int POLL_MS = 400;
    static final int BEAT_MS = 5000;

    final AudioManager am;
    final Handler handler = new Handler(Looper.getMainLooper());
    Emitter emitter;
    boolean started;
    boolean lastSent;
    boolean haveSent;
    Boolean pending;
    long pendingAt;
    long lastBeat;

    public CallWatch(Context ctx, Emitter emitter) {
        this.am = (AudioManager) ctx.getApplicationContext().getSystemService(Context.AUDIO_SERVICE);
        this.emitter = emitter;
    }

    public void setEmitter(Emitter emitter) {
        this.emitter = emitter;
    }

    public void start() {
        if (started || am == null) return;
        started = true;
        if (Build.VERSION.SDK_INT >= 31) {
            try {
                am.addOnModeChangedListener(r -> handler.post(r), mode -> tick());
            } catch (Exception e) {
                // queda el sondeo
            }
        }
        handler.post(this::tick);
    }

    public void stop() {
        started = false;
        handler.removeCallbacksAndMessages(null);
    }

    void tick() {
        if (!started || am == null) return;
        try {
            int mode = am.getMode();
            boolean now = mode == AudioManager.MODE_RINGTONE
                    || mode == AudioManager.MODE_IN_CALL
                    || mode == AudioManager.MODE_IN_COMMUNICATION;
            long t = SystemClock.elapsedRealtime();
            if (pending == null || pending != now) {
                pending = now;
                pendingAt = t;
            }
            boolean estable = (t - pendingAt) >= HOLD_MS;
            if (estable && (!haveSent || now != lastSent)) {
                lastSent = now;
                haveSent = true;
                lastBeat = t;
                if (emitter != null) emitter.emit(now);
            } else if (estable && now && haveSent && lastSent && t - lastBeat >= BEAT_MS) {
                lastBeat = t;
                if (emitter != null) emitter.emit(true);
            }
        } catch (Exception e) {
            // nada
        }
        handler.postDelayed(this::tick, POLL_MS);
    }
}
