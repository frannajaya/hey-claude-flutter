package dev.heyclaude

import android.Manifest
import android.annotation.SuppressLint
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Build
import android.os.IBinder
import android.util.Log
import org.json.JSONArray
import org.vosk.Model
import org.vosk.Recognizer
import org.vosk.android.StorageService
import kotlin.concurrent.thread

/** Foreground service (type "microphone") that listens for the wake phrase. */
class WakeService : Service() {
    companion object {
        private const val TAG = "HeyClaude"
        private const val ACTION_STOP = "dev.heyclaude.STOP"
        private const val RATE = 16000
        private const val FRAMES = RATE / 10 // 100 ms

        @Volatile
        var isRunning = false
            private set

        fun start(context: Context) {
            Prefs(context).enabled = true
            context.startForegroundService(Intent(context, WakeService::class.java))
        }

        fun stop(context: Context) {
            Prefs(context).enabled = false
            context.stopService(Intent(context, WakeService::class.java))
        }
    }

    @Volatile
    private var running = false
    private var worker: Thread? = null
    private var model: Model? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            Prefs(this).enabled = false
            stopSelf()
            return START_NOT_STICKY
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            stopSelf()
            return START_NOT_STICKY
        }
        Notifications.createChannels(this)
        if (Build.VERSION.SDK_INT >= 30) {
            startForeground(1, buildNotification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } else {
            startForeground(1, buildNotification())
        }
        isRunning = true
        if (worker == null && model == null) {
            StorageService.unpack(this, "model-en-us", "model",
                { m -> model = m; startWorker(m) },
                { e -> Log.e(TAG, "could not unpack the Vosk model", e); stopSelf() })
        }
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        isRunning = false
        worker?.join(1000)
        worker = null
        model?.close()
        model = null
        super.onDestroy()
    }

    private fun startWorker(m: Model) {
        running = true
        worker = thread(name = "hey-claude-wake") { listen(m) }
    }

    @SuppressLint("MissingPermission") // checked in onStartCommand
    private fun listen(m: Model) {
        val prefs = Prefs(this)
        val grammar = JSONArray(prefs.phrases + "[unk]").toString()
        val vosk = Recognizer(m, RATE.toFloat(), grammar)
        val rec = object : WakeDetector.Recognizer {
            override fun accept(pcm: ShortArray) = vosk.acceptWaveForm(pcm, pcm.size)
            override fun result(): String = vosk.result
            override fun partial(): String = vosk.partialResult
            override fun reset() = vosk.reset()
        }
        val buf = ShortArray(FRAMES)
        val minBuf = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)

        while (running) {
            val detector = WakeDetector(rec, prefs.phrases, prefs.threshold)
            val audio = AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuf, FRAMES * 4)
            )
            var triggered = false
            try {
                audio.startRecording()
                while (running && !triggered) {
                    val n = audio.read(buf, 0, FRAMES)
                    if (n > 0) triggered = detector.feed(buf.copyOf(n))
                }
            } catch (e: Exception) {
                Log.e(TAG, "mic error", e)
                Thread.sleep(2000) // mic busy (e.g. a call); try again
            } finally {
                audio.release()
            }
            if (triggered) {
                Log.i(TAG, "wake phrase detected")
                Handoff.run(this, prefs)
                // Give the mic to Claude for a while; if Claude still holds it after that,
                // Android just hands us silence, which costs nothing.
                Thread.sleep(prefs.pauseSeconds * 1000L)
            }
        }
        vosk.close()
    }

    private fun buildNotification() = Notifications.builder(this, Notifications.SERVICE_CHANNEL)
        .setContentTitle("Listening for “Hey Claude”")
        .setContentText("Tap to open settings")
        .setOngoing(true)
        .setContentIntent(
            PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        )
        .addAction(
            android.app.Notification.Action.Builder(
                null, "Stop",
                PendingIntent.getService(
                    this, 0, Intent(this, WakeService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE
                )
            ).build()
        )
        .build()
}
