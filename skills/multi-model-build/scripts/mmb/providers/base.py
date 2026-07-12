import shutil
import time

from ..errors import EXIT_PROVIDER, MMBError
from ..schema import parse_structured_output
from ..security import provider_environment
from ..util import run_command


class ProviderAdapter:
    provider_name = "provider"

    def __init__(self, config):
        self.root_config = config
        self.config = config["providers"][self.provider_name]

    def executable(self):
        configured = self.config.get("executable")
        resolved = configured or shutil.which(self.provider_name)
        if not resolved:
            raise MMBError(
                "MMB_PROVIDER_MISSING", "provider", "{} executable was not found.".format(self.provider_name),
                exit_code=EXIT_PROVIDER, recovery_actions=[self.remediation()],
            )
        return resolved

    def parse(self, text, schema_name):
        return parse_structured_output(text, schema_name)

    def environment(self):
        return provider_environment(self.provider_name, self.root_config)

    def run_probe(self, argv, timeout=30, retry_if=None):
        attempts = max(1, int(self.config.get("probe_attempts", 2)))
        delay = max(0.0, float(self.config.get("probe_retry_delay_seconds", 0.2)))
        result = None
        used = 0
        for index in range(attempts):
            used = index + 1
            result = run_command(argv, timeout=timeout, env=self.environment())
            should_retry = retry_if(result) if retry_if else result.exit_code != 0
            if not should_retry or used >= attempts:
                break
            time.sleep(delay)
        return result, used

    def remediation(self):
        return "Install and authenticate {}.".format(self.provider_name)
