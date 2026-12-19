package dev.heyclaude

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeDetectorTest {
    private val silent = ShortArray(1600)
    private val loud = ShortArray(1600) { if (it % 2 == 0) 3000 else -3000 }

    /** Pretends to recognize [text] once it has seen [after] chunks. */
    private class FakeRec(val text: String, val after: Int = 3) : WakeDetector.Recognizer {
        var seen = 0
        var resets = 0
        override fun accept(pcm: ShortArray): Boolean { seen++; return false }
        override fun result() = """{"text": ""}"""
        override fun partial() = """{"partial": "${if (seen >= after) text else ""}"}"""
        override fun reset() { seen = 0; resets++ }
    }

    @Test fun silenceIsNeverDecoded() {
        val rec = FakeRec("hey claude")
        val d = WakeDetector(rec, listOf("hey claude"), 400)
        repeat(100) { assertFalse(d.feed(silent)) }
        assertEquals(0, rec.seen)
    }

    @Test fun wakePhraseIsDetected() {
        val d = WakeDetector(FakeRec("hey claude"), listOf("Hey Claude"), 400)
        assertEquals(listOf(false, false, true), List(3) { d.feed(loud) })
    }

    @Test fun otherSpeechResetsAfterQuiet() {
        val rec = FakeRec("[unk]")
        val d = WakeDetector(rec, listOf("hey claude"), 400)
        repeat(10) { assertFalse(d.feed(loud)) }
        repeat(10) { assertFalse(d.feed(silent)) }
        assertTrue(rec.resets >= 1)
    }

    @Test fun rms() {
        assertEquals(0.0, WakeDetector.rms(silent), 0.0)
        assertEquals(3000.0, WakeDetector.rms(loud), 0.01)
    }
}
