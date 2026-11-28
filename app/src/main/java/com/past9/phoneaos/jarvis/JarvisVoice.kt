package com.past9.phoneaos.jarvis

import android.content.Context
import com.past9.phoneaos.data.SettingsStore
import com.past9.phoneaos.voice.Tts

/**
 * Speaks a planned instruction with whichever provider the user configured.
 * The provider decides pronunciation; this layer never claims a prosody control
 * the provider does not expose, and reports the limitations it was given.
 */
object JarvisVoice {
    data class Result(val ok: Boolean, val detail: String, val limitations: List<String>)

    suspend fun speak(context: Context, settings: SettingsStore, instruction: VoiceInstruction): Result {
        val text = instruction.text.trim()
        if (text.isEmpty()) return Result(false, "nothing to say", instruction.limitations)

        val limitations = instruction.limitations.toMutableList()
        val provider = settings.state.value.ttsProvider
        when {
            provider == "system" -> limitations.add(
                "the phone's own voice decides pronunciation and prosody; JARVIS cannot control its pitch or pauses"
            )
            instruction.language == "ar" -> limitations.add(
                "Arabic output depends on the provider voice being multilingual; verify it in Settings, Voice"
            )
        }

        val file = Tts.synth(context, settings, text)
            ?: return Result(false, "no voice is configured (Settings, Voice) or synthesis failed", limitations)
        Tts.play(file)
        return Result(true, "spoke ${text.length} chars, ${instruction.emotion.id} / ${instruction.style.id}, via $provider", limitations)
    }
}
