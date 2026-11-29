package com.past9.phoneaos

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.dp
import com.past9.phoneaos.jarvis.EmotionalOrb
import com.past9.phoneaos.jarvis.OperationalState
import com.past9.phoneaos.jarvis.OrbPhysics
import com.past9.phoneaos.jarvis.OrbMood
import com.past9.phoneaos.jarvis.OrbQuality
import com.past9.phoneaos.jarvis.orbStateFor
import com.past9.phoneaos.ui.screens.OrbScreen
import com.past9.phoneaos.ui.theme.AppTheme
import com.past9.phoneaos.voice.AudioMeter
import kotlin.math.PI
import kotlin.math.sin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * The orb is drawn from real signals, so these tests pin the two things that can silently
 * break: the mapping from app state to orb state, and the loudness maths that drives it.
 * The drawing itself is only checked for "renders every state without failing" — pixel
 * expectations would test the renderer, not the behaviour.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w390dp-h1900dp-port-night-xxhdpi")
class OrbTest {
    @get:Rule val rule = createComposeRule()

    @Test
    fun `every operational state draws`() {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) {
                Column { OperationalState.entries.forEach { EmotionalOrb(state = it, size = 32.dp, quality = OrbQuality.PERFORMANCE) } }
            }
        }
        rule.mainClock.advanceTimeBy(1200)
        rule.waitForIdle()
    }

    @Test
    fun `the screen names its state and its line`() {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) {
                OrbScreen(
                    state = OperationalState.LISTENING, detail = "Tap to stop listening",
                    listening = true, speaking = false, level = 0.4f,
                    onClose = {}, onMic = {},
                )
            }
        }
        rule.mainClock.advanceTimeBy(400)
        rule.onNodeWithText("LISTENING").assertExists()
        rule.onNodeWithText("Tap to stop listening").assertExists()
    }

    @Test
    fun `tapping the orb toggles the microphone and holding it leaves`() {
        var mic = 0
        var closed = 0
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) {
                OrbScreen(
                    state = OperationalState.STANDBY, detail = "Tap the orb to speak",
                    listening = false, speaking = false, level = 0f,
                    onClose = { closed++ }, onMic = { mic++ },
                )
            }
        }
        rule.mainClock.advanceTimeBy(400)
        rule.onNodeWithContentDescription("JARVIS orb").performClick()
        assertEquals(1, mic)
        rule.onNodeWithContentDescription("JARVIS orb").performTouchInput { longClick() }
        assertEquals(1, closed)
    }

    @Test
    fun `each of the four moods draws`() {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) {
                Column { OrbMood.entries.forEach { EmotionalOrb(state = OperationalState.STANDBY, mood = it, size = 40.dp, quality = OrbQuality.PERFORMANCE) } }
            }
        }
        rule.mainClock.advanceTimeBy(1600)
        rule.waitForIdle()
    }

    @Test
    fun `a state change mid-flight keeps the orb drawing`() {
        var mood by mutableStateOf(OrbMood.IDLE)
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) { EmotionalOrb(state = OperationalState.STANDBY, mood = mood, size = 80.dp, quality = OrbQuality.PERFORMANCE) }
        }
        rule.mainClock.advanceTimeBy(500)
        mood = OrbMood.LISTENING
        rule.mainClock.advanceTimeBy(400)
        mood = OrbMood.THINKING
        rule.mainClock.advanceTimeBy(400)
        mood = OrbMood.SPEAKING
        rule.mainClock.advanceTimeBy(900)
        rule.waitForIdle()
    }

    @Test
    fun `listening beats speaking beats working beats standby`() {
        assertEquals(OperationalState.LISTENING, orbStateFor(dictating = true, speaking = true, working = true, helpers = 2))
        assertEquals(OperationalState.SPEAKING, orbStateFor(dictating = false, speaking = true, working = true, helpers = 2))
        assertEquals(OperationalState.EXECUTING, orbStateFor(dictating = false, speaking = false, working = true, helpers = 2))
        assertEquals(OperationalState.THINKING, orbStateFor(dictating = false, speaking = false, working = true, helpers = 0))
        assertEquals(OperationalState.STANDBY, orbStateFor(dictating = false, speaking = false, working = false, helpers = 0))
    }
}

/** The four animation states: what each means, and that they stay distinguishable. */
class OrbMoodTest {
    @Test
    fun `all fifteen operational states fold onto four moods`() {
        val moods = OperationalState.entries.map { OrbMood.of(it) }.toSet()
        assertEquals(4, moods.size)
        assertEquals(OperationalState.entries.size, OperationalState.entries.count { OrbMood.of(it) in moods })
    }

    @Test
    fun `the four states read differently`() {
        // Listening leans in: bigger and brighter than idle.
        assertTrue(OrbMood.LISTENING.energy > OrbMood.IDLE.energy)
        assertTrue(OrbMood.LISTENING.motes > OrbMood.IDLE.motes)
        // Thinking moves inside, not outside: fastest circulation, quieter ripples.
        assertTrue(OrbMood.THINKING.circulation > OrbMood.LISTENING.circulation)
        assertTrue(OrbMood.THINKING.circulation > OrbMood.SPEAKING.circulation)
        assertTrue(OrbMood.THINKING.rippleRate < OrbMood.LISTENING.rippleRate)
        // Speaking is the most expressive: strongest brightness variation and breathing.
        assertTrue(OrbMood.SPEAKING.shimmer > OrbMood.THINKING.shimmer)
        assertTrue(OrbMood.SPEAKING.breath > OrbMood.IDLE.breath)
        assertTrue(OrbMood.SPEAKING.energy > OrbMood.LISTENING.energy)
    }

    @Test
    fun `the app signals choose the state`() {
        assertEquals(OrbMood.LISTENING, OrbMood.forSignals(dictating = true, speaking = false, working = false, helpers = 0))
        assertEquals(OrbMood.SPEAKING, OrbMood.forSignals(dictating = false, speaking = true, working = false, helpers = 0))
        assertEquals(OrbMood.THINKING, OrbMood.forSignals(dictating = false, speaking = false, working = true, helpers = 0))
        assertEquals(OrbMood.IDLE, OrbMood.forSignals(dictating = false, speaking = false, working = false, helpers = 0))
    }

    @Test
    fun `every mood stays inside the physical limits`() {
        for (mood in OrbMood.entries) {
            assertTrue("energy ${mood.energy}", mood.energy in 0f..1f)
            assertTrue("breath ${mood.breath}", mood.breath in 0f..0.2f)
            assertTrue("circulation ${mood.circulation}", mood.circulation in 0f..1f)
            assertTrue("ripple ${mood.rippleRate}", mood.rippleRate > 0f)
            assertTrue("shimmer ${mood.shimmer}", mood.shimmer in 0f..1f)
            assertTrue("motes ${mood.motes}", mood.motes in 0f..1f)
        }
    }
}

/** The geometry and the audio maths, without a canvas. */
class OrbPhysicsTest {
    @Test
    fun `the core grows with energy and loudness, within its limits`() {
        val quiet = OrbPhysics.coreFraction(energy = 0f, level = 0f, pulse = 1f)
        val excited = OrbPhysics.coreFraction(energy = 1f, level = 1f, pulse = 1f)
        assertTrue("excited core should be larger: $quiet vs $excited", excited > quiet)
        assertEquals(0.30f, quiet, 0.001f)
        for (energy in 0..10) for (level in 0..10) {
            val f = OrbPhysics.coreFraction(energy / 10f, level / 10f, 1.05f)
            assertTrue("fraction out of range: $f", f in 0.24f * 0.9f..0.47f * 1.1f)
        }
    }

    @Test
    fun `ripples sweep zero to one and louder rings travel further`() {
        for (i in 0 until 3) for (step in 0..10) {
            val f = OrbPhysics.ripple(step / 10f, i, 3, 0.5f)
            assertTrue("ripple out of range: $f", f in 0f..1f)
        }
        val quiet = OrbPhysics.ripple(0.5f, 0, 3, 0f)
        val loud = OrbPhysics.ripple(0.5f, 0, 3, 1f)
        assertTrue("loud ring should be ahead: $quiet vs $loud", loud > quiet)
    }

    @Test
    fun `breathing and brightness stay bounded and follow their inputs`() {
        assertEquals(1f, OrbPhysics.breathing(depth = 0f, phase = 1f), 0.0001f)
        for (depth in listOf(0.02f, 0.06f)) {
            val up = OrbPhysics.breathing(depth, phase = 1f)
            val down = OrbPhysics.breathing(depth, phase = -1f)
            assertTrue("breath should stay near 1: $up / $down", up in 0.85f..1.15f && down in 0.85f..1.15f)
            assertTrue("breathing should rise then fall: $up / $down", up > down)
        }
        assertTrue(OrbPhysics.brightness(0.30f, 1f) > OrbPhysics.brightness(0.05f, 1f))
        for (shimmer in listOf(0f, 0.5f, 1f)) {
            for (phase in listOf(-1f, 0f, 1f)) {
                val b = OrbPhysics.brightness(shimmer, phase)
                assertTrue("brightness out of range: $b", b in 0.72f..1.28f)
            }
        }
    }

    @Test
    fun `motes travel further as time and energy increase`() {
        val start = OrbPhysics.particleAngle(base = 0f, t = 0f, speed = 1f, energy = 0.5f)
        val later = OrbPhysics.particleAngle(base = 0f, t = 0.25f, speed = 1f, energy = 0.5f)
        val faster = OrbPhysics.particleAngle(base = 0f, t = 0.25f, speed = 1f, energy = 1f)
        assertTrue(later > start)
        assertTrue(faster > later)
    }
}

/** The playback analysis that feeds the orb while JARVIS speaks. */
class AudioMeterTest {
    private fun silence(n: Int) = ByteArray(n) { 128.toByte() }

    @Test
    fun `silence is zero`() {
        val frame = AudioMeter.analyse(silence(512))
        assertEquals(0f, frame.level, 0.0001f)
        assertEquals(0f, frame.high, 0.0001f)
    }

    @Test
    fun `a loud square wave reads loud and bright`() {
        val square = ByteArray(512) { if (it % 32 < 16) 0.toByte() else 255.toByte() }
        val frame = AudioMeter.analyse(square)
        assertTrue("level should be high: ${frame.level}", frame.level > 0.5f)
        assertTrue("alternating samples are high-band: ${frame.high}", frame.high > 0.1f)
    }

    @Test
    fun `a slow wave reads low, not high`() {
        val slow = ByteArray(1024) { i -> (128 + 100 * sin(2.0 * PI * i / 256.0)).toInt().toByte() }
        val frame = AudioMeter.analyse(slow)
        assertTrue("slow wave should have energy: ${frame.level}", frame.level > 0.1f)
        assertTrue("slow wave is not bright: low=${frame.low} high=${frame.high}", frame.low > frame.high)
    }

    @Test
    fun `every band stays inside zero to one`() {
        val noisy = ByteArray(512) { ((it * 37) % 256).toByte() }
        for (bytes in listOf(silence(512), noisy)) {
            val f = AudioMeter.analyse(bytes)
            assertTrue(f.level in 0f..1f && f.low in 0f..1f && f.mid in 0f..1f && f.high in 0f..1f)
        }
    }
}
