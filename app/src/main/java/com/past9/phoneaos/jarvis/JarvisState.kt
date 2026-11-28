package com.past9.phoneaos.jarvis

/** What the assistant may say while in a state, and whether it must speak. */
enum class SpokenPolicy(val id: String) { SILENT("silent"), OPTIONAL("optional"), REQUIRED("required") }

/** Visual contract for the energy orb. Colours mirror the backend's orb profiles. */
data class OrbStyle(
    val hue: Long,
    val pulseHz: Float,
    val energy: Float,
    val jitter: Float,
    val motion: String,
)

/**
 * The 15 operational states, mirroring `backend/jarvis/state/machine.py`.
 * The backend is the source of truth; this table exists so the phone can render
 * a state that arrived over SSE and can fall back to STANDBY when disconnected.
 */
enum class OperationalState(
    val id: String,
    val label: String,
    val spoken: SpokenPolicy,
    val tone: Emotion,
    val speechRequired: Boolean,
    val interruptible: Boolean,
    val allowsLevity: Boolean,
    val orb: OrbStyle,
) {
    STANDBY("standby", "Standby", SpokenPolicy.SILENT, Emotion.CALM, false, true, true, OrbStyle(0xFF123A6B, 0.25f, 0.18f, 0.05f, "drift")),
    WAKE_DETECTED("wake_detected", "Wake heard", SpokenPolicy.SILENT, Emotion.WARM, false, true, true, OrbStyle(0xFF22D3EE, 1.6f, 0.55f, 0.20f, "bloom")),
    LISTENING("listening", "Listening", SpokenPolicy.SILENT, Emotion.CALM, false, true, true, OrbStyle(0xFF38BDF8, 0.9f, 0.45f, 0.12f, "ripple")),
    UNDERSTANDING("understanding", "Understanding", SpokenPolicy.SILENT, Emotion.THOUGHTFUL, false, true, true, OrbStyle(0xFF2DD4BF, 1.2f, 0.50f, 0.15f, "swirl")),
    THINKING("thinking", "Thinking", SpokenPolicy.OPTIONAL, Emotion.THOUGHTFUL, false, true, true, OrbStyle(0xFF3B82F6, 0.6f, 0.50f, 0.10f, "orbit")),
    PLANNING("planning", "Planning", SpokenPolicy.OPTIONAL, Emotion.CONFIDENT, false, true, true, OrbStyle(0xFF6366F1, 0.7f, 0.55f, 0.12f, "weave")),
    RESEARCHING("researching", "Researching", SpokenPolicy.OPTIONAL, Emotion.CONFIDENT, false, true, true, OrbStyle(0xFF0EA5E9, 0.8f, 0.60f, 0.18f, "scan")),
    EXECUTING("executing", "Executing", SpokenPolicy.OPTIONAL, Emotion.CONFIDENT, false, true, true, OrbStyle(0xFF2563EB, 1.1f, 0.70f, 0.22f, "pulse")),
    VERIFYING("verifying", "Verifying", SpokenPolicy.OPTIONAL, Emotion.SERIOUS, false, true, true, OrbStyle(0xFF94A3B8, 0.9f, 0.55f, 0.10f, "sweep")),
    WAITING_FOR_USER("waiting_for_user", "Waiting for you", SpokenPolicy.REQUIRED, Emotion.SERIOUS, true, true, true, OrbStyle(0xFFF59E0B, 0.5f, 0.45f, 0.08f, "breathe")),
    SPEAKING("speaking", "Speaking", SpokenPolicy.SILENT, Emotion.WARM, false, true, true, OrbStyle(0xFF60A5FA, 0f, 0f, 0f, "audio_reactive")),
    INTERRUPTED("interrupted", "Interrupted", SpokenPolicy.SILENT, Emotion.CONCERNED, false, true, false, OrbStyle(0xFFBFDBFE, 0.4f, 0.35f, 0.30f, "shrink")),
    RECOVERING("recovering", "Recovering", SpokenPolicy.OPTIONAL, Emotion.REASSURING, false, false, false, OrbStyle(0xFF8B5CF6, 0.6f, 0.40f, 0.25f, "gather")),
    ERROR("error", "Error", SpokenPolicy.REQUIRED, Emotion.CONCERNED, true, false, false, OrbStyle(0xFFEF4444, 0.35f, 0.30f, 0.40f, "flicker")),
    COMPLETED("completed", "Completed", SpokenPolicy.REQUIRED, Emotion.SATISFIED, true, true, true, OrbStyle(0xFF14B8A6, 0.45f, 0.40f, 0.06f, "settle")),
    ;

    companion object {
        fun from(id: String?): OperationalState = entries.firstOrNull { it.id == id } ?: STANDBY
    }
}
