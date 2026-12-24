package com.shouldersurfing.privacy

enum class PrivacyMode(val storedValue: String) {
    MONITOR_ONLY("monitor"),
    SECURE("secure"),
    ALWAYS_COVER("always_cover");

    companion object {
        fun fromStoredValue(value: String?): PrivacyMode =
            entries.firstOrNull { it.storedValue == value } ?: SECURE
    }
}
