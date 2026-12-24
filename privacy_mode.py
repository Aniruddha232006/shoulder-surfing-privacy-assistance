from enum import Enum


class PrivacyMode(str, Enum):
    MONITOR = "monitor"
    SECURE = "secure"
    ALWAYS_COVER = "always_cover"


def should_cover(
    mode: PrivacyMode,
    monitoring: bool,
    has_unapproved_viewer: bool,
    camera_unavailable: bool = False,
) -> bool:
    if not monitoring or mode is PrivacyMode.MONITOR:
        return False
    if mode is PrivacyMode.ALWAYS_COVER:
        return True
    return has_unapproved_viewer or camera_unavailable
