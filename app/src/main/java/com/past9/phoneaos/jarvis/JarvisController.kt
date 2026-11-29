package com.past9.phoneaos.jarvis

import android.content.Context
import com.past9.phoneaos.data.SettingsStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * Wires the backend state stream to the orb and the voice layer.
 *
 * The URL is stored in a small preferences file rather than in the model settings,
 * so an unreachable backend never affects chat. With no URL the controller stays in
 * STANDBY and speaking still works through the on-device plan.
 */
class JarvisController(private val context: Context, private val settings: SettingsStore) {
    private val prefs = context.getSharedPreferences("jarvis_state", Context.MODE_PRIVATE)
    private var client: JarvisStateClient? = null
    private var collector: Job? = null
    private var connectionWatcher: Job? = null

    private val _state = MutableStateFlow(OperationalState.STANDBY)
    val state: StateFlow<OperationalState> = _state.asStateFlow()

    private val _lastEvent = MutableStateFlow<JarvisEvent?>(null)
    val lastEvent: StateFlow<JarvisEvent?> = _lastEvent.asStateFlow()

    private val _connection = MutableStateFlow(JarvisStateClient.Connection(false))
    val connection: StateFlow<JarvisStateClient.Connection> = _connection.asStateFlow()

    var baseUrl: String
        get() = prefs.getString("base_url", "") ?: ""
        set(value) {
            prefs.edit().putString("base_url", value.trim()).apply()
        }

    fun connect(scope: CoroutineScope) {
        disconnect()
        val url = baseUrl
        if (url.isBlank()) {
            _connection.value = JarvisStateClient.Connection(false, "no backend URL configured")
            return
        }
        val c = JarvisStateClient(context, url)
        client = c
        c.start(scope)
        collector = scope.launch { c.events.collect { _state.value = it.state; _lastEvent.value = it } }
        connectionWatcher = scope.launch { c.connection.collect { _connection.value = it } }
    }

    fun disconnect() {
        client?.stop()
        client = null
        collector?.cancel()
        connectionWatcher?.cancel()
        collector = null
        connectionWatcher = null
    }

    /** Plan with the backend when reachable, otherwise on device. */
    suspend fun speak(
        text: String,
        language: String? = null,
        emotion: Emotion = Emotion.WARM,
        style: DeliveryStyle? = null,
        intensity: Float = 0.5f,
    ): JarvisVoice.Result {
        val profile = VoiceProfiles.resolve(language ?: VoiceProfiles.detectLanguage(text), null)
        val instruction = client?.planVoice(text, language)
            ?: LocalVoicePlan.build(text, emotion, intensity, style ?: DeliveryStyle.WARM_FRIENDLY, profile)
        return JarvisVoice.speak(context, settings, instruction)
    }
}
