package com.past9.phoneaos.jarvis

import org.json.JSONObject

/** One Server-Sent-Event frame. */
data class SseFrame(val event: String?, val id: Long?, val data: String)

/**
 * Incremental SSE parser: feed it lines, it returns a frame on each blank line.
 * Comment lines (`: keep-alive`) are ignored, as the spec requires.
 */
class SseFrameParser {
    private var event: String? = null
    private var id: Long? = null
    private val data = StringBuilder()
    private var hasData = false

    fun accept(line: String): SseFrame? {
        if (line.isEmpty()) {
            if (!hasData) {
                reset()
                return null
            }
            val frame = SseFrame(event, id, data.toString())
            reset()
            return frame
        }
        if (line.startsWith(":")) return null
        val colon = line.indexOf(':')
        val field = if (colon < 0) line else line.substring(0, colon)
        var value = if (colon < 0) "" else line.substring(colon + 1)
        if (value.startsWith(" ")) value = value.substring(1)
        when (field) {
            "event" -> event = value
            "id" -> id = value.toLongOrNull()
            "data" -> {
                if (hasData) data.append('\n')
                data.append(value)
                hasData = true
            }
        }
        return null
    }

    private fun reset() {
        event = null
        id = null
        data.setLength(0)
        hasData = false
    }
}

/** A state transition pushed by the backend. */
data class JarvisEvent(
    val id: Long,
    val state: OperationalState,
    val previous: OperationalState?,
    val reason: String,
    val payload: JSONObject,
) {
    companion object {
        fun parse(json: String): JarvisEvent? = runCatching {
            val obj = JSONObject(json)
            JarvisEvent(
                id = obj.optLong("id"),
                state = OperationalState.from(obj.optString("state")),
                previous = obj.optString("previous").takeIf { it.isNotEmpty() && it != "null" }?.let { OperationalState.from(it) },
                reason = obj.optString("reason"),
                payload = obj.optJSONObject("payload") ?: JSONObject(),
            )
        }.getOrNull()
    }
}
