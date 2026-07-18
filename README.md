# LTC2MTC — real-time LTC → MTC converter for REAPER

A JSFX plugin that decodes SMPTE **LTC** (linear timecode audio) from a REAPER
track in real time and emits **MTC** (MIDI Time Code) on the track's MIDI
output. Built for driving **grandMA3 onPC** (which only accepts MTC) from a
recorded LTC track, but works with any MTC receiver.

Because the plugin decodes the actual audio, the MTC always follows whatever
LTC is on the track — regardless of where the item sits on the timeline, its
offset, or where you press play. No project alignment needed.

```
[LTC track audio] → ltc2mtc.jsfx → [track MIDI out] → loopMIDI → grandMA3 onPC (MTC In)
```

## Features

- Auto-detects frame rate (24 / 25 / 29.97 DF / 29.97 ND / 30), or force it manually
- Locks within ~2–3 frames of pressing play, anywhere in the timeline
- MTC quarter-frame messages, phase-locked to the decoded LTC (sub-frame accuracy)
- MTC full-frame SysEx on lock and on timecode jumps, so the receiver snaps immediately
- Freewheel over short dropouts (configurable, default 4 frames)
- MTC offset trim (± frames)
- Status display: decoded timecode, frame rate, lock state, input level

## Installation

1. Copy `ltc2mtc.jsfx` to your REAPER effects folder:
   `%APPDATA%\REAPER\Effects\` (Windows) or `~/Library/Application Support/REAPER/Effects/` (macOS)
2. Restart REAPER or press F5 in the FX browser. The plugin appears as
   **"LTC to MTC converter (LTC2MTC)"** under JS.

## Setup (REAPER → loopMIDI → grandMA3 onPC, same computer)

### 1. loopMIDI

- Install [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html)
- Create a port named e.g. `LTC2MTC`

### 2. REAPER

- **Options → Preferences → MIDI Outputs**: enable the `LTC2MTC` port
  (enable for output; *do not* also enable it as an input in REAPER)
- On the track with the recorded LTC:
  - Add **JS: LTC to MTC converter (LTC2MTC)** to the FX chain
  - Open **Route** on the track → **MIDI Hardware Output** → select `LTC2MTC`
  - The plugin mutes the LTC audio downstream by default (slider "Audio
    output"), so the timecode squeal never reaches your master. Set it to
    "Pass through" if you route the audio somewhere on purpose.
- Press play: the plugin display should show LOCK, the decoded timecode and
  the detected frame rate.

### 3. grandMA3 onPC

- **Menu → In & Out → MIDI**: set *MIDI Remote/Timecode In* to the `LTC2MTC` port
- **Menu → In & Out → Timecode** (or the Timecode Slot window): set the slot's
  source to **MTC**; the slot should show the incoming timecode when REAPER plays
- Assign your timecode show/track to that slot as usual

## Sliders

| Slider | Default | Description |
|---|---|---|
| Frame rate | Auto | Force 24/25/29.97DF/29.97ND/30 if auto-detection is not wanted |
| LTC input channel | Left | Which channel of the track carries LTC |
| Detection threshold | −30 dB | Edge-detection level; lower it for weak recordings |
| Freewheel | 4 frames | Keep sending MTC this long across dropouts |
| MTC offset | 0 frames | Shift the outgoing MTC relative to the LTC |
| Audio output | Mute LTC | Mute or pass through the LTC audio after decoding |

## Troubleshooting

- **NO SIGNAL** — check the input channel slider, and that the item actually
  plays (level bar should move). Lower the detection threshold for quiet or
  dull recordings.
- **LOCKING... forever** — the audio may be too degraded. LTC survives a lot,
  but heavy limiting/EQ/noise can break the bitstream. Try re-recording at a
  healthy level, or force the frame rate.
- **grandMA3 shows nothing** — verify the loopMIDI port is enabled as an
  *output* in REAPER and selected as *MTC In* in MA3's In & Out settings, and
  that no other application has claimed the port exclusively.
- **Jitter in MA3 at 25 fps** — some grandMA3 versions have reported jittery
  MTC chase at 25 fps ([MA forum](https://forum.malighting.com/forum/thread/8808-midi-timecode/)).
  If you hit this, test with 30 fps LTC material or update MA3.

## Testing

`test/ltc2mtc-test.rpp` is a ready-made project: one track with a generated
25 fps LTC recording starting at 00:59:50:00 (crosses the hour mark after
10 s) and the plugin already in the FX chain. Add the MIDI hardware output
routing and it should drive MA3. You can watch the raw MTC with any MIDI
monitor, or with a second REAPER instance slaved to MTC.

The decoding algorithm is validated by a Python reference implementation:

```
python test/verify_decode.py   # 12 tests: all frame rates, lock, dropout, jumps
python test/gen_ltc.py out.wav --fps 25 --start 10:00:00:00 --duration 60
```

`gen_ltc.py` generates LTC WAV files for any supported rate if you need more
test material.

---

## Snabbguide (svenska)

1. Kopiera `ltc2mtc.jsfx` till `%APPDATA%\REAPER\Effects\` och starta om REAPER.
2. Installera [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html)
   och skapa en port, t.ex. `LTC2MTC`.
3. I REAPER: aktivera porten under **Options → Preferences → MIDI Outputs**.
4. På spåret med inspelad LTC: lägg till **JS: LTC to MTC converter** i
   FX-kedjan, och sätt **Route → MIDI Hardware Output** till `LTC2MTC`-porten.
   Pluginet tystar LTC-ljudet nedströms som standard.
5. I grandMA3 onPC: **In & Out → MIDI** → välj `LTC2MTC` som MTC In, och sätt
   timecode-slottens källa till **MTC**.
6. Tryck play i REAPER — pluginet visar LOCK och MA3 ska chasa tidkoden,
   oavsett var på timelinen du startar.
