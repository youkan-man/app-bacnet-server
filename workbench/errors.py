class WorkbenchError(Exception):
    """Stable application error independent of HTTP."""

    def __init__(self, code: str, message: str, status: int = 400, outcome: str = "not_applied"):
        super().__init__(message)
        self.code, self.status, self.outcome = code, status, outcome

    def document(self) -> dict:
        return {"code": self.code, "message": str(self), "outcome": self.outcome}
