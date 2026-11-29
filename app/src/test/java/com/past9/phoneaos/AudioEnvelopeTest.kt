package com.past9.phoneaos

import com.past9.phoneaos.voice.AudioEnvelope
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The shape the orb sees. Two properties matter: quiet speech must be visible, and silence
 * must fade rather than snap, because a hard cut between words reads as flicker.
 */
class AudioEnvelopeTest {
    @Test
    fun `normalisation lifts quiet speech and gates room noise`() {
        assertEquals(0f, AudioEnvelope.normalise(0f), 0.0001f)
        assertEquals(0f, AudioEnvelope.normalise(0.01f), 0.0001f) // below the gate
        val quiet = AudioEnvelope.normalise(0.1f)
        assertTrue("quiet speech should read clearly, was $quiet", quiet in 0.25f..0.35f)
        val loud = AudioEnvelope.normalise(0.6f)
        assertTrue("loud speech should read high, was $loud", loud in 0.7f..0.85f)
        assertEquals(1f, AudioEnvelope.normalise(1f), 0.0001f)
        assertEquals(1f, AudioEnvelope.normalise(4f), 0.0001f) // input clamped
    }

    @Test
    fun `a rising signal is smoothed, never snapped to its target`() {
        val env = AudioEnvelope.forMicrophone()
        val first = env.push(0.5f)
        val target = AudioEnvelope.normalise(0.5f)
        assertTrue("first sample should lag the target: $first vs $target", first > 0.2f && first < target)
        val second = env.push(0.5f)
        assertTrue("it should keep rising: $second", second > first)
        repeat(20) { env.push(0.5f) }
        assertTrue("it should arrive: ${env.value}", env.value > target * 0.95f)
    }

    @Test
    fun `silence decays gradually and reaches rest`() {
        val env = AudioEnvelope.forMicrophone()
        repeat(20) { env.push(0.6f) }
        val peak = env.value
        val afterOne = env.push(0f)
        assertTrue("one silent sample must not cut it: $afterOne", afterOne > peak * 0.75f)
        repeat(10) { env.push(0f) }
        assertTrue("ten samples should be well down: ${env.value}", env.value < peak * 0.35f)
        repeat(40) { env.push(0f) }
        assertTrue("it should reach rest: ${env.value}", env.value < 0.01f)
    }

    @Test
    fun `values stay inside zero to one`() {
        val env = AudioEnvelope.forPlayback()
        for (raw in listOf(0f, 0.001f, 0.5f, 1f, 2f, -1f)) {
            repeat(5) { env.push(raw) }
            assertTrue("out of range: ${env.value}", env.value in 0f..1f)
        }
    }

    @Test
    fun `reset forgets the previous utterance`() {
        val env = AudioEnvelope.forMicrophone()
        repeat(10) { env.push(0.8f) }
        assertTrue(env.value > 0.5f)
        env.reset()
        assertEquals(0f, env.value, 0.0001f)
    }

    @Test
    fun `playback releases more slowly than the microphone`() {
        val mic = AudioEnvelope.forMicrophone()
        val playback = AudioEnvelope.forPlayback()
        repeat(20) { mic.push(0.6f); playback.push(0.6f) }
        repeat(5) { mic.push(0f); playback.push(0f) }
        assertTrue("playback should hold on longer: ${playback.value} vs ${mic.value}", playback.value > mic.value)
    }
}
