import json


EXIT_CONFIGURATION = 2
EXIT_PROVIDER = 3
EXIT_SAFETY = 4
EXIT_QUALITY = 5
EXIT_BLOCKED = 6


class MMBError(Exception):
    def __init__(self, code, category, message, exit_code=EXIT_CONFIGURATION,
                 recovery_actions=None, details=None, recoverable=True):
        super().__init__(message)
        self.code = code
        self.category = category
        self.message = message
        self.exit_code = exit_code
        self.recovery_actions = recovery_actions or []
        self.details = details or {}
        self.recoverable = recoverable

    def as_dict(self):
        return {
            "error_code": self.code,
            "category": self.category,
            "message": self.message,
            "recoverable": self.recoverable,
            "recovery_actions": self.recovery_actions,
            "details": self.details,
        }

    def __str__(self):
        return json.dumps(self.as_dict(), sort_keys=True)
