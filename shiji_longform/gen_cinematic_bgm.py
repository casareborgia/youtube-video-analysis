import math
import struct
import wave
from pathlib import Path

BASE = Path("/Users/leeseungjun/coding/모션그래픽실습/shiji-longform")
SR = 44100


def synth_loop(out_wav: Path, bpm: float, root_hz: float, mode: str = "war"):
    """
    Synthesize a rich, punchy, seamless 16-bar East Asian historical documentary BGM loop:
    - Deep cinematic taiko/war drums on strong beats + tension tom hits
    - Dark brooding cello/string pad (D minor / A minor pentatonic drone with slow filter swell)
    - Pentatonic plucked guzheng/koto tension motif
    - Subtle metallic gong shimmer on bar 1 & 9
    """
    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4
    total_bars = 8
    dur = bar_sec * total_bars
    n_samples = int(round(dur * SR))

    # D minor pentatonic ratios: 1, 6/5, 4/3, 3/2, 9/5, 2
    penta = [1.0, 1.1892, 1.3348, 1.4983, 1.7818, 2.0, 2.3784]
    if mode == "war":
        # Energetic Han Xin tactical tension motif (8th notes per bar)
        motif = [0, 3, 2, 0, 4, 3, 2, 1,  0, 3, 5, 3, 4, 2, 1, 0]
        drum_pattern = [1.0, 0.0, 0.45, 0.25, 0.85, 0.0, 0.55, 0.35]
    else:
        # Brooding Qin Empire rise-and-fall motif
        motif = [0, 2, 3, 5, 4, 3, 2, 0,  1, 2, 4, 3, 2, 1, 0, 0]
        drum_pattern = [1.0, 0.0, 0.35, 0.0, 0.75, 0.25, 0.45, 0.2]

    buf_l = [0.0] * n_samples
    buf_r = [0.0] * n_samples

    # 1. Brooding orchestral low string pad (root + fifth + octave, slight stereo detune)
    chord_freqs = [root_hz * 0.5, root_hz, root_hz * 1.4983, root_hz * 2.0]
    for i in range(n_samples):
        t = i / SR
        swell = 0.72 + 0.28 * math.sin(2.0 * math.pi * t / (bar_sec * 4) - math.pi / 2)
        sl = 0.0
        sr = 0.0
        for idx, f in enumerate(chord_freqs):
            amp = [0.24, 0.22, 0.14, 0.08][idx]
            # Warm bowed string (fundamental + 2nd + 3rd harmonic)
            fl = f * (1.0 - 0.0018 * (idx % 2))
            fr = f * (1.0 + 0.0018 * (idx % 2))
            sl += amp * (math.sin(2 * math.pi * fl * t) + 0.35 * math.sin(4 * math.pi * fl * t) + 0.12 * math.sin(6 * math.pi * fl * t))
            sr += amp * (math.sin(2 * math.pi * fr * t) + 0.35 * math.sin(4 * math.pi * fr * t) + 0.12 * math.sin(6 * math.pi * fr * t))
        buf_l[i] += sl * swell * 0.45
        buf_r[i] += sr * swell * 0.45

    # 2. Deep war drums (taiko/buk pitch-drop sine + filtered thump)
    step_sec = beat_sec / 2.0
    total_steps = int(round(dur / step_sec))
    drum_len = int(0.45 * SR)
    for step in range(total_steps):
        vel = drum_pattern[step % len(drum_pattern)]
        if vel <= 0:
            continue
        start = int(step * step_sec * SR)
        is_downbeat = (step % 8 == 0)
        base_f = 58.0 if is_downbeat else 82.0
        for j in range(drum_len):
            idx = (start + j) % n_samples
            lt = j / SR
            env = math.exp(-lt * (7.5 if is_downbeat else 11.0))
            # Pitch drop from 2.2x to 1x in first 70ms
            inst_f = base_f * (1.0 + 1.3 * math.exp(-lt * 32.0))
            val = math.sin(2.0 * math.pi * inst_f * lt) * env * vel * (0.68 if is_downbeat else 0.42)
            # Subtle stereo width on tom hits
            pan = 0.5 if is_downbeat else (0.35 if step % 4 == 2 else 0.65)
            buf_l[idx] += val * (1.0 - pan * 0.3)
            buf_r[idx] += val * (0.7 + pan * 0.3)

    # 3. Plucked pentatonic guzheng / koto tension arpeggio
    pluck_len = int(0.95 * SR)
    for step in range(total_steps):
        if step % 2 != 0 and mode == "empire":
            continue
        note_idx = motif[step % len(motif)]
        freq = root_hz * 2.0 * penta[note_idx]
        start = int(step * step_sec * SR)
        vel = 0.24 if (step % 4 == 0) else 0.15
        pan = 0.3 + 0.4 * ((step * 3) % 5) / 4.0
        for j in range(pluck_len):
            idx = (start + j) % n_samples
            lt = j / SR
            env = (1.0 - math.exp(-lt * 180.0)) * math.exp(-lt * 4.8)
            # Plucked string overtones
            sig = (
                math.sin(2 * math.pi * freq * lt)
                + 0.45 * math.sin(4 * math.pi * freq * lt) * math.exp(-lt * 4.0)
                + 0.22 * math.sin(6 * math.pi * freq * lt) * math.exp(-lt * 8.0)
            ) * env * vel
            buf_l[idx] += sig * (1.0 - pan * 0.4)
            buf_r[idx] += sig * (0.6 + pan * 0.4)

    # 4. Soft low bronze gong on Bar 1 and Bar 5
    gong_len = int(3.2 * SR)
    for bar in (0, 4):
        start = int(bar * bar_sec * SR)
        for j in range(gong_len):
            idx = (start + j) % n_samples
            lt = j / SR
            env = (1.0 - math.exp(-lt * 25.0)) * math.exp(-lt * 1.15)
            g = (
                0.55 * math.sin(2 * math.pi * (root_hz * 0.5) * lt)
                + 0.30 * math.sin(2 * math.pi * (root_hz * 1.19) * lt)
                + 0.15 * math.sin(2 * math.pi * (root_hz * 1.87) * lt)
            ) * env * 0.26
            buf_l[idx] += g
            buf_r[idx] += g

    # Normalize safely to -1.5 dBFS
    peak = max(max(abs(x) for x in buf_l), max(abs(x) for x in buf_r), 1e-6)
    gain = 0.84 / peak

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        frames = bytearray()
        for l, r in zip(buf_l, buf_r):
            il = max(-32767, min(32767, int(l * gain * 32767)))
            ir = max(-32767, min(32767, int(r * gain * 32767)))
            frames.extend(struct.pack("<hh", il, ir))
        wf.writeframes(frames)
    print(f"Generated BGM loop: {out_wav} ({dur:.2f}s, {bpm} BPM)")


if __name__ == "__main__":
    synth_loop(BASE / "ep01-hanshin" / "bgm_epic.wav", bpm=96.0, root_hz=146.83, mode="war")     # D minor war drums + guzheng
    synth_loop(BASE / "ep02-qin-fall" / "bgm_epic.wav", bpm=84.0, root_hz=130.81, mode="empire") # C minor brooding imperial
