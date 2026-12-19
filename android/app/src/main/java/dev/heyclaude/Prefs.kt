package dev.heyclaude

import android.content.Context

/** User settings, stored in plain SharedPreferences (nothing secret here). */
class Prefs(context: Context) {
    private val p = context.getSharedPreferences("hey-claude", Context.MODE_PRIVATE)

    /** "assistant" = the phone's default digital assistant (set Claude as default), "app" = open the Claude app. */
    var target: String
        get() = p.getString("target", "assistant")!!
        set(v) = p.edit().putString("target", v).apply()

    var claudePackage: String
        get() = p.getString("package", "com.anthropic.claude")!!
        set(v) = p.edit().putString("package", v).apply()

    var phrases: List<String>
        get() = p.getString("phrases", "hey claude")!!.split(",").map { it.trim().lowercase() }.filter { it.isNotEmpty() }
        set(v) = p.edit().putString("phrases", v.joinToString(",")).apply()

    /** RMS level that counts as sound; below it audio is never decoded. */
    var threshold: Int
        get() = p.getInt("threshold", 400)
        set(v) = p.edit().putInt("threshold", v).apply()

    /** Seconds the mic is released after a handoff so Claude can use it. */
    var pauseSeconds: Int
        get() = p.getInt("pause", 8)
        set(v) = p.edit().putInt("pause", v).apply()

    var enabled: Boolean
        get() = p.getBoolean("enabled", false)
        set(v) = p.edit().putBoolean("enabled", v).apply()
}
