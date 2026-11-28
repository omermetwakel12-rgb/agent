package com.past9.phoneaos

import com.past9.phoneaos.jarvis.DeliveryStyle
import com.past9.phoneaos.jarvis.Emotion
import com.past9.phoneaos.jarvis.JarvisEvent
import com.past9.phoneaos.jarvis.LanguageHints
import com.past9.phoneaos.jarvis.LocalVoicePlan
import com.past9.phoneaos.jarvis.OperationalState
import com.past9.phoneaos.jarvis.RecognitionPreference
import com.past9.phoneaos.jarvis.SseFrameParser
import com.past9.phoneaos.jarvis.VoiceInstruction
import com.past9.phoneaos.jarvis.VoiceProfiles
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class JarvisCoreTest {

    @Test
    fun `sixteen emotions and three profiles exist`() {
        assertEquals(16, Emotion.entries.size)
        assertEquals(3, VoiceProfiles.ALL.size)
        assertEquals(Emotion.PLAYFUL, Emotion.from("playful"))
        assertEquals(Emotion.NEUTRAL, Emotion.from("not-a-real-emotion"))
    }

    @Test
    fun `fifteen operational states with orb and speech policy`() {
        assertEquals(15, OperationalState.entries.size)
        val error = OperationalState.from("error")
        assertEquals(Emotion.CONCERNED, error.tone)
        assertTrue(error.speechRequired)
        assertFalse(error.interruptible)
        assertFalse(error.allowsLevity)
        assertTrue(OperationalState.EXECUTING.orb.energy > OperationalState.STANDBY.orb.energy)
    }

    @Test
    fun `arabic is detected from script and english keeps its accent`() {
        assertEquals("ar", VoiceProfiles.detectLanguage("مرحباً جارفيس، ابحث عن الأدوات"))
        assertEquals("en-GB", VoiceProfiles.detectLanguage("Good evening, sir", "en-GB"))
        assertEquals("en-US", VoiceProfiles.detectLanguage("Hey there", "en-US"))
    }

    @Test
    fun `arabic profile is right to left with genuine dialects marked`() {
        val arabic = VoiceProfiles.forKey("ar")
        assertTrue(arabic.rtl)
        assertEquals("ar-MSA", arabic.defaultDialect)
        val dialects = arabic.dialects.associateBy { it.code }
        assertTrue(dialects.getValue("ar-MSA").supportedByModel)
        assertFalse(dialects.getValue("ar-SA").supportedByModel)
    }

    @Test
    fun `british pauses are longer than american`() {
        assertTrue(VoiceProfiles.forKey("en-GB").sentencePauseMs > VoiceProfiles.forKey("en-US").sentencePauseMs)
    }

    @Test
    fun `code switching produces both languages`() {
        val segments = VoiceProfiles.segments("اشرح لي الـ API design please")
        val languages = segments.map { it.second }.toSet()
        assertTrue(languages.contains("ar"))
        assertTrue(languages.any { it.startsWith("en") })
    }

    @Test
    fun `sse parser emits one frame per blank line`() {
        val parser = SseFrameParser()
        assertEquals(null, parser.accept("event: state"))
        assertEquals(null, parser.accept("id: 7"))
        assertEquals(null, parser.accept("data: {\"state\":\"listening\"}"))
        val frame = parser.accept("")
        assertNotNull(frame)
        assertEquals("state", frame!!.event)
        assertEquals(7L, frame.id)
        assertEquals("{\"state\":\"listening\"}", frame.data)
        assertEquals(null, parser.accept(": keep-alive"))
    }

    @Test
    fun `backend event parses into a state`() {
        val json = """{"id":42,"state":"executing","previous":"thinking","reason":"tool call started","payload":{"step":"write files"}}"""
        val event = JarvisEvent.parse(json)
        assertNotNull(event)
        assertEquals(42L, event!!.id)
        assertEquals(OperationalState.EXECUTING, event.state)
        assertEquals(OperationalState.THINKING, event.previous)
        assertEquals("write files", event.payload.optString("step"))
    }

    @Test
    fun `voice instruction parses backend payload including limitations`() {
        val json = JSONObject()
            .put("language", "ar")
            .put("accent", "ar")
            .put("voice_id", "jarvis-ar-default")
            .put("engine", "piper")
            .put("speed", 0.95)
            .put("pitch_semitones", -0.2)
            .put(
                "emotion",
                JSONObject().put("emotion", "empathetic").put("intensity", 0.65).put("style", "calm_reassuring"),
            )
            .put(
                "segments",
                JSONArray().put(JSONObject().put("index", 0).put("text", "أنا هنا.").put("language", "ar")),
            )
            .put("pauses", JSONArray().put(JSONObject().put("after_segment", 0).put("ms", 340).put("kind", "sentence")))
            .put("events", JSONArray())
            .put("limitations", JSONArray().put("piper has no emotional conditioning"))

        val instruction = VoiceInstruction.fromJson(json)
        assertEquals("ar", instruction.language)
        assertEquals(Emotion.EMPATHETIC, instruction.emotion)
        assertEquals(DeliveryStyle.CALM_REASSURING, instruction.style)
        assertEquals("أنا هنا.", instruction.text)
        assertEquals(1, instruction.limitations.size)
        assertFalse(instruction.hasLaughter)
    }

    @Test
    fun `local plan adds arabic sentence pauses and reports its limits`() {
        val plan = LocalVoicePlan.build(
            "سأشرح الأمر. الأمر بسيط، لكنه مهم.",
            Emotion.SERIOUS,
            0.7f,
            DeliveryStyle.CINEMATIC,
            VoiceProfiles.forKey("ar"),
        )
        assertEquals("ar", plan.language)
        assertTrue(plan.pauses.isNotEmpty())
        assertTrue(plan.pauses.all { it.ms > 0 })
        assertTrue(plan.limitations.any { it.contains("engine capabilities") })
        assertTrue(plan.speed < 1.05f)
    }

    @Test
    fun `laughter is only claimed when the plan carries it`() {
        val calm = LocalVoicePlan.build("تمام.", Emotion.CALM, 0.4f, DeliveryStyle.CALM_REASSURING, VoiceProfiles.forKey("en-US"))
        assertFalse(calm.hasLaughter)
    }

    @Test
    fun `recognition hints follow the chosen preference`() {
        assertEquals(listOf("ar"), LanguageHints.hints(RecognitionPreference.ARABIC))
        assertEquals(listOf("en-GB"), LanguageHints.hints(RecognitionPreference.ENGLISH_GB))
        assertEquals(listOf("ar", "en"), LanguageHints.hints(RecognitionPreference.ARABIC_AND_ENGLISH))
    }

    @Test
    fun `transcript language is detected from the script`() {
        assertEquals("ar", LanguageHints.detect("مرحباً جارفيس، هل يمكنك مساعدتي؟"))
        assertEquals("en", LanguageHints.detect("Hey Jarvis, can you help me?"))
        assertEquals("", LanguageHints.detect("12345 ?!"))
    }

    @Test
    fun `arabic mixed with english is reported as code switching`() {
        assertTrue(LanguageHints.isCodeSwitched("افتح الـ browser وابحث عن أفضل أدوات AI"))
        assertFalse(LanguageHints.isCodeSwitched("مرحباً جارفيس، كيف حالك اليوم؟"))
        assertFalse(LanguageHints.isCodeSwitched("Hey Jarvis, how are you today?"))
    }

    @Test
    fun `reply locale keeps the chosen accent and switches to arabic for arabic speech`() {
        assertEquals("en-GB", LanguageHints.replyLocale("Good evening, sir.", RecognitionPreference.ENGLISH_GB))
        assertEquals("en-US", LanguageHints.replyLocale("Good evening, sir.", RecognitionPreference.ENGLISH_US))
        assertEquals("ar", LanguageHints.replyLocale("مساء الخير يا سيدي.", RecognitionPreference.ENGLISH_GB))
    }
}
