package com.past9.phoneaos.voice

import kotlin.math.sqrt

/**
 * Turns a raw amplitude into the value the orb draws: normalised, then smoothed with a fast
 * attack and a slow release so speech reads immediately and silence fades instead of snapping.
 *
 * The two sources are shaped the same way but not identically. The microphone releases
 * quickly, because when he stops talking the silence is real. Playback holds on longer,
 * because the gaps between words are not.
 *
 * Not thread safe by design: each source owns one instance and only its capture thread
 * touches it.
 */
class AudioEnvelope(
    /** Fraction of the remaining distance covered per sample while rising. */
    private val attack: Float,
    /** Fraction of the remaining distance covered per sample while falling. */
    private val release: Float,
    /** Amplitude below this is treated as silence (room noise, codec floor). */
    private val gate: Float = 0.02f,
) {
    var value: Float = 0f
        private set

    /** Push one raw 0..1 amplitude, get the smoothed 0..1 value to draw. */
    fun push(raw: Float): Float {
        val target = normalise(raw)
        val rate = if (target > value) attack else release
        value = (value + (target - value) * rate).coerceIn(0f, 1f)
        return value
    }

    fun reset() {
        value = 0f
    }

    companion object {
        /** Microphone: rise at once, and settle within a few buffers when he stops. */
        fun forMicrophone() = AudioEnvelope(attack = 0.55f, release = 0.18f)

        /** Playback: rise at once, and hold through the gaps between words. */
        fun forPlayback() = AudioEnvelope(attack = 0.60f, release = 0.10f)

        /**
         * Perceptual mapping. Quiet speech sits around 0.05-0.15 of full scale, which is
         * invisible on screen, so the curve is square-rooted: 0.1 reads as 0.29, 0.5 as 0.71.
         * Anything under [gate] is silence.
         */
        fun normalise(raw: Float, gate: Float = 0.02f): Float {
            val x = raw.coerceIn(0f, 1f)
            if (x <= gate) return 0f
            return sqrt((x - gate) / (1f - gate)).coerceIn(0f, 1f)
        }
    }
}
