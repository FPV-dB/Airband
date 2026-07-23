# RF Event Scanner

`airband rfscan` is a receive-only wideband signal-event scanner for HackRF
One. It asks what kind of RF event occurred, rather than assuming every active
frequency is analogue voice.

The first release provides:

- local noise-floor estimation and contiguous-bin activity detection;
- multi-event tracking with bounded IQ pre-roll and post-roll;
- centre frequency, occupied bandwidth, relative peak/mean power, SNR,
  duration, drift, crest factor, kurtosis and spectral-flatness estimates;
- AM/FM, speech, FSK, tone and frequency-state features;
- conservative classifications for AM/NFM voice-like activity, two-level FSK,
  POCSAG candidates, DTMF, pure tones, carriers and unknown events;
- known-channel labels imported from JSON or CSV;
- structured metadata, spectrum CSV and ANSI waterfall-slice archives;
- optional raw signed 8-bit interleaved IQ;
- demodulated WAV or MP3 event audio.

Measurements are uncalibrated dBFS and relative dB. Classification is
heuristic. A `pocsag_candidate` label does not claim that a POCSAG message was
decoded or that a protocol sync word was found.

## Run without hardware

```sh
airband rfscan --demo \
  --start 144M --end 150M \
  --sample-rate 8M \
  --no-record
```

## Run with HackRF One

```sh
airband rfscan \
  --start 118M --end 125M \
  --sample-rate 8M \
  --min-snr 8 \
  --channels examples/rfscan-channels.csv \
  --audio-format wav
```

One HackRF captures one contiguous span. The requested span must fit within the
20 MS/s maximum capture rate. Wider spectrum surveys require a future sweeping
mode or multiple receivers.

## Event filters

Repeat `--event` to combine filters:

```sh
airband rfscan --event voice
airband rfscan --event fsk --event pocsag
airband rfscan --event unknown --record-iq
airband rfscan --event burst --exclude-continuous-carrier
```

Available families are `voice`, `pocsag`, `fsk`, `dtmf`, `tone`, `carrier`,
`unknown`, and `burst`.

## Import known channels

Use `--channels FILE`. JSON and CSV are supported. Existing Airband waterfall
marker JSON also works.

CSV:

```csv
frequency_hz,label,mode,description,tolerance_hz
148637500,Local paging channel,NFM,User supplied channel,5000
145650000,Local repeater,NFM,User supplied channel,12500
```

JSON:

```json
{
  "channels": [
    {
      "frequency": "148.6375M",
      "label": "Local paging channel",
      "mode": "NFM",
      "description": "User supplied channel",
      "tolerance_hz": 5000
    }
  ]
}
```

`frequency` or `frequency_hz` may be used. Frequencies accept plain hertz or
`k`, `M`, and `G` suffixes. A detection is labelled with the nearest channel
inside the configured tolerance or half the detected bandwidth, whichever is
larger.

## Recording

Structured recording is enabled by default under `./events/`. Disable it with
`--no-record`, or choose another directory with `--output`.

```sh
# Native 48 kHz mono PCM
airband rfscan --audio-format wav

# MP3 through FFmpeg
airband rfscan --audio-format mp3

# Metadata/spectrum only
airband rfscan --audio-format none

# Add bounded raw IQ
airband rfscan --audio-format wav --record-iq
```

MP3 requires `ffmpeg` on `PATH`. Airband checks before opening the receiver and
reports a clear error if the encoder is missing. WAV recording is implemented
natively and needs no external encoder.

Each completed event receives its own directory:

```text
events/2026-07-24/164203_148637500_pocsag_candidate_0007/
├── event.json
├── audio.wav
├── iq.cu8
├── spectrum.csv
└── waterfall.txt
```

`iq.cu8` appears only with `--record-iq`; audio uses the selected format.
`event.json` includes the classification, confidence, extracted features,
known-channel match, capture settings, truncation status and file inventory.
IQ capture is deliberately bounded to avoid unbounded memory growth on a busy
band.

## Privacy and decoder boundary

The scanner records local research artifacts only. It does not publish,
forward, transcribe, or expose decoded private message content. Protocol
decoders are a separate future plugin layer. Users remain responsible for
complying with radio, communications, privacy and recording law in their
jurisdiction.
