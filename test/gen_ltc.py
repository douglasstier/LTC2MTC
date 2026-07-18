"""Generate SMPTE LTC (linear timecode) audio, as WAV or raw sample array.

Used to create test signals for the ltc2mtc JSFX plugin and to drive
verify_decode.py. Supports 24, 25, 30 fps and 29.97 drop-frame/non-drop.
"""
import argparse
import math
import struct
import wave

SYNC_WORD = [0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1]  # bits 64..79


def tc_increment(h, m, s, f, nominal_fps, drop_frame):
    f += 1
    if f >= nominal_fps:
        f = 0
        s += 1
        if s >= 60:
            s = 0
            m += 1
            if m >= 60:
                m = 0
                h = (h + 1) % 24
        if drop_frame and s == 0 and m % 10 != 0 and f == 0:
            f = 2
    return h, m, s, f


def build_frame_bits(h, m, s, f, drop_frame):
    """Return the 80 bits of one LTC frame in transmission order."""
    bits = [0] * 80

    def put_bcd(value, unit_pos, unit_len, tens_pos, tens_len):
        units, tens = value % 10, value // 10
        for i in range(unit_len):
            bits[unit_pos + i] = (units >> i) & 1
        for i in range(tens_len):
            bits[tens_pos + i] = (tens >> i) & 1

    put_bcd(f, 0, 4, 8, 2)
    put_bcd(s, 16, 4, 24, 3)
    put_bcd(m, 32, 4, 40, 3)
    put_bcd(h, 48, 4, 56, 2)
    bits[10] = 1 if drop_frame else 0
    bits[64:80] = SYNC_WORD
    return bits


def generate_ltc_samples(start_tc, fps_label, duration_s, srate, amplitude=0.7):
    """Generate LTC as a list of float samples in [-1, 1].

    fps_label: one of "24", "25", "30", "29.97", "29.97df".
    Returns (samples, frames) where frames is the list of (h, m, s, f) encoded.
    """
    drop_frame = fps_label == "29.97df"
    if fps_label in ("29.97", "29.97df"):
        real_fps, nominal_fps = 30000.0 / 1001.0, 30
    else:
        real_fps = nominal_fps = int(float(fps_label))

    bit_rate = real_fps * 80.0
    n_frames = int(duration_s * real_fps)
    h, m, s, f = start_tc

    samples = []
    frames = []
    level = -1.0  # biphase-mark line level
    # Accumulate time in bit periods to avoid drift.
    bit_period = srate / bit_rate
    next_edge = 0.0
    n_total = int(duration_s * srate)
    bitstream = []
    for _ in range(n_frames):
        frames.append((h, m, s, f))
        bitstream.extend(build_frame_bits(h, m, s, f, drop_frame))
        h, m, s, f = tc_increment(h, m, s, f, nominal_fps, drop_frame)

    sample_i = 0
    for bit in bitstream:
        # Transition at every bit boundary.
        level = -level
        if bit:
            # Extra mid-bit transition: two half periods.
            half_end = next_edge + bit_period / 2.0
            while sample_i < half_end and sample_i < n_total:
                samples.append(level * amplitude)
                sample_i += 1
            level = -level
        bit_end = next_edge + bit_period
        while sample_i < bit_end and sample_i < n_total:
            samples.append(level * amplitude)
            sample_i += 1
        next_edge = bit_end
        if sample_i >= n_total:
            break
    while sample_i < n_total:
        samples.append(0.0)
        sample_i += 1
    return samples, frames


def lowpass(samples, srate, cutoff_hz=8000.0):
    """One-pole lowpass to simulate a recorded (band-limited) LTC signal."""
    out = []
    a = math.exp(-2.0 * math.pi * cutoff_hz / srate)
    y = 0.0
    for x in samples:
        y = (1.0 - a) * x + a * y
        out.append(y)
    return out


def write_wav(path, samples, srate):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(srate)
        data = b"".join(
            struct.pack("<h", max(-32767, min(32767, int(x * 32767)))) for x in samples
        )
        w.writeframes(data)


def parse_tc(text):
    parts = [int(p) for p in text.replace(";", ":").split(":")]
    if len(parts) != 4:
        raise ValueError("timecode must be HH:MM:SS:FF")
    return tuple(parts)


def main():
    ap = argparse.ArgumentParser(description="Generate an LTC test WAV")
    ap.add_argument("output", help="output .wav path")
    ap.add_argument("--fps", default="25", choices=["24", "25", "30", "29.97", "29.97df"])
    ap.add_argument("--start", default="00:59:50:00", type=parse_tc)
    ap.add_argument("--duration", type=float, default=20.0)
    ap.add_argument("--srate", type=int, default=48000)
    ap.add_argument("--lowpass", action="store_true", help="band-limit like a recording")
    args = ap.parse_args()

    samples, frames = generate_ltc_samples(args.start, args.fps, args.duration, args.srate)
    if args.lowpass:
        samples = lowpass(samples, args.srate)
    write_wav(args.output, samples, args.srate)
    first, last = frames[0], frames[-1]
    print(
        f"wrote {args.output}: {args.fps} fps, {len(frames)} frames, "
        f"{first[0]:02}:{first[1]:02}:{first[2]:02}:{first[3]:02} -> "
        f"{last[0]:02}:{last[1]:02}:{last[2]:02}:{last[3]:02}"
    )


if __name__ == "__main__":
    main()
