# Security policy

## Reporting a vulnerability

Use GitHub’s private vulnerability reporting or a private repository security
advisory. Do not publish exploit details in a public issue.

Include:

- affected version or commit;
- operating system and Python version;
- SDR hardware, when relevant;
- reproduction steps;
- security impact;
- suggested mitigation, if known.

## Security boundaries

Airband:

- streams receive-only IQ from local USB hardware;
- writes WAV recordings to a user-selected local directory;
- reads local TOML and bundled JSON;
- optionally opens strictly validated LiveATC HTTPS airport-search pages;
- does not expose a network server;
- does not include a transmit path.

RF reception quality, missed transmissions, channel correctness and aviation
operational suitability are safety limitations, not security guarantees.

