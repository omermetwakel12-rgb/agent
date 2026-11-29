package com.past9.phoneaos.jarvis

import android.content.Context
import com.past9.phoneaos.agent.sharedHttp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * Subscribes to the backend state stream and survives reconnects.
 *
 * The last event id is persisted, so after a restart the phone asks only for what
 * it missed instead of rebuilding state locally. A dropped connection leaves the
 * last known state in place and retries with exponential backoff.
 */
class JarvisStateClient(
    context: Context,
    private val baseUrl: String,
    private val http: OkHttpClient = sharedHttp,
) {
    data class Connection(val connected: Boolean, val error: String? = null)

    private val prefs = context.getSharedPreferences("jarvis_state", Context.MODE_PRIVATE)
    private val _events = MutableSharedFlow<JarvisEvent>(
        replay = 1,
        extraBufferCapacity = 64,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val events: SharedFlow<JarvisEvent> = _events.asSharedFlow()
    private val _connection = MutableStateFlow(Connection(false))
    val connection: StateFlow<Connection> = _connection.asStateFlow()
    private var job: Job? = null

    val lastEventId: Long get() = prefs.getLong("last_event_id", 0L)

    fun start(scope: CoroutineScope) {
        if (job?.isActive == true) return
        job = scope.launch(Dispatchers.IO) { loop() }
    }

    fun stop() {
        job?.cancel()
        job = null
        _connection.value = Connection(false, "stopped")
    }

    private suspend fun loop() {
        var backoff = 1_000L
        while (currentCoroutineContext().isActive) {
            try {
                streamOnce()
                backoff = 1_000L
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _connection.value = Connection(false, e.message ?: e::class.java.simpleName)
            }
            delay(backoff)
            backoff = (backoff * 2).coerceAtMost(30_000L)
        }
    }

    private suspend fun streamOnce() = withContext(Dispatchers.IO) {
        val request = Request.Builder()
            .url("${baseUrl.trimEnd('/')}/events")
            .header("Accept", "text/event-stream")
            .apply { if (lastEventId > 0) header("Last-Event-ID", lastEventId.toString()) }
            .build()
        http.newCall(request).execute().use { response ->
            if (!response.isSuccessful) error("HTTP ${response.code}")
            _connection.value = Connection(true)
            val source = response.body?.source() ?: error("empty event stream")
            val parser = SseFrameParser()
            while (currentCoroutineContext().isActive) {
                val line = source.readUtf8Line() ?: break
                val frame = parser.accept(line) ?: continue
                if (frame.event != "state") continue
                val event = JarvisEvent.parse(frame.data) ?: continue
                prefs.edit().putLong("last_event_id", event.id).apply()
                _events.emit(event)
            }
        }
    }

    /** Ask the backend to plan a performance; returns null if it cannot. */
    suspend fun planVoice(text: String, language: String?): VoiceInstruction? = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("text", text).apply { language?.let { put("language", it) } }
            val request = Request.Builder()
                .url("${baseUrl.trimEnd('/')}/voice/plan")
                .post(body.toString().toRequestBody("application/json".toMediaType()))
                .build()
            http.newCall(request).execute().use { response ->
                if (!response.isSuccessful) return@use null
                val json = JSONObject(response.body?.string() ?: return@use null)
                VoiceInstruction.fromJson(json.getJSONObject("instruction"))
            }
        }.getOrNull()
    }
}
