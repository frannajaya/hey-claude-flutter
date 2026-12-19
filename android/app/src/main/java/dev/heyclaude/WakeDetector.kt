package dev.heyclaude

import kotlin.math.sqrt

/**
 * Energy-gated wake phrase detection (same logic as desktop/heyclaude.py).
 * Silence is never passed to the recognizer, which keeps idle CPU near zero.
 */
class WakeDetector(
    private val rec: Recognizer,
    phrases: List<String>,
    private val threshold: Int,
) {
    interface Recognizer {
        fun accept(pcm: ShortArray): Boolean
        fun result(): String
        fun partial(): String
        fun reset()
    }

    private val phrases = phrases.map { it.lowercase() }
    private val preroll = ArrayDeque<ShortArray>()
    private var active = false
    private var quietChunks = 0

    /** Feed one 100 ms chunk; returns true when the wake phrase was heard. */
    fun feed(chunk: ShortArray): Boolean {
        val loud = rms(chunk) >= threshold
        val pending: List<ShortArray>
        if (!active) {
            preroll.addLast(chunk)
            if (preroll.size > PREROLL_CHUNKS) preroll.removeFirst()
            if (!loud) return false
            active = true
            quietChunks = 0
            pending = preroll.toList()
            preroll.clear()
        } else {
            quietChunks = if (loud) 0 else quietChunks + 1
            pending = listOf(chunk)
        }

        val text = StringBuilder()
        for (c in pending) if (rec.accept(c)) text.append(rec.result())
        text.append(rec.partial())

        val heard = text.toString().lowercase().let { t -> phrases.any { it in t } }
        if (heard || quietChunks >= END_OF_UTTERANCE_CHUNKS) {
            rec.reset()
            active = false
        }
        return heard
    }

    companion object {
        const val PREROLL_CHUNKS = 5          // 0.5 s, so the start of "hey" isn't cut off
        const val END_OF_UTTERANCE_CHUNKS = 8 // 0.8 s of quiet

        fun rms(c: ShortArray): Double {
            if (c.isEmpty()) return 0.0
            var sum = 0.0
            for (s in c) sum += s.toDouble() * s
            return sqrt(sum / c.size)
        }
    }
}
