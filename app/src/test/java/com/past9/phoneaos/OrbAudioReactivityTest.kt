package com.past9.phoneaos

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.unit.dp
import com.past9.phoneaos.jarvis.EmotionalOrb
import com.past9.phoneaos.jarvis.OperationalState
import com.past9.phoneaos.jarvis.OrbAudio
import com.past9.phoneaos.jarvis.OrbMood
import com.past9.phoneaos.jarvis.OrbQuality
import com.past9.phoneaos.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * The two audio paths, measured where they land: rendered pixels.
 *
 * The orb reads [OrbAudio] in its draw phase, so these tests write a sample and let frames
 * run, exactly as the microphone thread and the playback visualizer do.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w300dp-h300dp-xxhdpi")
class OrbAudioReactivityTest {
    @get:Rule val rule = createComposeRule()

    private class Measured(val lit: Double, val mean: Double)

    private fun measure(): Measured {
        val px = rule.onRoot().captureToImage().toPixelMap()
        var lit = 0
        var sum = 0.0
        var n = 0
        for (y in 0 until px.height) for (x in 0 until px.width) {
            val c = px[x, y]
            val l = 0.2126 * c.red + 0.7152 * c.green + 0.0722 * c.blue
            sum += l
            if (l > 0.06) lit++
            n++
        }
        return Measured(lit.toDouble() / n, sum / n)
    }

    private fun show(state: OperationalState, mood: OrbMood, audio: OrbAudio) {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) {
                Box(Modifier.fillMaxSize().background(Color.Black)) {
                    EmotionalOrb(state = state, mood = mood, size = 280.dp, quality = OrbQuality.HIGH, audio = audio)
                }
            }
        }
        rule.mainClock.advanceTimeBy(2000)
    }

    @Test
    fun `microphone level expands and brightens the listening orb`() {
        val audio = OrbAudio()
        show(OperationalState.LISTENING, OrbMood.LISTENING, audio)
        val quiet = measure()

        audio.push(0.9f) // a spoken syllable at the microphone
        rule.mainClock.advanceTimeBy(900)
        val loud = measure()

        println("MIC  quiet lit=%.4f mean=%.4f | loud lit=%.4f mean=%.4f".format(quiet.lit, quiet.mean, loud.lit, loud.mean))
        assertTrue("speech should light more of the frame: ${loud.lit} vs ${quiet.lit}", loud.lit > quiet.lit)
        assertTrue("speech should brighten it: ${loud.mean} vs ${quiet.mean}", loud.mean > quiet.mean)
    }

    @Test
    fun `microphone silence returns the orb to its resting listening look`() {
        val audio = OrbAudio()
        show(OperationalState.LISTENING, OrbMood.LISTENING, audio)
        val rest = measure()

        audio.push(0.9f)
        rule.mainClock.advanceTimeBy(900)
        val loud = measure()
        audio.push(0f) // he stopped talking
        rule.mainClock.advanceTimeBy(1500)
        val settled = measure()

        println("DECAY loud lit=%.4f mean=%.4f | settled lit=%.4f mean=%.4f".format(loud.lit, loud.mean, settled.lit, settled.mean))
        assertTrue("it should fall back: ${settled.lit} < ${loud.lit}", settled.lit < loud.lit)
        assertTrue("but not vanish: ${settled.lit}", settled.lit > 0.0)
        assertTrue("and land near rest: ${settled.lit} vs ${rest.lit}", settled.lit < rest.lit * 1.6)
    }

    @Test
    fun `playback drives the speaking orb and its pauses ease it back`() {
        val audio = OrbAudio()
        show(OperationalState.SPEAKING, OrbMood.SPEAKING, audio)
        val baseline = measure()

        audio.push(level = 0.85f, low = 0.7f, mid = 0.6f, high = 0.5f) // a loud syllable
        rule.mainClock.advanceTimeBy(900)
        val speaking = measure()

        audio.push(level = 0.15f, low = 0.1f, mid = 0.1f, high = 0.05f) // the gap between words
        rule.mainClock.advanceTimeBy(900)
        val pause = measure()

        println("TTS baseline lit=%.4f mean=%.4f | loud lit=%.4f mean=%.4f | pause lit=%.4f mean=%.4f"
            .format(baseline.lit, baseline.mean, speaking.lit, speaking.mean, pause.lit, pause.mean))
        assertTrue("playback should expand it: ${speaking.lit} vs ${baseline.lit}", speaking.lit > baseline.lit)
        assertTrue("playback should brighten it: ${speaking.mean} vs ${baseline.mean}", speaking.mean > baseline.mean)
        assertTrue("a pause should ease it back: ${pause.lit} < ${speaking.lit}", pause.lit < speaking.lit)
        assertTrue("but it should not snap to nothing: ${pause.lit}", pause.lit > 0.0)
    }

    @Test
    fun `when no audio is available the orb keeps its state look`() {
        // The visualizer was refused and the microphone is not open: the holder is never
        // written. The orb must render its state rather than inventing a signal.
        val audio = OrbAudio()
        show(OperationalState.THINKING, OrbMood.THINKING, audio)
        val first = measure()
        rule.mainClock.advanceTimeBy(690)
        val second = measure()

        assertTrue("the orb should still be visible: ${first.lit}", first.lit > 0.001)
        assertEquals("no audio means no audio response", first.lit, second.lit, 0.02)
        assertEquals(0f, audio.level, 0.0001f)
    }

    @Test
    fun `samples are clamped to the drawable range`() {
        val audio = OrbAudio()
        audio.push(level = 4f, low = -2f, mid = 0.5f, high = 9f)
        assertEquals(1f, audio.level, 0.0001f)
        assertEquals(0f, audio.low, 0.0001f)
        assertEquals(0.5f, audio.mid, 0.0001f)
        assertEquals(1f, audio.high, 0.0001f)
        audio.silence()
        assertEquals(0f, audio.level, 0.0001f)
    }
}
