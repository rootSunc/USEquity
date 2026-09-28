class LakeError(ValueError):
    """A machine-readable failure that never implies an empty successful result."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)

    def as_dict(self):
        return {"code": self.code, "message": str(self)}
