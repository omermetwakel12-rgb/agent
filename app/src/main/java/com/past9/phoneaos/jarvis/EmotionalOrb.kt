package com.past9.phoneaos.jarvis

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.sin

/**
 * The energy orb. Every parameter comes from the current operational state, so the
 * animation is a readout of what JARVIS is doing, not decoration. `amplitude` is the
 * live playback level while speaking (0f when silent).
 */
@Composable
fun EmotionalOrb(
    state: OperationalState,
    amplitude: Float = 0f,
    modifier: Modifier = Modifier,
    size: Dp = 180.dp,
) {
    val style = state.orb
    val transition = rememberInfiniteTransition(label = "jarvis-orb")
    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(1200, easing = LinearEasing), RepeatMode.Restart),
        label = "phase",
    )
    val base = Color(style.hue)

    Canvas(modifier.size(size)) {
        val minSide = this.size.minDimension
        val level = amplitude.coerceIn(0f, 1f)
        val pulse = if (style.pulseHz <= 0f) 1f
        else 1f + 0.06f * sin(phase * 2f * PI.toFloat() * style.pulseHz * 2f)
        val radius = minSide / 2f * (0.55f + 0.28f * style.energy + 0.12f * level) * pulse

        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(base.copy(alpha = 0.95f), base.copy(alpha = 0.45f), Color.Transparent),
                center = center,
                radius = radius * 1.6f,
            ),
            radius = radius,
            center = center,
        )
        drawCircle(
            color = base.copy(alpha = 0.30f + 0.25f * style.energy),
            radius = radius * 1.18f,
            center = center,
            style = Stroke(width = 2f),
        )
        drawCircle(
            color = Color.White.copy(alpha = 0.18f),
            radius = radius * 0.22f,
            center = center.copy(x = center.x - radius * 0.25f, y = center.y - radius * 0.28f),
        )
    }
}
