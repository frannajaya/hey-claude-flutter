package dev.heyclaude

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.media.ToneGenerator
import android.provider.Settings
import android.util.Log

/** Starts Claude's own voice input after the wake phrase. */
object Handoff {
    private const val TAG = "HeyClaude"

    fun run(context: Context, prefs: Prefs) {
        chime()
        val intent = intentFor(context, prefs)
        if (intent == null) {
            Log.w(TAG, "no app handles target '${prefs.target}'")
            return
        }
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
        // Opening an activity from the background needs "Display over other apps".
        // Without it, fall back to a heads-up notification the user can tap.
        if (Settings.canDrawOverlays(context)) {
            try {
                context.startActivity(intent)
                return
            } catch (e: Exception) {
                Log.w(TAG, "startActivity failed, using notification", e)
            }
        }
        notifyTapToTalk(context, intent)
    }

    fun intentFor(context: Context, prefs: Prefs): Intent? {
        val pm = context.packageManager
        if (prefs.target == "assistant") {
            for (action in listOf(Intent.ACTION_VOICE_COMMAND, Intent.ACTION_ASSIST)) {
                val i = Intent(action)
                if (i.resolveActivity(pm) != null) return i
            }
        }
        return pm.getLaunchIntentForPackage(prefs.claudePackage)
    }

    private fun chime() {
        try {
            ToneGenerator(AudioManager.STREAM_NOTIFICATION, 80).apply {
                startTone(ToneGenerator.TONE_PROP_BEEP2, 150)
                Thread.sleep(200)
                release()
            }
        } catch (_: Exception) {
        }
    }

    private fun notifyTapToTalk(context: Context, intent: Intent) {
        val pi = PendingIntent.getActivity(context, 1, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notifications.builder(context, Notifications.ALERT_CHANNEL)
            .setContentTitle("Hey Claude")
            .setContentText("Tap to talk to Claude")
            .setContentIntent(pi)
            .setAutoCancel(true)
            .setTimeoutAfter(15_000)
            .build()
        context.getSystemService(NotificationManager::class.java).notify(2, n)
    }
}
