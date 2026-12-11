"""Xiaomi cloud exceptions (shared by auth.py and cloud.py)."""

from __future__ import annotations


class XiaomiCloudError(Exception):
    """Generic Xiaomi cloud error."""


class XiaomiConnectionError(XiaomiCloudError):
    """Xiaomi servers could not be reached."""


class XiaomiCloudAuthError(XiaomiCloudError):
    """Wrong credentials or expired session: a new login is needed."""


class XiaomiCloudApiError(XiaomiCloudError):
    """The API answered with an error code."""

    def __init__(self, code: int | None, message: str) -> None:
        super().__init__(f"Xiaomi cloud error {code}: {message}")
        self.code = code
        self.message = message


class XiaomiLoginStepRequired(XiaomiCloudError):
    """The login needs an extra step from the user (captcha or verification)."""


class XiaomiCaptchaRequired(XiaomiLoginStepRequired):
    """Xiaomi asks for a captcha; ``image`` holds the picture."""

    def __init__(self, image: bytes, content_type: str = "image/jpeg") -> None:
        super().__init__("captcha required")
        self.image = image
        self.content_type = content_type


class XiaomiVerificationRequired(XiaomiLoginStepRequired):
    """Xiaomi sent a code by SMS or email (two-step verification)."""

    def __init__(self, method: str, target: str) -> None:
        super().__init__(f"verification required via {method}")
        self.method = method  # "phone" | "email"
        self.target = target  # masked destination, e.g. "+34*****12"
