package com.past9.phoneaos.jarvis

/** Which languages JARVIS asks the recogniser to listen for. */
enum class RecognitionPreference(val label: String) {
    ARABIC("Arabic"),
    ENGLISH_GB("British English"),
    ENGLISH_US("American English"),
    ARABIC_AND_ENGLISH("Arabic and English"),
    AUTO("Detect automatically"),
}

/**
 * Language hints and transcript language detection for speech recognition.
 *
 * The recogniser gets a hint list, not a single language, because Arabic and
 * English are routinely mixed in one sentence. Detection here is script based:
 * it separates Arabic from Latin text and reports code-switching, but it cannot
 * tell British from American English, so callers keep the requested accent for
 * that choice.
 */
object LanguageHints {
    const val ARABIC = "ar"
    const val ENGLISH = "en"
    const val ENGLISH_GB = "en-GB"
    const val ENGLISH_US = "en-US"

    private val arabicBlocks = charArrayOf('\u0600', '\u06FF', '\u0750', '\u077F', '\u08A0', '\u08FF', '\uFB50', '\uFDFF', '\uFE70', '\uFEFF')

    fun hints(preference: RecognitionPreference): List<String> = when (preference) {
        RecognitionPreference.ARABIC -> listOf(ARABIC)
        RecognitionPreference.ENGLISH_GB -> listOf(ENGLISH_GB)
        RecognitionPreference.ENGLISH_US -> listOf(ENGLISH_US)
        RecognitionPreference.ARABIC_AND_ENGLISH, RecognitionPreference.AUTO -> listOf(ARABIC, ENGLISH)
    }

    fun isArabicLetter(c: Char): Boolean {
        var i = 0
        while (i < arabicBlocks.size) {
            if (c >= arabicBlocks[i] && c <= arabicBlocks[i + 1]) return true
            i += 2
        }
        return false
    }

    fun arabicLetterRatio(text: String): Double {
        var arabic = 0
        var latin = 0
        for (c in text) {
            when {
                isArabicLetter(c) -> arabic++
                c in 'a'..'z' || c in 'A'..'Z' -> latin++
            }
        }
        val total = arabic + latin
        return if (total == 0) 0.0 else arabic.toDouble() / total
    }

    /** "ar", "en", or "" when the text carries no letters at all. */
    fun detect(text: String): String {
        val ratio = arabicLetterRatio(text)
        val hasArabic = text.any { isArabicLetter(it) }
        val hasLatin = text.any { it in 'a'..'z' || it in 'A'..'Z' }
        return when {
            hasArabic && !hasLatin -> ARABIC
            hasLatin && !hasArabic -> ENGLISH
            !hasArabic && !hasLatin -> ""
            ratio >= 0.5 -> ARABIC
            else -> ENGLISH
        }
    }

    /** True when both scripts carry a meaningful share of the sentence. */
    fun isCodeSwitched(text: String): Boolean {
        var arabic = 0
        var latin = 0
        for (c in text) {
            when {
                isArabicLetter(c) -> arabic++
                c in 'a'..'z' || c in 'A'..'Z' -> latin++
            }
        }
        val total = arabic + latin
        if (total < 6) return false
        return arabic.toDouble() / total >= 0.2 && latin.toDouble() / total >= 0.2
    }

    /**
     * Locale to speak a reply in, given what was recognised and the accent the
     * user chose. Arabic wins when the sentence is mostly Arabic; otherwise the
     * chosen English accent is kept.
     */
    fun replyLocale(text: String, preference: RecognitionPreference): String = when (detect(text)) {
        ARABIC -> ARABIC
        ENGLISH -> when (preference) {
            RecognitionPreference.ENGLISH_GB -> ENGLISH_GB
            RecognitionPreference.ENGLISH_US -> ENGLISH_US
            else -> ENGLISH_GB
        }
        else -> hints(preference).first()
    }
}
