# LTC2MTC — real-time LTC to MTC for REAPER

A JSFX plugin that decodes recorded **LTC** (SMPTE timecode encoded as audio)
from a REAPER track in real time and emits **MTC** (MIDI Time Code) on the
track's MIDI output. Built to drive **grandMA3 onPC** (which only accepts
MTC, not LTC) directly from a recorded LTC track.

```
[LTC track audio] → ltc2mtc.jsfx → [track MIDI output] → loopMIDI → grandMA3 onPC (MTC In)
```

Because the plugin decodes the actual audio in real time, the MTC always
follows whatever is really on the LTC track — regardless of where the item
sits on the timeline, any offset it has, or where you press play. No manual
project alignment required.

## Contents

- [How it works](#how-it-works)
- [Installation](#installation)
- [Connecting to grandMA3](#connecting-to-grandma3-onpc)
- [Sliders](#sliders)
- [Troubleshooting](#troubleshooting)
- [Test tools](#test-tools)

## How it works

LTC is an audio signal that encodes 80 bits per frame using biphase-mark
coding (the same principle as old floppy/tape encoding): a voltage transition
at every bit boundary, and an extra transition mid-bit means "1". The plugin
works sample by sample in three stages:

1. **Decoding (`@sample`)** — detects every voltage transition in the audio,
   measures the spacing between them, and builds up an 80-bit shift register
   one bit at a time. When the register matches LTC's sync word, a complete
   frame (hours/minutes/seconds/frames) has been decoded.
2. **Frame rate** — the frame rate (24/25/29.97 DF/29.97 ND/30 fps) is
   computed automatically from the time between decoded frames, or can be
   forced manually with a slider.
3. **MTC generation** — the decoded timecode is converted into MTC
   quarter-frame messages (four per frame, spread evenly over time to avoid
   stutter) plus a full-frame SysEx message whenever the plugin locks or
   detects a jump in the timecode, so the receiver (MA3) snaps to the right
   position immediately instead of having to count up to it.

If the audio goes silent briefly (a dropout), the plugin keeps sending MTC
for a configurable number of frames ("freewheel") before giving up and
stopping. If the LTC jumps (you scrub/seek), that's detected and a fresh
full-frame SysEx is sent right away.

The algorithm is validated against a standalone Python reference
implementation (`test/verify_decode.py`, 12 tests: every frame rate, lock
mid-stream, dropouts, jumps) before being ported to JSFX.

## Installation

1. Copy [`ltc2mtc.jsfx`](ltc2mtc.jsfx) into REAPER's effects folder:
   - Windows: `%APPDATA%\REAPER\Effects\`
   - macOS: `~/Library/Application Support/REAPER/Effects/`
2. Restart REAPER, or press F5 in the FX browser to rescan for new plugins.
   It will appear as **"LTC to MTC converter (LTC2MTC)"** under JS.
3. Install [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html)
   (free) and create a virtual port, e.g. named `LTC2MTC`.
4. In REAPER: **Options → Preferences → MIDI Devices**, find `LTC2MTC` in
   the list and enable it **as an output**.

## Add the plugin to the LTC track

1. Open the FX chain on the track that holds the recorded LTC and add
   **JS: LTC to MTC converter (LTC2MTC)**.
2. Click the **Route** button on the track's control panel (or right-click
   the track name → *Track routing*).
3. Under **MIDI Hardware Output**: click **"Add new hardware output"**,
   pick Device = `LTC2MTC`, Channel = **All channels**.

   > Enabling the port in the MIDI preferences is **not** enough on its own —
   > the track also needs to be routed to it explicitly, or the plugin's MTC
   > never leaves the track. This is the most common place setups get stuck.
4. The plugin mutes the LTC audio downstream by default (the "Audio output"
   slider), so the timecode squeal never reaches your master. Set it to
   "Pass through" if you deliberately want to hear/route the audio further.
5. Press play. The plugin's display should show **LOCK**, the decoded
   timecode, and the detected frame rate.

Worth checking in loopMIDI that data is actually flowing (the "Throughput /
sec." column should sit around 150–250 bytes/s for quarter-frame traffic —
not a steady ~48 bytes/s, which instead is a sign that REAPER's **own** MIDI
Clock feature is sending, not the plugin — see Troubleshooting below).

## Connecting to grandMA3 onPC

MA3's MTC setting lives in a different place than the general MIDI remote
input, and both need to be correct:

1. **In & Out → MIDI**: make sure the `LTC2MTC` port is selected/enabled as
   a MIDI input in the system.
2. **The Timecode slot** (Setup/Timecode window): set the slot's **source to
   MTC** and point it at the `LTC2MTC` port. Wiring up the port under the
   general MIDI tab alone is not enough — the timecode slot itself needs MTC
   selected as its source.
3. Assign your timecode show/track to that slot as usual.
4. Press play in REAPER — the slot should display and chase the timecode in
   step with the decoded LTC track, no matter where in the song you start.

If REAPER has **"Send MIDI Clock"** globally enabled for the same port
(Project Settings/Preferences → MIDI sync), turn it off — otherwise REAPER's
own transport clock gets mixed with the plugin's MTC on the same virtual
cable into MA3. Harmless, but unnecessary noise, and it makes troubleshooting
harder.

## Sliders

| Slider | Default | Description |
|---|---|---|
| Frame rate | Auto | Force 24/25/29.97DF/29.97ND/30 if auto-detection isn't wanted |
| LTC input channel | Left | Which channel of the track carries LTC |
| Detection threshold | −30 dB | Edge-detection level; lower it for weak recordings |
| Freewheel | 4 frames | Keep sending MTC this long across dropouts |
| MTC offset | 0 frames | Shift the outgoing MTC relative to the LTC |
| Audio output | Mute LTC | Mute or pass through the LTC audio after decoding |

## Troubleshooting

- **NO SIGNAL** — check the input channel slider, and that the item is
  actually playing (the level bar should move). Lower the detection
  threshold for quiet or dull recordings.
- **LOCKING... forever** — the audio may be too degraded. LTC tolerates a
  lot, but heavy compression/EQ/noise can break the bitstream. Try
  re-recording at a healthier level, or force the frame rate manually.
- **MA3 shows nothing, even though loopMIDI seems to have traffic** — check
  what's actually being sent. REAPER's **built-in MIDI Clock** feature
  (global, entirely independent of the plugin) produces a steady stream of
  roughly 48 bytes/s at 120 BPM — if that's what you're seeing in loopMIDI,
  the traffic is *not* coming from the plugin. The most common cause: the
  track's **MIDI Hardware Output** isn't routed to the loopMIDI port (see
  steps 2–3 under "Add the plugin to the LTC track" above) — just enabling
  the port in Preferences isn't enough.
- **MA3 receives MTC but doesn't chase** — double-check that the Timecode
  **slot** (not just the general MIDI input) has MTC explicitly selected as
  its source.
- **Jittery chase at 25 fps in MA3** — some grandMA3 versions have reported
  MTC chase jitter at 25 fps
  ([MA forum](https://forum.malighting.com/forum/thread/8808-midi-timecode/)).
  If you hit this, try 30 fps material or update MA3.

## Test tools

`test/ltc2mtc-test.rpp` is a ready-made REAPER project: one track with a
generated 25 fps LTC recording starting at 00:59:50:00 (crosses the hour
mark after 10 s) and the plugin already in the FX chain. Add the MIDI
hardware output routing and it should drive MA3. You can also listen to the
raw MTC with any MIDI monitoring tool, or a second REAPER instance slaved to
MTC.

The decoding algorithm itself is validated against a Python reference:

```
python test/verify_decode.py   # 12 tests: every frame rate, lock, dropout, jumps
python test/gen_ltc.py out.wav --fps 25 --start 10:00:00:00 --duration 60
```

`gen_ltc.py` generates LTC WAV files at any supported frame rate if you need
more test material.
