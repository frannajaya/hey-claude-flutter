package dev.heyclaude

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView

/** One settings screen, built in code (no layout XML, no AndroidX) to keep the app tiny. */
class MainActivity : Activity() {
    companion object {
        const val EXTRA_START = "start"
        private const val REQ_PERMS = 1
    }

    private lateinit var prefs: Prefs
    private lateinit var toggle: Switch
    private lateinit var status: TextView
    private var updating = false // ignore switch callbacks we cause ourselves
    private var wantOn = false   // turn on once permissions are granted

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        Notifications.createChannels(this)

        val pad = (16 * resources.displayMetrics.density).toInt()
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        fun text(s: String, size: Float = 15f) = TextView(this).apply {
            text = s; textSize = size; setPadding(0, pad / 2, 0, pad / 2)
        }
        fun button(s: String, onClick: () -> Unit) = Button(this).apply { text = s; setOnClickListener { onClick() } }

        col.addView(text("Hey Claude", 26f))
        col.addView(text("Say “Hey Claude” and Claude starts listening. Detection runs on the phone; no audio leaves it until Claude opens."))

        toggle = Switch(this).apply {
            text = "Listen for “Hey Claude”"
            textSize = 18f
            gravity = Gravity.CENTER_VERTICAL
            setOnCheckedChangeListener { _, on ->
                if (updating) return@setOnCheckedChangeListener
                if (on) turnOn() else { wantOn = false; WakeService.stop(this@MainActivity); refresh() }
            }
        }
        col.addView(toggle)
        status = text("")
        col.addView(status)

        col.addView(text("When I hear it, open:", 17f))
        val group = RadioGroup(this)
        val assistant = RadioButton(this).apply { id = 1; text = "Default assistant (set Claude as your digital assistant)" }
        val app = RadioButton(this).apply { id = 2; text = "The Claude app" }
        group.addView(assistant); group.addView(app)
        group.check(if (prefs.target == "assistant") 1 else 2)
        group.setOnCheckedChangeListener { _, id -> prefs.target = if (id == 1) "assistant" else "app" }
        col.addView(group)

        col.addView(text("Setup", 17f))
        col.addView(button("1. Allow microphone & notifications") { requestPerms() })
        col.addView(button("2. Allow opening Claude from the background") {
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
        })
        col.addView(button("3. Set Claude as default digital assistant") {
            startActivity(Intent(Settings.ACTION_VOICE_INPUT_SETTINGS))
        })
        col.addView(button("4. Don't let battery saver stop it") {
            startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        })
        col.addView(text("Some phone brands still kill background apps; see dontkillmyapp.com for yours. " +
            "You can also add the Hey Claude tile to Quick Settings for one-tap on/off.", 13f))

        setContentView(ScrollView(this).apply { addView(col) })
        if (intent?.getBooleanExtra(EXTRA_START, false) == true) turnOn()
    }

    override fun onResume() {
        super.onResume()
        // The system may have killed the service; we're in the foreground now, so restart it.
        if (prefs.enabled && !WakeService.isRunning) turnOn() else refresh()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra(EXTRA_START, false)) turnOn()
    }

    private fun turnOn() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            wantOn = true
            requestPerms()
            refresh()
            return
        }
        wantOn = false
        WakeService.start(this)
        refresh()
    }

    private fun requestPerms() {
        val perms = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) perms += Manifest.permission.POST_NOTIFICATIONS
        requestPermissions(perms.toTypedArray(), REQ_PERMS)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val micGranted = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        if (wantOn && micGranted) turnOn() else { wantOn = false; refresh() }
    }

    private fun refresh() {
        updating = true
        toggle.isChecked = prefs.enabled
        updating = false
        val missing = buildList {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) add("microphone")
            if (!Settings.canDrawOverlays(this@MainActivity)) add("background opening (you'll get a tap-to-talk notification instead)")
            if (Handoff.intentFor(this@MainActivity, prefs) == null) add("Claude app not found")
        }
        status.text = if (missing.isEmpty()) "Ready." else "Missing: " + missing.joinToString("; ")
    }
}
