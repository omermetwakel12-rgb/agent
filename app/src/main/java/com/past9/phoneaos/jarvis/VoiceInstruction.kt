package com.past9.phoneaos.jarvis

import org.json.JSONArray
import org.json.JSONObject

data class SpeechSegment(val index: Int, val text: String, val language: String)
data class SpeechPause(val afterSegment: Int, val ms: Int, val kind: String)
data class SpeechEvent(val behavior: String, val kind: String, val atSegment: Int, val position: String)

/**
 * A planned performance. `limitations` is part of the contract: it states which
 * expressive controls the selected engine cannot honour, so the app never implies
 * that a laugh or a whisper was rendered when it was not.
 */
data class VoiceInstruction(
    val language: String,
    val accent: String,
    val dialect: String?,
    val voiceId: String,
    val emotion: Emotion,
    val intensity: Float,
    val style: DeliveryStyle,
    val segments: List<SpeechSegment>,
    val pauses: List<SpeechPause>,
    val events: List<SpeechEvent>,
    val speed: Float,
    val pitchSemitones: Float,
    val engine: String?,
    val limitations: List<String>,
) {
    val text: String get() = segments.joinToString(" ") { it.text }
    val hasLaughter: Boolean get() = events.any { VocalBehavior.from(it.behavior)?.isLaughter == true }

    companion object {
        fun fromJson(obj: JSONObject): VoiceInstruction {
            val emotionObj = obj.optJSONObject("emotion")
            val segments = obj.optJSONArray("segments").toList { s ->
                SpeechSegment(s.optInt("index"), s.optString("text"), s.optString("language"))
            }
            val pauses = obj.optJSONArray("pauses").toList { p ->
                SpeechPause(p.optInt("after_segment"), p.optInt("ms"), p.optString("kind"))
            }
            val events = obj.optJSONArray("events").toList { e ->
                SpeechEvent(e.optString("behavior"), e.optString("kind"), e.optInt("at_segment"), e.optString("position"))
            }
            return VoiceInstruction(
                language = obj.optString("language", "en"),
                accent = obj.optString("accent", "en-US"),
                dialect = obj.optString("dialect").takeIf { it.isNotEmpty() && it != "null" },
                voiceId = obj.optString("voice_id", "jarvis-default"),
                emotion = Emotion.from(emotionObj?.optString("emotion")),
                intensity = (emotionObj?.optDouble("intensity", 0.4) ?: 0.4).toFloat(),
                style = DeliveryStyle.from(
                    emotionObj?.optString("style")?.takeIf { it.isNotEmpty() }
                        ?: obj.optJSONObject("prosody")?.optString("style")
                ),
                segments = segments,
                pauses = pauses,
                events = events,
                speed = obj.optDouble("speed", 1.0).toFloat(),
                pitchSemitones = obj.optDouble("pitch_semitones", 0.0).toFloat(),
                engine = obj.optString("engine").takeIf { it.isNotEmpty() && it != "null" },
                limitations = obj.optJSONArray("limitations").stringList(),
            )
        }
    }
}

private fun JSONArray?.stringList(): List<String> {
    if (this == null) return emptyList()
    val out = ArrayList<String>(length())
    for (i in 0 until length()) optString(i).takeIf { it.isNotEmpty() }?.let { out.add(it) }
    return out
}

private fun <T> JSONArray?.toList(map: (JSONObject) -> T): List<T> {
    if (this == null) return emptyList()
    val out = ArrayList<T>(length())
    for (i in 0 until length()) optJSONObject(i)?.let { out.add(map(it)) }
    return out
}

/**
 * Builds an instruction on the phone when the backend is unreachable.
 * It mirrors the backend's pause rules but reports that engine capabilities
 * were not consulted, so nothing is over-claimed.
 */
object LocalVoicePlan {
    private val SENTENCE_END = Regex("(?<=[.!?؟۔])\\s+")
    private val CLAUSE_END = Regex("(?<=[،,;؛:])\\s+")

    private val STYLE_SPEED = mapOf(
        DeliveryStyle.CONVERSATIONAL to 1.0f,
        DeliveryStyle.WARM_FRIENDLY to 0.98f,
        DeliveryStyle.PROFESSIONAL to 1.0f,
        DeliveryStyle.PLAYFUL to 1.04f,
        DeliveryStyle.CINEMATIC to 0.90f,
        DeliveryStyle.CALM_REASSURING to 0.93f,
        DeliveryStyle.ENERGETIC to 1.08f,
        DeliveryStyle.SERIOUS_FOCUSED to 0.96f,
        DeliveryStyle.WHISPERED to 0.92f,
        DeliveryStyle.STORYTELLING to 0.94f,
    )

    private val PAUSE_MULTIPLIER = mapOf(
        DeliveryStyle.CINEMATIC to 1.7f,
        DeliveryStyle.STORYTELLING to 1.4f,
        DeliveryStyle.WHISPERED to 1.25f,
        DeliveryStyle.CALM_REASSURING to 1.15f,
        DeliveryStyle.ENERGETIC to 0.85f,
        DeliveryStyle.PLAYFUL to 0.90f,
    )

    fun build(
        text: String,
        emotion: Emotion,
        intensity: Float,
        style: DeliveryStyle,
        profile: VoiceProfile,
    ): VoiceInstruction {
        val parts = mutableListOf<String>()
        for (sentence in text.trim().split(SENTENCE_END)) {
            for (clause in sentence.split(CLAUSE_END)) {
                clause.trim().takeIf { it.isNotEmpty() }?.let { parts.add(it) }
            }
        }
        if (parts.isEmpty()) parts.add(text.trim())

        val segments = mutableListOf<SpeechSegment>()
        for (part in parts) {
            for ((chunk, lang) in VoiceProfiles.segments(part, profile.key)) {
                segments.add(SpeechSegment(segments.size, chunk.trim(), lang))
            }
        }
        val clean = if (segments.isEmpty()) listOf(SpeechSegment(0, text.trim(), profile.key))
        else segments.filter { it.text.isNotEmpty() }.mapIndexed { i, s -> s.copy(index = i) }

        val mult = PAUSE_MULTIPLIER[style] ?: 1f
        val pauses = mutableListOf<SpeechPause>()
        for (segment in clean.dropLast(1)) {
            val tail = segment.text.trimEnd()
            val (ms, kind) = when {
                tail.endsWith("...") || tail.endsWith("…") -> (profile.sentencePauseMs * 1.5f) to "ellipsis"
                tail.endsWith(".") || tail.endsWith("!") || tail.endsWith("?") ||
                    tail.endsWith("؟") || tail.endsWith("۔") -> profile.sentencePauseMs.toFloat() to "sentence"
                else -> profile.clausePauseMs.toFloat() to "clause"
            }
            pauses.add(SpeechPause(segment.index, (ms * mult).toInt(), kind))
        }

        val limitations = mutableListOf("planned on device: engine capabilities were not consulted")
        if (style == DeliveryStyle.WHISPERED) limitations.add("whispering is only audible if the voice engine supports soft delivery")
        if (emotion.arousal > 0.7f) limitations.add("high-arousal delivery depends on the engine; it is not synthesised here")

        return VoiceInstruction(
            language = profile.language,
            accent = profile.accent,
            dialect = profile.defaultDialect,
            voiceId = "jarvis-${profile.key}-default",
            emotion = emotion,
            intensity = intensity.coerceIn(0f, 1f),
            style = style,
            segments = clean,
            pauses = pauses,
            events = emptyList(),
            speed = (STYLE_SPEED[style] ?: 1f) * (0.85f + 0.3f * emotion.pace),
            pitchSemitones = emotion.pitch * intensity,
            engine = null,
            limitations = limitations,
        )
    }
}
