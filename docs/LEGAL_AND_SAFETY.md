# Legal and safety

Airband is receive-only educational software.

It **must not be used for aviation operations in any form**, including:

- navigation;
- flight planning;
- traffic separation;
- dispatch or operational monitoring;
- safety decisions;
- emergency or safety-of-life reliance.

It is not certified aviation equipment. Software, USB buses, consumer SDRs,
antennas, audio drivers, computers and Internet feeds can fail, delay, distort
or omit communications.

## User responsibility

The user is responsible for compliance with applicable radio,
communications, aviation, privacy, recording and data-protection law in their
jurisdiction. This repository does not provide legal advice.

## Receive-only implementation

The application contains no:

- transmit UI;
- transmit CLI option;
- transmit buffer;
- HackRF TX initialization;
- RTL-SDR transmit path;
- SoapySDR transmit path;
- external transmit command.

The legal acknowledgement is required before hardware initialization during
interactive startup. Headless use requires `--accept-legal`.

## Recordings

Automatic recording is a technical feature, not permission to record, retain,
share or publish communications. Disable it when not lawful or appropriate:

```sh
airband --no-record
```

## External audio

LiveATC links are third-party airport searches. They do not guarantee current
coverage, availability, completeness, delay, service identity or correspondence
with an ERSA-listed frequency.

