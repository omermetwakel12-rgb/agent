package com.past9.phoneaos.jarvis

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.setValue

/**
 * The live audio the orb draws: one stable object that the audio layer writes and the draw
 * phase reads.
 *
 * Deliberately not a flow. A flow emission would recompose every collector at 10 Hz — the
 * whole screen, for a value that only a canvas consumes. These are snapshot states read
 * inside `onDrawBehind`, so a write invalidates a draw and nothing else.
 *
 * Writes come from the microphone capture thread and the visualizer's thread. Compose
 * snapshot state accepts writes off the main thread; each field is written as a whole
 * value, never partially.
 */
class OrbAudio {
    var level by mutableFloatStateOf(0f)
        private set
    var low by mutableFloatStateOf(0f)
        private set
    var mid by mutableFloatStateOf(0f)
        private set
    var high by mutableFloatStateOf(0f)
        private set

    /** One sample. [low]/[mid]/[high] default to the level: a microphone has no bands. */
    fun push(level: Float, low: Float = level, mid: Float = level, high: Float = 0f) {
        this.level = level.coerceIn(0f, 1f)
        this.low = low.coerceIn(0f, 1f)
        this.mid = mid.coerceIn(0f, 1f)
        this.high = high.coerceIn(0f, 1f)
    }

    fun silence() = push(0f)
}
