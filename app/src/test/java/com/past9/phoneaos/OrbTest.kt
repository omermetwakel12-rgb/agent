package com.past9.phoneaos

import androidx.compose.foundation.layout.Column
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
    fun `listening beats speaking beats working beats standby`() {
        assertEquals(OperationalState.LISTENING, orbStateFor(dictating = true, speaking = true, working = true, helpers = 2))
        assertEquals(OperationalState.SPEAKING, orbStateFor(dictating = false, speaking = true, working = true, helpers = 2))
        assertEquals(OperationalState.EXECUTING, orbStateFor(dictating = false, speaking = false, working = true, helpers = 2))
        assertEquals(OperationalState.THINKING, orbStateFor(dictating = false, speaking = false, working = true, helpers = 0))
        assertEquals(OperationalState.STANDBY, orbStateFor(dictating = false, speaking = false, working = false, helpers = 0))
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
    fun `the envelope attacks faster than it releases`() {
        val attack = OrbPhysics.envelope(previous = 0f, target = 1f)
        val release = OrbPhysics.envelope(previous = 1f, target = 0f)
        assertTrue("attack $attack should outrun release ${1f - release}", 1f - release < attack)
        assertEquals(0f, OrbPhysics.envelope(0f, 0f), 0.0001f)
        assertEquals(1f, OrbPhysics.envelope(1f, 1f), 0.0001f)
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
