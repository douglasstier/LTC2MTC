"""Reference implementation + tests of the LTC->MTC algorithm used in ltc2mtc.jsfx.

The decoder here is written to mirror the JSFX code structure 1:1 (per-sample
transition detection, adaptive bit period, 80-bit shift register, sync word,
BCD parse, rate detection, quarter-frame scheduler) so the tricky parts can be
validated in Python before/after porting.

Run: python test/verify_decode.py
"""
import sys

from gen_ltc import generate_ltc_samples, lowpass, tc_increment

SYNC_WORD = [0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1]

RATE_CODE = {"24": 0, "25": 1, "29.97df": 2, "29.97": 3, "30": 3}


def tc_to_index(h, m, s, f, nominal_fps, drop_frame):
    if not drop_frame:
        return ((h * 3600 + m * 60 + s) * nominal_fps) + f
    total_min = h * 60 + m
    return 30 * (60 * total_min + s) + f - 2 * (total_min - total_min // 10)


def index_to_tc(idx, nominal_fps, drop_frame):
    if not drop_frame:
        f = idx % nominal_fps
        t = idx // nominal_fps
        return (t // 3600) % 24, (t // 60) % 60, t % 60, f
    block = idx // 17982
    rem = idx % 17982
    if rem < 1800:
        minute = block * 10
        s, f = rem // 30, rem % 30
    else:
        rem2 = rem - 1800
        minute = block * 10 + 1 + rem2 // 1798
        within = rem2 % 1798 + 2
        s, f = within // 30, within % 30
    return (minute // 60) % 24, minute % 60, s, f


class LtcMtcConverter:
    """Mirrors the JSFX state machine."""

    LOCK_NONE, LOCK_SYNC, LOCK_RUN = 0, 1, 2

    def __init__(self, srate, threshold=10 ** (-30 / 20.0), freewheel_frames=4,
                 offset_frames=0, force_rate=None):
        self.srate = srate
        self.thr = threshold
        self.freewheel = freewheel_frames
        self.offset = offset_frames
        self.force_rate = force_rate  # None=auto, else label string

        # transition detector
        self.pol = 0
        self.last_edge = -1
        # bit clock
        self.bitp = srate / 2000.0  # assume 25 fps until measured
        self.half_pending = False
        self.half_len = 0.0
        # shift register
        self.bits = [0] * 80
        self.nbits = 0
        # frame/rate state
        self.last_sync_n = -1
        self.rate_hits = 0
        self.nominal_fps = 0
        self.drop_frame = False
        self.rate_code = 0
        self.frame_period = 0.0
        self.last_index = -1
        # MTC output state
        self.lock = self.LOCK_NONE
        self.qf_piece = 0
        self.qf_next_index = 0  # index transmitted at next piece 0
        self.qf_latched = (0, 0, 0, 0)
        self.next_qf_n = 0.0
        self.events = []  # ("full", n, (h,m,s,f), rate_code) / ("qf", n, piece, data)

    # --- rate handling -------------------------------------------------
    def _apply_rate(self, label):
        self.nominal_fps = {"24": 24, "25": 25}.get(label, 30)
        self.drop_frame = label == "29.97df"
        self.rate_code = RATE_CODE[label]
        if label in ("29.97", "29.97df"):
            self.frame_period = self.srate * 1001.0 / 30000.0
        else:
            self.frame_period = self.srate / float(self.nominal_fps)

    def _detect_rate(self, period_samples, df_flag):
        fps = self.srate / period_samples
        best, best_err = None, 1e9
        for cand in (24.0, 25.0, 30.0):
            err = abs(fps - cand) / cand
            if err < best_err:
                best, best_err = cand, err
        if best_err > 0.03:
            return None
        if best == 30.0:
            return "29.97df" if df_flag else "30"
        return str(int(best))

    # --- per-sample input path ------------------------------------------
    def process_sample(self, n, x):
        if self.pol >= 0 and x < -self.thr:
            self._edge(n)
            self.pol = -1
        elif self.pol <= 0 and x > self.thr:
            self._edge(n)
            self.pol = 1

        # signal-loss / freewheel handling
        if self.lock == self.LOCK_RUN and self.last_edge >= 0:
            since = n - self.last_edge
            if since > (2 + self.freewheel) * 80 * self.bitp:
                # rate_hits is kept, so a valid sync after the dropout relocks quickly
                self.lock = self.LOCK_NONE
                self.nbits = 0
                self.half_pending = False

        # QF scheduler
        if self.lock == self.LOCK_RUN and n >= self.next_qf_n:
            self._emit_qf(n)

    def _edge(self, n):
        if self.last_edge < 0:
            self.last_edge = n
            return
        iv = n - self.last_edge
        self.last_edge = n
        if iv > 1.5 * self.bitp:
            self.nbits = 0
            self.half_pending = False
            return
        if iv > 0.75 * self.bitp:
            if self.half_pending:  # bit slip
                self.half_pending = False
                self.nbits = 0
                return
            self.bitp += 0.05 * (iv - self.bitp)
            self._push_bit(0, n)
        else:
            if self.half_pending:
                self.half_pending = False
                self.bitp += 0.05 * (iv + self.half_len - self.bitp)
                self._push_bit(1, n)
            else:
                self.half_pending = True
                self.half_len = iv

    def _push_bit(self, b, n):
        bits = self.bits
        bits.pop(0)
        bits.append(b)
        if self.nbits < 80:
            self.nbits += 1
            if self.nbits < 80:
                return
        if bits[64:80] != SYNC_WORD:
            return
        self._on_sync(n)

    # --- frame decoded ---------------------------------------------------
    def _on_sync(self, n):
        bits = self.bits

        def bcd(unit_pos, unit_len, tens_pos, tens_len):
            u = sum(bits[unit_pos + i] << i for i in range(unit_len))
            t = sum(bits[tens_pos + i] << i for i in range(tens_len))
            return u + 10 * t

        f = bcd(0, 4, 8, 2)
        s = bcd(16, 4, 24, 3)
        m = bcd(32, 4, 40, 3)
        h = bcd(48, 4, 56, 2)
        df_flag = bits[10] == 1
        if f > 29 or s > 59 or m > 59 or h > 23:
            return

        # rate detection from sync-to-sync period
        if self.last_sync_n >= 0:
            period = n - self.last_sync_n
            if self.force_rate:
                label = self.force_rate
            else:
                label = self._detect_rate(period, df_flag)
            if label is not None:
                prev_fps = self.nominal_fps
                self._apply_rate(label)
                if self.nominal_fps == prev_fps:
                    self.rate_hits += 1
                else:
                    self.rate_hits = 1
        self.last_sync_n = n

        if self.rate_hits < 2:
            self.lock = self.LOCK_SYNC
            return
        if f >= self.nominal_fps:
            return

        decoded = tc_to_index(h, m, s, f, self.nominal_fps, self.drop_frame)
        anchor_index = decoded + 1  # frame N just ended; N+1 starts now
        self.last_index = decoded

        if self.lock != self.LOCK_RUN:
            self._hard_resync(n, anchor_index)
        else:
            # Ideal time of the NEXT scheduled qf piece, derived from the
            # decoder anchor. qf_next_index is the index of the current
            # cycle's piece 0 (bumped +2 only after piece 7), so mid-cycle we
            # add the piece offset.
            ideal_t = (n + (self.qf_next_index - (anchor_index + self.offset)) * self.frame_period
                       + self.qf_piece * self.frame_period / 4.0)
            err = ideal_t - self.next_qf_n
            if abs(err) > 1.5 * self.frame_period:
                self._hard_resync(n, anchor_index)
            else:
                self.next_qf_n += max(-2.0, min(2.0, 0.2 * err))

    def _hard_resync(self, n, anchor_index):
        self.lock = self.LOCK_RUN
        self.qf_piece = 0
        self.qf_next_index = anchor_index + self.offset
        self.next_qf_n = n
        h, m, s, f = index_to_tc(self.qf_next_index, self.nominal_fps, self.drop_frame)
        self.events.append(("full", n, (h, m, s, f), self.rate_code))

    def _emit_qf(self, n):
        if self.qf_piece == 0:
            self.qf_latched = index_to_tc(self.qf_next_index, self.nominal_fps, self.drop_frame)
        h, m, s, f = self.qf_latched
        piece = self.qf_piece
        data = [
            f & 0xF, f >> 4, s & 0xF, s >> 4, m & 0xF, m >> 4,
            h & 0xF, ((h >> 4) & 1) | (self.rate_code << 1),
        ][piece]
        self.events.append(("qf", n, piece, (piece << 4) | data))
        self.qf_piece += 1
        self.next_qf_n += self.frame_period / 4.0
        if self.qf_piece == 8:
            self.qf_piece = 0
            self.qf_next_index += 2

    def run(self, samples, start_n=0):
        for i, x in enumerate(samples):
            self.process_sample(start_n + i, x)


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------

def decode_qf_stream(events):
    """Reassemble quarter-frame events into (sample_n_of_piece0, h, m, s, f, rate)."""
    out = []
    nibbles = {}
    p0_n = None
    for ev in events:
        if ev[0] != "qf":
            nibbles = {}
            continue
        _, n, piece, data = ev
        if piece == 0:
            nibbles = {}
            p0_n = n
        nibbles[piece] = data & 0xF
        if piece == 7 and len(nibbles) == 8:
            f = nibbles[0] | (nibbles[1] << 4)
            s = nibbles[2] | (nibbles[3] << 4)
            m = nibbles[4] | (nibbles[5] << 4)
            h = nibbles[6] | ((nibbles[7] & 1) << 4)
            rate = (nibbles[7] >> 1) & 3
            out.append((p0_n, h, m, s, f, rate))
    return out


def check(name, cond, detail=""):
    status = "ok" if cond else "FAIL"
    print(f"  [{status}] {name}" + (f" -- {detail}" if detail and not cond else ""))
    return cond


def label_params(fps_label):
    nominal = {"24": 24, "25": 25}.get(fps_label, 30)
    df = fps_label == "29.97df"
    return nominal, df


def test_full_decode(fps_label, srate=48000, use_lowpass=False):
    print(f"test_full_decode fps={fps_label} srate={srate} lowpass={use_lowpass}")
    start = (0, 59, 58, 0) if fps_label != "29.97df" else (0, 0, 59, 20)
    samples, frames = generate_ltc_samples(start, fps_label, 6.0, srate)
    if use_lowpass:
        samples = lowpass(samples, srate)
    conv = LtcMtcConverter(srate)
    conv.run(samples)

    nominal, df = label_params(fps_label)
    ok = True
    ok &= check("rate code", conv.rate_code == RATE_CODE[fps_label],
                f"got {conv.rate_code} want {RATE_CODE[fps_label]}")
    ok &= check("nominal fps", conv.nominal_fps == nominal,
                f"got {conv.nominal_fps}")

    qf = decode_qf_stream(conv.events)
    # One full QF cycle spans 2 frames; allow a few frames of lock time.
    expected_cycles = len(frames) / 2
    ok &= check("qf stream present", len(qf) > expected_cycles - 8,
                f"got {len(qf)}, expected ~{expected_cycles:.0f}")

    # Every reassembled QF timecode must exist in the generated label sequence
    # and be monotonic (+2 frames per cycle, except across resyncs).
    labels = {(h, m, s, f) for (h, m, s, f) in frames}
    bad = [t for t in qf if (t[1], t[2], t[3], t[4]) not in labels]
    ok &= check("qf timecodes are real LTC labels", len(bad) == 0, f"bad: {bad[:3]}")

    idxs = [tc_to_index(h, m, s, f, nominal, df) for (_, h, m, s, f, _) in qf]
    deltas = [b - a for a, b in zip(idxs, idxs[1:])]
    ok &= check("qf advances by 2 per cycle", all(d == 2 for d in deltas),
                f"deltas: {sorted(set(deltas))}")

    # QF timing: piece-0 spacing should be ~2 frame periods.
    fp = conv.frame_period
    spac = [b[0] - a[0] for a, b in zip(qf, qf[1:])]
    worst = max(abs(sp - 2 * fp) for sp in spac)
    ok &= check("qf piece0 spacing ~= 2 frames", worst < 0.2 * fp,
                f"worst dev {worst:.1f} samples, fp={fp:.1f}")

    # Accuracy: at each piece-0, transmitted index vs true LTC position.
    # True position of generated stream: frame i spans samples
    # [i*real_fp, (i+1)*real_fp) with index tc_to_index(frames[i]).
    real_fp = fp
    base = tc_to_index(*frames[0], nominal, df)
    errs = [i - (base + n / real_fp) for (n, *_rest), i in
            [((q[0],), tc_to_index(q[1], q[2], q[3], q[4], nominal, df)) for q in qf]]
    max_err = max(abs(e) for e in errs)
    ok &= check("qf accuracy within 1 frame", max_err < 1.0, f"max err {max_err:.2f} frames")

    fulls = [e for e in conv.events if e[0] == "full"]
    ok &= check("exactly one full-frame (no spurious resyncs)", len(fulls) == 1,
                f"got {len(fulls)}")
    return ok


def test_midstream_lock(fps_label="25", srate=48000):
    print(f"test_midstream_lock fps={fps_label}")
    samples, frames = generate_ltc_samples((10, 0, 0, 0), fps_label, 4.0, srate)
    nominal, df = label_params(fps_label)
    fp = srate / nominal
    # start playback mid-stream, at an odd offset
    cut = int(1.37 * srate)
    conv = LtcMtcConverter(srate)
    conv.run(samples[cut:])
    fulls = [e for e in conv.events if e[0] == "full"]
    ok = check("locks after midstream start", len(fulls) >= 1)
    if fulls:
        lock_time_frames = fulls[0][1] / fp
        ok &= check("lock within 5 frames", lock_time_frames < 5.0,
                    f"took {lock_time_frames:.1f} frames")
    return ok


def test_dropout_freewheel(srate=48000):
    print("test_dropout_freewheel")
    samples, _ = generate_ltc_samples((1, 0, 0, 0), "25", 3.0, srate)
    gap = [0.0] * srate  # 1 s silence
    conv = LtcMtcConverter(srate, freewheel_frames=4)
    conv.run(samples + gap)
    fp = conv.frame_period
    last_qf_n = max(n for (kind, n, *_r) in conv.events if kind == "qf")
    end_of_signal = len(samples)
    # QF must stop within ~(2 + freewheel + 2) frames after signal ends
    ok = check("qf stops after freewheel", last_qf_n < end_of_signal + 9 * fp,
               f"last qf {(last_qf_n - end_of_signal) / fp:.1f} frames after signal end")
    ok &= check("qf does not stop instantly", last_qf_n > end_of_signal + 1 * fp)
    return ok


def test_dropout_resume(srate=48000):
    print("test_dropout_resume")
    a, _ = generate_ltc_samples((1, 0, 0, 0), "25", 2.0, srate)
    gap = [0.0] * srate  # 1 s silence
    b, _ = generate_ltc_samples((1, 0, 3, 0), "25", 2.0, srate)
    conv = LtcMtcConverter(srate, freewheel_frames=4)
    conv.run(a + gap + b)
    fp = conv.frame_period
    resume_n = len(a) + len(gap)
    fulls = [e for e in conv.events if e[0] == "full" and e[1] >= resume_n]
    ok = check("relocks after signal resumes", len(fulls) >= 1)
    if fulls:
        relock_frames = (fulls[0][1] - resume_n) / fp
        ok &= check("relock within 3 frames", relock_frames < 3.0,
                    f"took {relock_frames:.1f} frames")
    return ok


def test_jump_resync(srate=48000):
    print("test_jump_resync")
    a, _ = generate_ltc_samples((1, 0, 0, 0), "25", 2.0, srate)
    b, _ = generate_ltc_samples((2, 30, 0, 0), "25", 2.0, srate)
    conv = LtcMtcConverter(srate)
    conv.run(a + b)
    fulls = [e for e in conv.events if e[0] == "full"]
    ok = check("resync on timecode jump", len(fulls) == 2, f"got {len(fulls)} full-frames")
    if len(fulls) == 2:
        h, m, _s, _f = fulls[1][2]
        ok &= check("resync lands at new position", (h, m) == (2, 30), f"got {fulls[1][2]}")
    return ok


def test_df_index_roundtrip():
    print("test_df_index_roundtrip")
    h, m, s, f = 0, 0, 0, 0
    ok = True
    for i in range(200000):
        idx = tc_to_index(h, m, s, f, 30, True)
        if idx != i:
            ok = False
            print(f"  index mismatch at {h}:{m}:{s}:{f}: {idx} != {i}")
            break
        back = index_to_tc(i, 30, True)
        if back != (h, m, s, f):
            ok = False
            print(f"  roundtrip mismatch at {i}: {back} != {(h, m, s, f)}")
            break
        h, m, s, f = tc_increment(h, m, s, f, 30, True)
    return check("drop-frame index math (200k frames)", ok)


def main():
    results = []
    results.append(test_df_index_roundtrip())
    for fps in ("24", "25", "30", "29.97", "29.97df"):
        results.append(test_full_decode(fps))
    results.append(test_full_decode("25", srate=44100))
    results.append(test_full_decode("25", use_lowpass=True))
    results.append(test_midstream_lock())
    results.append(test_dropout_freewheel())
    results.append(test_dropout_resume())
    results.append(test_jump_resync())
    print()
    if all(results):
        print(f"ALL {len(results)} TESTS PASSED")
        return 0
    print(f"{results.count(False)} of {len(results)} TESTS FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
