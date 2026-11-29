from __future__ import annotations


class BiliError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


class RiskControlError(BiliError):
    def __init__(self, code: int = -412, message: str = "risk control") -> None:
        super().__init__(code, message)


class AuthRequiredError(BiliError):
    def __init__(self, message: str = "login required") -> None:
        super().__init__(-101, message)


class ContentGoneError(BiliError):
    def __init__(self, message: str = "content gone") -> None:
        super().__init__(-404, message)


class DownloadPaused(Exception):
    pass


class DownloadAborted(Exception):
    pass
