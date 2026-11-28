package com.past9.phoneaos.jarvis

import android.content.Context
import com.past9.phoneaos.agent.Tool
import com.past9.phoneaos.agent.ToolContext
import com.past9.phoneaos.agent.ToolSpec
import com.past9.phoneaos.agent.schema
import com.past9.phoneaos.agent.str
import com.past9.phoneaos.data.SettingsStore
import org.json.JSONObject

/**
 * Speaks a reply through the emotional voice layer.
 *
 * The tool accepts the same vocabulary as the backend (16 emotions, 10 delivery
 * styles, 3 voice profiles). It builds the plan on the phone, then reports exactly
 * which expressive controls the configured voice could not render.
 */
class JarvisSpeakTool(private val context: Context, private val settings: SettingsStore) : Tool {
    override val spec = ToolSpec(
        "jarvis_speak",
        "Speak a reply with JARVIS emotional delivery. Use for anything the user should hear: Arabic (ar), " +
            "British English (en-GB) or American English (en-US). Pick an emotion that matches the moment " +
            "(warm, excited, empathetic, serious, playful, calm...) and a style when it matters " +
            "(cinematic, whispered, professional). The result lists any control the voice could not render.",
        schema(
            listOf("text"),
            "text" to str("Exactly what to say out loud, in the target language. No markdown."),
            "language" to str("ar, en-GB or en-US. Omit to detect from the text."),
            "emotion" to str("One of: neutral, warm, friendly, confident, excited, curious, surprised, empathetic, reassuring, concerned, serious, urgent, calm, thoughtful, satisfied, playful."),
            "style" to str("One of: conversational, warm_friendly, professional, playful, cinematic, calm_reassuring, energetic, serious_focused, whispered, storytelling."),
            "intensity" to JSONObject().put("type", "number").put("description", "0 to 1. Default 0.5."),
        ),
    )

    override suspend fun run(input: JSONObject, ctx: ToolContext): String {
        val text = input.optString("text").trim()
        if (text.isEmpty()) return "Nothing to say: 'text' was empty."
        val profile = VoiceProfiles.resolve(input.optString("language").takeIf { it.isNotBlank() }, null)
        val emotion = Emotion.from(input.optString("emotion").takeIf { it.isNotBlank() })
        val style = if (input.has("style")) DeliveryStyle.from(input.optString("style")) else defaultStyle(emotion)
        val intensity = input.optDouble("intensity", 0.5).toFloat()

        val instruction = LocalVoicePlan.build(text, emotion, intensity, style, profile)
        val result = JarvisVoice.speak(context, settings, instruction)
        val limits = if (result.limitations.isEmpty()) "" else "\nLimitations: " + result.limitations.joinToString("; ")
        return (if (result.ok) "Spoken. " else "Not spoken. ") + result.detail + limits
    }

    private fun defaultStyle(emotion: Emotion): DeliveryStyle = when (emotion) {
        Emotion.EXCITED -> DeliveryStyle.ENERGETIC
        Emotion.PLAYFUL -> DeliveryStyle.PLAYFUL
        Emotion.SERIOUS, Emotion.CONCERNED -> DeliveryStyle.SERIOUS_FOCUSED
        Emotion.EMPATHETIC, Emotion.REASSURING, Emotion.CALM -> DeliveryStyle.CALM_REASSURING
        Emotion.CONFIDENT, Emotion.URGENT -> DeliveryStyle.PROFESSIONAL
        else -> DeliveryStyle.WARM_FRIENDLY
    }
}
