package com.past9.phoneaos.jarvis

/**
 * The four animation states the orb actually shows.
 *
 * Each state is a set of numbers the renderer already understands — core energy, breathing
 * depth, internal circulation speed, ripple rate, brightness variation and mote presence —
 * so a state change moves the existing field instead of rebuilding it. The values are
 * deliberately ordered so the states read differently at a glance:
 *
 * - IDLE breathes slowly and barely moves.
 * - LISTENING is larger, brighter and ripples faster, so the orb leans toward the user.
 * - THINKING circulates fastest with almost no ripple: motion inside, not noise outside.
 * - SPEAKING varies its brightness the most and breathes with the voice.
 */
enum class OrbMood(
    /** How large and bright the core sits at rest. */
    val energy: Float,
    /** Depth of the slow breathing, as a fraction of the core radius. */
    val breath: Float,
    /** Speed of the internal swirl and of the rim sweep. */
    val circulation: Float,
    /** How often audio rings leave the core. */
    val rippleRate: Float,
    /** How much the brightness varies from moment to moment. */
    val shimmer: Float,
    /** How visible the orbiting motes are. */
    val motes: Float,
) {
    IDLE(energy = 0.18f, breath = 0.020f, circulation = 0.15f, rippleRate = 0.6f, shimmer = 0.05f, motes = 0.25f),
    LISTENING(energy = 0.45f, breath = 0.045f, circulation = 0.45f, rippleRate = 2.4f, shimmer = 0.14f, motes = 0.55f),
    THINKING(energy = 0.50f, breath = 0.030f, circulation = 1.00f, rippleRate = 0.9f, shimmer = 0.08f, motes = 0.45f),
    SPEAKING(energy = 0.62f, breath = 0.060f, circulation = 0.60f, rippleRate = 3.2f, shimmer = 0.30f, motes = 0.75f),
    ;

    companion object {
        /**
         * The backend's fifteen states folded onto the four the orb draws. Nothing is
         * invented here: each of the fifteen is one of these four situations.
         */
        fun of(state: OperationalState): OrbMood = when (state) {
            OperationalState.STANDBY -> IDLE
            OperationalState.WAKE_DETECTED,
            OperationalState.LISTENING,
            OperationalState.UNDERSTANDING,
            OperationalState.INTERRUPTED,
            -> LISTENING
            OperationalState.THINKING,
            OperationalState.PLANNING,
            OperationalState.RESEARCHING,
            OperationalState.EXECUTING,
            OperationalState.VERIFYING,
            OperationalState.WAITING_FOR_USER,
            OperationalState.RECOVERING,
            -> THINKING
            OperationalState.SPEAKING,
            OperationalState.COMPLETED,
            OperationalState.ERROR,
            -> SPEAKING
        }

        /** The same rule as [orbStateFor], expressed as the state the orb draws. */
        fun forSignals(dictating: Boolean, speaking: Boolean, working: Boolean, helpers: Int): OrbMood =
            of(orbStateFor(dictating, speaking, working, helpers))
    }
}
