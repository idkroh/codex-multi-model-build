# Security Policy

## Reporting a vulnerability

Do not disclose exploitable security issues in a public issue. Use GitHub's private vulnerability reporting feature for this repository. If that feature is unavailable, contact the repository owner privately before publishing details.

Include the affected version or commit, reproduction steps, impact, and any suggested mitigation. Remove credentials, private source, provider output, and personal information from the report.

## Security boundaries

This project launches third-party model CLIs and applies patches to local repositories. Review configuration overrides before use, keep separately billed API access disabled unless explicitly authorized, and inspect the final decision record and patch before integration.

The project does not guarantee that model output is safe. Its controls reduce risk through isolation, explicit path contracts, secret scanning, subprocess restrictions, review gates, stale-state detection, and guarded integration.
