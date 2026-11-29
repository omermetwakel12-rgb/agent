package com.past9.phoneaos.ui.screens

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.MicOff
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import com.past9.phoneaos.R
import com.past9.phoneaos.jarvis.EmotionalOrb
import com.past9.phoneaos.jarvis.OperationalState
import com.past9.phoneaos.jarvis.OrbAudio
import com.past9.phoneaos.jarvis.OrbMood
import com.past9.phoneaos.jarvis.OrbQuality

/**
 * The orb, alone on the screen.
 *
 * Nothing else competes with it: a dark room tinted by the current state, the orb, one
 * line saying what JARVIS is doing, and two quiet controls. Tapping the orb starts or
 * stops listening; holding it leaves. Each state change is felt as a soft haptic.
 */
@Composable
fun OrbScreen(
    state: OperationalState,
    detail: String,
    listening: Boolean,
    speaking: Boolean,
    level: Float,
    low: Float = 0f,
    mid: Float = 0f,
    high: Float = 0f,
    /** The animation state; by default the one this operational state means. */
    mood: OrbMood = OrbMood.of(state),
    /** Live audio, read in the draw phase so samples never recompose this screen. */
    audio: OrbAudio? = null,
    onClose: () -> Unit,
    onMic: () -> Unit,
    onStop: (() -> Unit)? = null,
) {
    val haptics = LocalHapticFeedback.current
    val tintState = animateColorAsState(Color(state.orb.hue), tween(900), label = "orb-room")
    val tint = tintState.value
    val quality = rememberOrbQuality()

    // The room takes the state's colour, dimmed almost to black at the edges.
    Box(
        Modifier.fillMaxSize().background(
            Brush.radialGradient(
                colors = listOf(tint.copy(alpha = 0.16f), Color(0xFF070A11), Color(0xFF020306)),
                center = Offset(0.5f, 0.38f),
                radius = 1400f,
            ),
        ),
    ) {
        // Edge lighting: while JARVIS speaks (or listens) the screen's rim picks up the
        // voice, fading in and out with it. Nothing is drawn when it is silent.
        // Read in the draw phase like the orb itself: the rim follows the voice without
        // recomposing the screen ten times a second.
        val edge = remember { FloatArray(1) }
        Box(
            Modifier.fillMaxSize().drawBehind {
                val live = audio?.level ?: level
                val target = when {
                    speaking -> 0.10f + 0.26f * live
                    listening -> 0.06f + 0.18f * live
                    else -> 0f
                }
                edge[0] += (target - edge[0]) * 0.10f
                if (edge[0] > 0.002f) {
                    drawRect(
                        Brush.radialGradient(
                            0f to Color.Transparent,
                            0.58f to Color.Transparent,
                            1f to tint.copy(alpha = edge[0]),
                            center = Offset(size.width / 2f, size.height * 0.46f),
                            radius = maxOf(size.width, size.height) * 0.78f,
                        ),
                    )
                }
            },
        )
        OrbClose(onClose)
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val orbSide = minOf(maxWidth * 0.82f, maxHeight * 0.46f)
            Column(
                Modifier.fillMaxSize().padding(bottom = 36.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                OrbTarget(
                    label = stringResource(R.string.orb_target),
                    onMic = onMic,
                    onLongPress = onClose,
                ) {
                    EmotionalOrb(
                        state = state, amplitude = level, size = orbSide, low = low, mid = mid, high = high,
                        quality = quality, mood = mood, audio = audio,
                    )
                }
                Spacer(Modifier.height(44.dp))
                Text(
                    text = state.label.uppercase(),
                    style = MaterialTheme.typography.labelMedium.copy(letterSpacing = 6.sp),
                    color = tint.lift(0.35f),
                )
                Spacer(Modifier.height(14.dp))
                AnimatedContent(
                    targetState = detail,
                    transitionSpec = { fadeIn(tween(260)) togetherWith fadeOut(tween(180)) },
                    label = "orb-detail",
                ) { line ->
                    Text(
                        text = line,
                        style = MaterialTheme.typography.bodyMedium,
                        color = Color(0xFFC7D2E0).copy(alpha = 0.72f),
                        textAlign = TextAlign.Center,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.widthIn(max = 300.dp),
                    )
                }
                Spacer(Modifier.height(40.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(18.dp), verticalAlignment = Alignment.CenterVertically) {
                    OrbButton(
                        icon = if (listening) Icons.Rounded.MicOff else Icons.Rounded.Mic,
                        label = stringResource(if (listening) R.string.orb_stop_listening else R.string.orb_start_listening),
                        active = listening,
                        tint = tint,
                        onClick = { haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove); onMic() },
                    )
                    if (onStop != null) {
                        OrbButton(
                            icon = Icons.Rounded.Stop,
                            label = stringResource(R.string.orb_stop_speaking),
                            active = speaking,
                            tint = tint,
                            onClick = { haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove); onStop() },
                        )
                    }
                }
            }
        }
    }
}

/** Rendering budget from the device itself: low-RAM phones get the light field. */
@Composable
private fun rememberOrbQuality(): OrbQuality {
    val context = LocalContext.current
    return remember(context) {
        val am = context.getSystemService(android.app.ActivityManager::class.java)
        when {
            am?.isLowRamDevice == true -> OrbQuality.PERFORMANCE
            android.os.Build.VERSION.SDK_INT >= 31 -> OrbQuality.HIGH
            else -> OrbQuality.BALANCED
        }
    }
}

/** The orb is the button: tap toggles the microphone, a long press leaves. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun OrbTarget(label: String, onMic: () -> Unit, onLongPress: () -> Unit, orb: @Composable () -> Unit) {
    val interaction = remember { MutableInteractionSource() }
    Box(
        Modifier
            .combinedClickable(
                interactionSource = interaction,
                indication = null,
                onClick = onMic,
                onLongClick = onLongPress,
            )
            .semantics { contentDescription = label },
    ) { orb() }
}

@Composable
private fun OrbClose(onClose: () -> Unit) {
    val haptics = LocalHapticFeedback.current
    Box(Modifier.statusBarsPadding().padding(8.dp)) {
        Surface(
            onClick = { haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove); onClose() },
            shape = CircleShape,
            color = Color.White.copy(alpha = 0.06f),
            modifier = Modifier.size(40.dp),
        ) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Icon(Icons.Rounded.Close, stringResource(R.string.orb_close), tint = Color.White.copy(alpha = 0.55f), modifier = Modifier.size(18.dp))
            }
        }
    }
}

@Composable
private fun OrbButton(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    active: Boolean,
    tint: Color,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (active) tint.copy(alpha = 0.22f) else Color.White.copy(alpha = 0.05f),
        modifier = Modifier.size(56.dp),
    ) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Icon(
                icon,
                label,
                tint = if (active) tint.lift(0.5f) else Color.White.copy(alpha = 0.62f),
                modifier = Modifier.size(22.dp),
            )
        }
    }
}

/** A small glowing pill for the chat bar that opens the orb. */
@Composable
fun OrbEntry(onClick: () -> Unit, tint: Color = MaterialTheme.colorScheme.primary) {
    Surface(onClick = onClick, shape = CircleShape, color = tint.copy(alpha = 0.12f), modifier = Modifier.size(40.dp)) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Icon(Icons.Rounded.GraphicEq, stringResource(R.string.orb_open), tint = tint, modifier = Modifier.size(20.dp))
        }
    }
}

/** Brighter, for text and icons on the tint. */
private fun Color.lift(amount: Float) = Color(
    red = (red + (1f - red) * amount).coerceIn(0f, 1f),
    green = (green + (1f - green) * amount).coerceIn(0f, 1f),
    blue = (blue + (1f - blue) * amount).coerceIn(0f, 1f),
    alpha = alpha,
)
