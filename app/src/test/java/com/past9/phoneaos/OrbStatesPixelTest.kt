package com.past9.phoneaos

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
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
import com.past9.phoneaos.jarvis.OrbMood
import com.past9.phoneaos.jarvis.OrbQuality
import com.past9.phoneaos.ui.theme.AppTheme
import kotlin.math.abs
import kotlin.math.sqrt
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * The four animation states, measured on real rendered pixels rather than asserted on
 * their parameters: how much of the frame the orb lights, how much its brightness moves
 * between two moments of the loop, and how far apart two states are as images.
 *
 * Native graphics mode renders through the real Skia pipeline, so the gradients the orb
 * draws are actually rasterised.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w300dp-h300dp-xxhdpi")
class OrbStatesPixelTest {
    @get:Rule val rule = createComposeRule()

    private class Stats(val lit: Double, val mean: Double, val signature: DoubleArray)

    private fun stats(image: ImageBitmap): Stats {
        val px = image.toPixelMap()
        val blocks = 12
        val signature = DoubleArray(blocks * blocks)
        val counts = IntArray(blocks * blocks)
        var sum = 0.0
        var lit = 0
        var n = 0
        for (y in 0 until px.height) {
            for (x in 0 until px.width) {
                val c = px[x, y]
                val l = 0.2126 * c.red + 0.7152 * c.green + 0.0722 * c.blue
                sum += l
                if (l > 0.06) lit++
                n++
                val b = (y * blocks / px.height) * blocks + (x * blocks / px.width)
                signature[b] += l
                counts[b]++
            }
        }
        for (i in signature.indices) signature[i] /= counts[i].coerceAtLeast(1)
        return Stats(lit.toDouble() / n, sum / n, signature)
    }

    private fun distance(a: DoubleArray, b: DoubleArray): Double {
        var s = 0.0
        for (i in a.indices) s += (a[i] - b[i]) * (a[i] - b[i])
        return sqrt(s / a.size)
    }

    @Test
    fun `the four states light the frame and move differently`() {
        var mood by mutableStateOf(OrbMood.IDLE)
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = true) {
                Box(Modifier.fillMaxSize().background(Color.Black)) {
                    EmotionalOrb(state = OperationalState.STANDBY, mood = mood, size = 280.dp, quality = OrbQuality.HIGH)
                }
            }
        }

        val first = mutableMapOf<OrbMood, Stats>()
        val second = mutableMapOf<OrbMood, Stats>()
        for (m in OrbMood.entries) {
            mood = m
            rule.mainClock.advanceTimeBy(2500) // let the mood values settle
            first[m] = stats(rule.onRoot().captureToImage())
            // 690 ms is where the brightness cycle (5 per 9 s loop) is at its trough.
            rule.mainClock.advanceTimeBy(690)
            second[m] = stats(rule.onRoot().captureToImage())
        }

        val report = OrbMood.entries.joinToString("\n") { m ->
            val a = first.getValue(m)
            val b = second.getValue(m)
            "%-9s lit=%.4f mean=%.4f flicker=%.5f".format(m.name, a.lit, a.mean, abs(a.mean - b.mean))
        }
        println("ORB STATES\n$report")

        val idle = first.getValue(OrbMood.IDLE)
        val listening = first.getValue(OrbMood.LISTENING)
        val thinking = first.getValue(OrbMood.THINKING)
        val speaking = first.getValue(OrbMood.SPEAKING)

        // Bigger, brighter presence as the state becomes more engaged.
        assertTrue("listening should light more than idle: ${listening.lit} vs ${idle.lit}", listening.lit > idle.lit)
        assertTrue("speaking should light more than idle: ${speaking.lit} vs ${idle.lit}", speaking.lit > idle.lit)
        assertTrue("thinking should light more than idle: ${thinking.lit} vs ${idle.lit}", thinking.lit > idle.lit)

        // Brightness over time: speaking varies most, idle least.
        val idleFlicker = abs(first.getValue(OrbMood.IDLE).mean - second.getValue(OrbMood.IDLE).mean)
        val speakingFlicker = abs(speaking.mean - second.getValue(OrbMood.SPEAKING).mean)
        assertTrue("speaking should vary more than idle: $speakingFlicker vs $idleFlicker", speakingFlicker > idleFlicker)

        // And the states are different pictures, not the same one at four labels.
        val moods = OrbMood.entries
        for (i in moods.indices) for (j in i + 1 until moods.size) {
            val d = distance(first.getValue(moods[i]).signature, first.getValue(moods[j]).signature)
            assertTrue("${moods[i]} and ${moods[j]} should differ, distance $d", d > 0.004)
        }
    }
}
