package com.past9.phoneaos.jarvis

/**
 * Three first-class voice profiles. Arabic is not a fallback: it carries its own
 * dialect list, right-to-left flag and pause profile.
 */
data class Dialect(val code: String, val label: String, val supportedByModel: Boolean)

data class VoiceProfile(
    val key: String,
    val language: String,
    val accent: String,
    val displayName: String,
    val bcp47: String,
    val rtl: Boolean,
    val dialects: List<Dialect>,
    val defaultDialect: String?,
    val sentencePauseMs: Int,
    val clausePauseMs: Int,
)

object VoiceProfiles {
    val ARABIC_DIALECTS = listOf(
        Dialect("ar-MSA", "Modern Standard Arabic", true),
        Dialect("ar-EG", "Egyptian Arabic", true),
        Dialect("ar-SA", "Gulf / Saudi Arabic", false),
        Dialect("ar-MA", "Moroccan Arabic", false),
        Dialect("ar-LB", "Levantine Arabic", false),
    )

    val ALL: List<VoiceProfile> = listOf(
        VoiceProfile("ar", "ar", "ar", "العربية (فصحى)", "ar", true, ARABIC_DIALECTS, "ar-MSA", 340, 150),
        VoiceProfile("en-GB", "en", "en-GB", "British English", "en-GB", false, emptyList(), null, 300, 130),
        VoiceProfile("en-US", "en", "en-US", "American English", "en-US", false, emptyList(), null, 280, 120),
    )

    val DEFAULT = "en-US"

    fun forKey(key: String?): VoiceProfile = ALL.firstOrNull { it.key == key } ?: ALL.first { it.key == DEFAULT }

    fun resolve(language: String?, accent: String?): VoiceProfile {
        ALL.firstOrNull { it.key == accent }?.let { return it }
        ALL.firstOrNull { it.key == language }?.let { return it }
        if (language == "ar" || accent?.startsWith("ar") == true) return forKey("ar")
        return forKey(DEFAULT)
    }

    private val ARABIC = Regex("[\\u0600-\\u06FF\\u0750-\\u077F\\u08A0-\\u08FF]")
    private val LATIN = Regex("[A-Za-z]")

    /** Arabic wins on script; an English detection keeps the configured accent. */
    fun detectLanguage(text: String, fallback: String = DEFAULT): String {
        val letters = text.filter { it.isLetter() || ARABIC.matches(it.toString()) }
        if (letters.isEmpty()) return fallback
        val arabic = letters.count { ARABIC.matches(it.toString()) }
        if (arabic.toFloat() / letters.length >= 0.25f) return "ar"
        return if (LATIN.containsMatchIn(text)) {
            if (fallback.startsWith("en")) fallback else "en-US"
        } else fallback
    }

    /** Split mixed Arabic/English text so each span can use the right voice. */
    fun segments(text: String, fallback: String = DEFAULT): List<Pair<String, String>> {
        val out = mutableListOf<Pair<String, String>>()
        for (token in text.split(Regex("(?<=\\s)|(?=\\s)"))) {
            if (token.isBlank()) {
                if (out.isNotEmpty()) out[out.lastIndex] = (out.last().first + token) to out.last().second
                continue
            }
            val lang = detectLanguage(token, fallback)
            if (out.isNotEmpty() && out.last().second == lang) out[out.lastIndex] = (out.last().first + token) to out.last().second
            else out.add(token to lang)
        }
        return out.filter { it.first.isNotBlank() }
    }
}
