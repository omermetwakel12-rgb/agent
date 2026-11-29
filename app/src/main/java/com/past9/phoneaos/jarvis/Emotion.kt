package com.past9.phoneaos.jarvis

/**
 * Language-independent emotion taxonomy, mirroring `backend/jarvis/emotions/taxonomy.py`.
 * Affect values are descriptive, not claims about what a TTS model can render: the
 * engine capability matrix decides which of these become audible controls.
 */
enum class Emotion(
    val id: String,
    val valence: Float,
    val arousal: Float,
    val energy: Float,
    val pitch: Float,
    val pace: Float,
) {
    NEUTRAL("neutral", 0f, 0.30f, 0.40f, 0f, 0.50f),
    WARM("warm", 0.55f, 0.35f, 0.45f, -0.4f, 0.46f),
    FRIENDLY("friendly", 0.60f, 0.45f, 0.55f, 0.3f, 0.52f),
    CONFIDENT("confident", 0.35f, 0.45f, 0.60f, -0.2f, 0.50f),
    EXCITED("excited", 0.75f, 0.85f, 0.90f, 1.6f, 0.66f),
    CURIOUS("curious", 0.30f, 0.55f, 0.55f, 0.8f, 0.54f),
    SURPRISED("surprised", 0.20f, 0.80f, 0.70f, 1.8f, 0.60f),
    EMPATHETIC("empathetic", -0.15f, 0.25f, 0.35f, -1.0f, 0.40f),
    REASSURING("reassuring", 0.35f, 0.25f, 0.35f, -0.8f, 0.40f),
    CONCERNED("concerned", -0.45f, 0.45f, 0.45f, -0.6f, 0.44f),
    SERIOUS("serious", -0.20f, 0.35f, 0.45f, -0.9f, 0.42f),
    URGENT("urgent", -0.30f, 0.80f, 0.80f, 0.4f, 0.68f),
    CALM("calm", 0.20f, 0.15f, 0.25f, -0.5f, 0.38f),
    THOUGHTFUL("thoughtful", 0.10f, 0.25f, 0.30f, -0.3f, 0.36f),
    SATISFIED("satisfied", 0.65f, 0.40f, 0.50f, -0.1f, 0.44f),
    PLAYFUL("playful", 0.70f, 0.65f, 0.70f, 1.0f, 0.60f),
    ;

    companion object {
        fun from(id: String?): Emotion = entries.firstOrNull { it.id == id?.lowercase() } ?: NEUTRAL
    }
}

enum class VocalBehavior(val id: String) {
    CHUCKLE_SHORT("chuckle_short"),
    CHUCKLE_SOFT("chuckle_soft"),
    LAUGH_WARM("laugh_warm"),
    GIGGLE_BRIEF("giggle_brief"),
    LAUGH_PLAYFUL("laugh_playful"),
    LAUGH_SUPPRESSED("laugh_suppressed"),
    LAUGH_WHILE_SPEAKING("laugh_while_speaking"),
    EXHALE_AMUSED("exhale_amused"),
    SIGH("sigh"),
    GASP_SOFT("gasp_soft"),
    BREATH_SURPRISED("breath_surprised"),
    HUM_THOUGHTFUL("hum_thoughtful"),
    ACK_GENTLE("ack_gentle"),
    BREATH_NATURAL("breath_natural"),
    WHISPER("whisper"),
    ;

    val isLaughter: Boolean
        get() = id.startsWith("laugh") || id.startsWith("chuckle") || id == "giggle_brief" || id == "exhale_amused"

    companion object {
        fun from(id: String?): VocalBehavior? = entries.firstOrNull { it.id == id }
    }
}

enum class DeliveryStyle(val id: String) {
    CONVERSATIONAL("conversational"),
    WARM_FRIENDLY("warm_friendly"),
    PROFESSIONAL("professional"),
    PLAYFUL("playful"),
    CINEMATIC("cinematic"),
    CALM_REASSURING("calm_reassuring"),
    ENERGETIC("energetic"),
    SERIOUS_FOCUSED("serious_focused"),
    WHISPERED("whispered"),
    STORYTELLING("storytelling"),
    ;

    companion object {
        fun from(id: String?): DeliveryStyle = entries.firstOrNull { it.id == id } ?: CONVERSATIONAL
    }
}
