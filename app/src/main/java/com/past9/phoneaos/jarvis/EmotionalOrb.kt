package com.past9.phoneaos.jarvis

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * Geometry for one orb frame, kept pure so it can be checked without a canvas.
 *
 * `level` is the live audio envelope (microphone while listening, 0 when silent);
 * `pulse` is the state's breathing factor, around 1.
 */
internal object OrbPhysics {
    /** Smoothed audio level: fast attack, slower release, so ripples swell quickly and settle gently. */
    fun envelope(previous: Float, target: Float): Float {
        val rate = if (target > previous) 0.55f else 0.12f
        return (previous + (target - previous) * rate).coerceIn(0f, 1f)
    }

    /** Core radius as a fraction of the square the orb is drawn in. */
    fun coreFraction(energy: Float, level: Float, pulse: Float): Float =
        (0.30f + 0.15f * energy.coerceIn(0f, 1f) + 0.09f * level.coerceIn(0f, 1f))
            .coerceIn(0.24f, 0.47f) * pulse.coerceIn(0.9f, 1.1f)

    /** 0..1 position of ripple `index` at loop time `t`, scaled by how loud it is. */
    fun ripple(t: Float, index: Int, count: Int, level: Float): Float {
        val slot = (t + index.toFloat() / count) % 1f
        return slot * (0.6f + 0.4f * level.coerceIn(0f, 1f))
    }

    /** How far a mote has travelled around the core, in radians. */
    fun particleAngle(base: Float, t: Float, speed: Float, energy: Float): Float =
        base + t * 2f * PI.toFloat() * (0.15f + 0.85f * speed) * (0.5f + energy)
}

/**
 * Which orb state the app's real signals mean. Listening wins over speaking (the microphone
 * is open), then playback, then the agent's own work, and only then stand-by.
 */
fun orbStateFor(dictating: Boolean, speaking: Boolean, working: Boolean, helpers: Int): OperationalState = when {
    dictating -> OperationalState.LISTENING
    speaking -> OperationalState.SPEAKING
    working && helpers > 0 -> OperationalState.EXECUTING
    working -> OperationalState.THINKING
    else -> OperationalState.STANDBY
}

/** How much of the field to draw. Chosen from the device, not from taste: a 4 GB phone gets the light one. */
enum class OrbQuality(val motes: Int, val rings: Int) {
    HIGH(18, 3),
    BALANCED(12, 2),
    PERFORMANCE(7, 1),
}

/** Per-state motion character: how fast light travels, how often ripples leave the core, how coarse the grain. */
private class Motion(val spin: Float, val rippleRate: Float, val grain: Float)

private fun motionOf(name: String): Motion = when (name) {
    "bloom" -> Motion(1.4f, 3.2f, 0.35f)
    "ripple" -> Motion(0.7f, 2.4f, 0.20f)
    "swirl" -> Motion(1.1f, 1.8f, 0.25f)
    "orbit" -> Motion(0.9f, 1.2f, 0.15f)
    "weave" -> Motion(1.2f, 1.6f, 0.20f)
    "scan" -> Motion(1.8f, 2.0f, 0.30f)
    "pulse" -> Motion(0.8f, 2.8f, 0.45f)
    "sweep" -> Motion(1.6f, 1.4f, 0.18f)
    "breathe" -> Motion(0.4f, 1.0f, 0.10f)
    "audio_reactive" -> Motion(0.6f, 3.4f, 0.28f)
    "shrink" -> Motion(0.5f, 0.8f, 0.35f)
    "gather" -> Motion(0.9f, 1.2f, 0.30f)
    "flicker" -> Motion(2.2f, 1.0f, 0.60f)
    "settle" -> Motion(0.3f, 1.0f, 0.08f)
    else -> Motion(0.5f, 1.0f, 0.12f)
}

/** One orbiting mote: where it starts, how fast it goes, how far out, how big. */
private class Mote(val base: Float, val speed: Float, val distance: Float, val radius: Float, val front: Boolean)

/**
 * A fixed, well-spread set of motes. Seeded by hand rather than `Random` so the field
 * never re-shuffles between recompositions.
 */
private fun motes(count: Int): List<Mote> {
    var seed = 0x9E3779B9.toInt()
    fun next(): Float {
        seed = seed * 1103515245 + 12345
        return ((seed ushr 8) and 0xFFFF) / 65536f
    }
    return List(count) { i ->
        Mote(
            base = next() * 2f * PI.toFloat(),
            speed = 0.35f + 0.9f * next(),
            distance = 0.62f + 0.62f * next(),
            radius = 0.012f + 0.018f * next(),
            front = i % 3 == 0,
        )
    }
}

/**
 * The energy orb: a layered, volumetric readout of the assistant's operational state.
 *
 * Every layer means something. The atmosphere is the state's reach, the core is its
 * energy, the specular and the inner shadow give the sphere depth, the chromatic fringe
 * is light splitting at its edge, the ripples are live audio, the motes are activity.
 *
 * Cost: gradients are built once per colour change and drawn through a cached
 * [drawWithCache]; the whole field is one canvas with no blur or render effects; the
 * animation clock is a single linear loop read in the draw phase, so a frame costs a
 * draw and no recomposition. Idle motion is one ring and a slow drift.
 */
@Composable
fun EmotionalOrb(
    state: OperationalState,
    amplitude: Float = 0f,
    modifier: Modifier = Modifier,
    size: Dp = 180.dp,
    /** Rough band energies from [com.past9.phoneaos.voice.AudioMeter]; all zero when there is no signal. */
    low: Float = 0f,
    mid: Float = 0f,
    high: Float = 0f,
    quality: OrbQuality = OrbQuality.BALANCED,
) {
    val style = state.orb
    val motion = remember(style.motion) { motionOf(style.motion) }
    val field = remember(quality) { motes(quality.motes) }

    val clock = rememberInfiniteTransition(label = "orb-clock")
    val loop = clock.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(9000, easing = LinearEasing), RepeatMode.Restart),
        label = "loop",
    )

    // Kept as State and read in the draw phase: an animating orb then costs a redraw
    // rather than a recomposition on every frame.
    val level = animateFloatAsState(amplitude.coerceIn(0f, 1f), spring(dampingRatio = 0.5f, stiffness = 180f), label = "level")
    val energy = animateFloatAsState(style.energy.coerceIn(0f, 1f), tween(700), label = "energy")
    val tintState = animateColorAsState(Color(style.hue), tween(900), label = "tint")
    val lowBand = animateFloatAsState(low.coerceIn(0f, 1f), tween(140), label = "low")
    val midBand = animateFloatAsState(mid.coerceIn(0f, 1f), tween(140), label = "mid")
    val highBand = animateFloatAsState(high.coerceIn(0f, 1f), tween(140), label = "high")

    Spacer(
        modifier.size(size).drawWithCache {
            // Gradients live in a unit circle and are scaled to the frame, so they are
            // rebuilt only when the tint changes, not on every frame.
            val tint = tintState.value
            val warm = tint.shift(18f, 0.34f)
            val cool = tint.shift(-24f, 0.30f)
            val atmosphere = Brush.radialGradient(
                colors = listOf(tint.copy(alpha = 0.30f), tint.copy(alpha = 0.10f), Color.Transparent),
                center = Offset.Zero, radius = 2.6f,
            )
            val body = Brush.radialGradient(
                colors = listOf(tint.lift(0.42f), tint, tint.deep(0.45f), tint.deep(0.78f)),
                center = Offset(0f, -0.18f), radius = 1.05f,
            )
            val innerShadow = Brush.radialGradient(
                colors = listOf(Color.Transparent, Color.Transparent, Color(0xFF03060C).copy(alpha = 0.62f)),
                center = Offset.Zero, radius = 1f,
            )
            val specular = Brush.radialGradient(
                colors = listOf(Color.White.copy(alpha = 0.55f), Color.White.copy(alpha = 0.10f), Color.Transparent),
                center = Offset(-0.34f, -0.38f), radius = 0.55f,
            )
            val rim = Brush.sweepGradient(
                colors = listOf(
                    Color.White.copy(alpha = 0.55f), tint.lift(0.5f).copy(alpha = 0.20f), Color.Transparent,
                    tint.lift(0.35f).copy(alpha = 0.28f), Color.White.copy(alpha = 0.55f),
                ),
                center = Offset.Zero,
            )
            onDrawBehind {
                drawOrb(loop.value, level.value, energy.value, lowBand.value, midBand.value, highBand.value,
                    quality.rings, motion, field, tint, warm, cool,
                    atmosphere, body, innerShadow, specular, rim)
            }
        },
    )
}

/** One frame, drawn from the draw phase so it costs no recomposition. */
private fun DrawScope.drawOrb(
    t: Float,
    level: Float,
    energy: Float,
    low: Float,
    mid: Float,
    high: Float,
    maxRings: Int,
    motion: Motion,
    motes: List<Mote>,
    tint: Color,
    warm: Color,
    cool: Color,
    atmosphere: Brush,
    body: Brush,
    innerShadow: Brush,
    specular: Brush,
    rim: Brush,
) {
    val breath = sin(2f * PI.toFloat() * t) * 0.5f + 0.5f
    val sway = sin(2f * PI.toFloat() * t * 2f + 1.1f)
    val shimmer = sin(2f * PI.toFloat() * t * 3f + 2.3f)
    val pulse = 1f + 0.035f * sway * (0.4f + energy) + 0.05f * level + 0.04f * low
    val core = size.minDimension * OrbPhysics.coreFraction(energy, level, pulse)
    val center = Offset(size.width / 2f, size.height / 2f)

    // 1. Atmosphere: the state's reach into the room.
    translate(center.x, center.y) { scale(core * 1.06f, Offset.Zero) { drawCircle(atmosphere, radius = 1f) } }

    // 2. Chromatic fringe: light splitting at the rim of the glass.
    val fringeAlpha = 0.14f + 0.20f * level
    translate(center.x + core * 0.012f, center.y) {
        drawCircle(warm.copy(alpha = fringeAlpha), radius = core * 1.015f, style = Stroke(width = core * 0.030f))
    }
    translate(center.x - core * 0.012f, center.y) {
        drawCircle(cool.copy(alpha = fringeAlpha), radius = core * 1.015f, style = Stroke(width = core * 0.030f))
    }

    // 3. Body: a sphere, not a disc — the gradient's centre sits above the middle.
    translate(center.x, center.y) { scale(core, Offset.Zero) { drawCircle(body, radius = 1f) } }

    // 4. Inner shadow: depth at the lower edge.
    translate(center.x, center.y) { scale(core, Offset.Zero) { drawCircle(innerShadow, radius = 1f) } }

    // 5. Specular bloom: the highlight that says it is glass.
    translate(center.x, center.y) { scale(core * 0.92f, Offset.Zero) { drawCircle(specular, radius = 1f) } }

    // 6. Rim light: a slow sweep around the edge, brighter while working.
    rotate(t * 360f * (0.25f + motion.spin * 0.35f + 0.6f * mid), Offset.Zero) {
        translate(center.x, center.y) { scale(core, Offset.Zero) { drawCircle(rim, radius = 0.985f, style = Stroke(width = 0.02f)) } }
    }

    // 7. Ripples: live audio made visible. A quiet state keeps one slow ring, nothing more.
    val rings = when {
        maxRings <= 1 || level < 0.06f -> 1
        maxRings == 2 || level < 0.35f -> 2
        else -> 3
    }
    for (i in 0 until rings) {
        val f = OrbPhysics.ripple(t * motion.rippleRate + i * 0.13f, i, rings, level)
        val alpha = (1f - f) * (0.20f + 0.42f * level) * (0.7f + 0.3f * energy)
        drawCircle(
            color = tint.lift(0.35f).copy(alpha = alpha.coerceIn(0f, 0.6f)),
            radius = core * (1.05f + 1.35f * f),
            center = center,
            style = Stroke(width = 1f + 2.5f * level * (1f - f)),
        )
    }

    // 8. Motes: activity, orbiting with the state's energy and grain.
    for (m in motes) {
        val angle = OrbPhysics.particleAngle(m.base, t, m.speed, energy) + shimmer * 0.05f * motion.grain
        val distance = core * (m.distance * (1f + 0.06f * sway * motion.grain) + 0.10f * level)
        val dot = size.minDimension * m.radius * (if (m.front) 1.6f else 1f) * (0.7f + 0.5f * breath)
        val alpha = (0.10f + 0.30f * energy + 0.30f * level + 0.25f * high) * (if (m.front) 1f else 0.7f)
        drawCircle(
            color = Color.White.copy(alpha = alpha.coerceIn(0f, 0.75f)),
            radius = dot,
            center = center + Offset(cos(angle) * distance, sin(angle) * distance),
        )
    }
}

/** Brighter, for highlights. */
private fun Color.lift(amount: Float) = Color(
    red = (red + (1f - red) * amount).coerceIn(0f, 1f),
    green = (green + (1f - green) * amount).coerceIn(0f, 1f),
    blue = (blue + (1f - blue) * amount).coerceIn(0f, 1f),
    alpha = alpha,
)

/** Deeper, for the underside of the sphere. */
private fun Color.deep(amount: Float) = Color(
    red = (red * (1f - amount)).coerceIn(0f, 1f),
    green = (green * (1f - amount)).coerceIn(0f, 1f),
    blue = (blue * (1f - amount)).coerceIn(0f, 1f),
    alpha = alpha,
)

/** Rotate the hue of a colour: one half of the chromatic split. */
private fun Color.shift(degrees: Float, amount: Float): Color {
    val hsv = FloatArray(3)
    android.graphics.Color.colorToHSV(
        android.graphics.Color.rgb((red * 255).toInt(), (green * 255).toInt(), (blue * 255).toInt()), hsv,
    )
    hsv[0] = (hsv[0] + degrees + 360f) % 360f
    return Color(android.graphics.Color.HSVToColor(hsv)).copy(alpha = amount)
}
