from .claude_cli import ClaudeCLIAdapter
from .grok_cli import GrokCLIAdapter


def provider(name, config):
    if name == "grok":
        return GrokCLIAdapter(config)
    if name == "claude":
        return ClaudeCLIAdapter(config)
    raise ValueError("Unknown provider: {}".format(name))
