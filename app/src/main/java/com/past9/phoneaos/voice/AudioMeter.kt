package com.past9.phoneaos.voice

import android.media.MediaPlayer
import android.media.audiofx.Visualizer
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlin.math.abs
import kotlin.math.sqrt

/**
 * Live loudness and a coarse spectrum of whatever the phone is currently playing.
 *
 * The orb must react to the voice JARVIS is actually producing, not to a timer, so this
 * reads the playback session of the [MediaPlayer] that plays the generated audio. Bands
 * come from energy and zero-crossing rate on the same buffer: no FFT per frame, which is
 * all a 18-dot orb needs and cheap enough to run on a 4 GB phone.
 *
 * [Visualizer] needs RECORD_AUDIO (the app already holds it for voice) and a usable
 * session id. When either is missing, [attach] returns false and the frame stays at
 * silence, so the orb falls back to its state animation instead of faking a signal.
 */
object AudioMeter {
    /** level: overall loudness 0..1. low/mid/high: rough band energies, 0..1. */
    data class Frame(val level: Float = 0f, val low: Float = 0f, val mid: Float = 0f, val high: Float = 0f)

    private val _frame = MutableStateFlow(Frame())
    val frame: StateFlow<Frame> = _frame

    private var visualizer: Visualizer? = null
    // Touched only by the visualizer's capture thread.
    private val envelope = AudioEnvelope.forPlayback()

    /** Start metering this player. Returns false when unavailable (no permission, no session, old device). */
    fun attach(player: MediaPlayer): Boolean {
        detach()
        envelope.reset()
        return runCatching {
            val session = player.audioSessionId
            if (session == 0) return false
            val range = Visualizer.getCaptureSizeRange()
            val size = range[0].coerceIn(128, 1024)
            val v = Visualizer(session).apply { captureSize = size }
            v.setDataCaptureListener(
                object : Visualizer.OnDataCaptureListener {
                    override fun onWaveFormDataCapture(v: Visualizer, bytes: ByteArray?, rate: Int) {
                        if (bytes != null) _frame.value = shape(analyse(bytes))
                    }

                    override fun onFftDataCapture(v: Visualizer, bytes: ByteArray?, rate: Int) = Unit
                },
                RATE_MILLIHERTZ, true, false,
            )
            v.enabled = true
            visualizer = v
            true
        }.getOrDefault(false)
    }

    fun detach() {
        runCatching { visualizer?.enabled = false; visualizer?.release() }
        visualizer = null
        envelope.reset()
        _frame.value = Frame()
    }

    /**
     * Smooth the level and keep the bands in proportion, so a pause between sentences eases
     * the orb down instead of dropping it to zero between words.
     */
    private fun shape(raw: Frame): Frame {
        val level = envelope.push(raw.level)
        if (raw.level <= 0f) return Frame()
        val k = level / raw.level
        return Frame(level, raw.low * k, raw.mid * k, raw.high * k)
    }

    /**
     * One 8-bit waveform buffer (centred on 128) into level and three bands.
     * Low = sustained energy, high = rapid crossings, mid = what is left.
     */
    internal fun analyse(bytes: ByteArray): Frame {
        var energy = 0.0
        var crossings = 0
        var previous = 0
        for (i in bytes.indices) {
            val sample = (bytes[i].toInt() and 0xFF) - 128
            energy += sample.toDouble() * sample
            if (i > 0 && (sample >= 0) != (previous >= 0)) crossings++
            previous = sample
        }
        val n = bytes.size.coerceAtLeast(1)
        val rms = (sqrt(energy / n) / 128.0).toFloat().coerceIn(0f, 1f)
        // Speech sits low in full scale; lift it into a usable envelope.
        val level = (rms * 3.4f).coerceIn(0f, 1f)
        val zcr = (crossings.toFloat() / n * 4f).coerceIn(0f, 1f)
        return Frame(
            level = level,
            low = (level * (1f - zcr * 0.6f)).coerceIn(0f, 1f),
            mid = (level * (0.4f + 0.6f * (1f - abs(zcr - 0.35f) * 2f))).coerceIn(0f, 1f),
            high = (level * zcr).coerceIn(0f, 1f),
        )
    }

    private const val RATE_MILLIHERTZ = 10000
}
