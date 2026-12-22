"""Synthesize the 'Tidal Glass' interaction sound set and bundle it into client.js.

Run from anywhere:
    python scripts/build_sounds.py
"""

from __future__ import annotations

import base64
import json
import math
import struct
import wave
from io import BytesIO
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SR = 32000


def hz(name: str) -> float:
    names = {
        "D3": 146.832,
        "A3": 220.0,
        "D4": 293.665,
        "F#4": 369.994,
        "A4": 440.0,
        "D5": 587.33,
        "E5": 659.255,
        "F#5": 739.989,
        "A5": 880.0,
        "B5": 987.767,
        "D6": 1174.659,
        "E6": 1318.51,
        "F#6": 1479.978,
        "A6": 1760.0,
    }
    return names[name]


def raised_cos(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    if n == 1:
        return np.ones(1)
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / (n - 1))


def envelope(n: int, attack: float, decay: float, release: float = 0.025, hold: float = 0.0) -> np.ndarray:
    """Percussive attack, exponential decay, and a short cosine tail."""
    a_n = int(round(attack * SR))
    h_n = int(round(hold * SR))
    r_n = int(round(release * SR))
    if a_n + h_n + r_n > n:
        total = max(1, a_n + h_n + r_n)
        scale = n / total
        a_n = int(a_n * scale)
        h_n = int(h_n * scale)
        r_n = int(r_n * scale)
    env = np.zeros(n)
    if a_n > 0:
        env[:a_n] = raised_cos(a_n)
    if h_n > 0:
        env[a_n:a_n + h_n] = 1.0
    start = a_n + h_n
    rest = n - start - r_n
    if rest > 0:
        tt = np.arange(rest) / SR
        env[start:start + rest] = np.exp(-tt / max(decay, 1e-6))
    if r_n > 0:
        env[n - r_n:] *= raised_cos(r_n)[::-1]
    return env


def bandpass(x: np.ndarray, lo: float | None, hi: float | None) -> np.ndarray:
    n = len(x)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    gain = np.ones_like(freqs)
    if lo:
        gain *= 1.0 / (1.0 + (lo / np.maximum(freqs, 1e-6)) ** 4)
    if hi:
        gain *= 1.0 / (1.0 + (freqs / hi) ** 4)
    return np.fft.irfft(spec * gain, n)


def glide_curve(f0: float, f1: float, n: int, glide_time: float) -> np.ndarray:
    if not f1 or f1 == f0 or glide_time <= 0:
        return np.full(n, float(f1 or f0))
    t = np.arange(n) / SR
    w = np.clip(t / glide_time, 0.0, 1.0)
    w = w * w * (3.0 - 2.0 * w)
    return f0 * ((f1 / f0) ** w)


PLUCK = ((1.0, 1.0, 1.0), (2.0, 0.24, 0.55))
WATER = ((1.0, 1.0, 1.0), (2.0, 0.10, 1.35))
SOFT = ((1.0, 1.0, 1.0), (2.0, 0.12, 1.5), (3.0, 0.04, 2.0))
MUTED = ((1.0, 1.0, 1.0), (2.0, 0.08, 1.2), (3.0, 0.03, 1.8))
GLASS = (
    (1.0, 1.0, 1.0),
    (2.01, 0.30, 1.5),
    (2.76, 0.13, 2.0),
    (4.10, 0.065, 2.7),
    (5.43, 0.025, 3.3),
)
WARM_GLASS = (
    (1.0, 1.0, 1.0),
    (2.0, 0.25, 1.45),
    (2.76, 0.085, 2.0),
    (4.10, 0.035, 2.8),
)


def tone(
    freq: float,
    duration: float,
    *,
    decay: float,
    attack: float = 0.004,
    release: float = 0.035,
    partials=SOFT,
    glide: float | None = None,
    glide_time: float = 0.1,
    seed: int = 0,
) -> np.ndarray:
    n = int(round(duration * SR))
    freq_curve = glide_curve(freq, glide or freq, n, glide_time)
    out = np.zeros(n)
    rng = np.random.default_rng(seed)
    for ratio, amp, decay_mul in partials:
        phase = 2 * math.pi * np.cumsum(freq_curve * ratio) / SR
        phase += rng.uniform(0, 2 * math.pi)
        env = envelope(n, attack, max(0.004, decay * decay_mul), release=release)
        out += amp * env * np.sin(phase)
    return out


def noise_burst(
    duration: float,
    lo: float,
    hi: float,
    *,
    attack: float = 0.004,
    decay: float = 0.05,
    release: float = 0.025,
    seed: int = 0,
) -> np.ndarray:
    n = int(round(duration * SR))
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n)
    return bandpass(noise, lo, hi) * envelope(n, attack, decay, release=release)


def place(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    start = int(round(at * SR))
    if start >= len(buf):
        return
    end = min(len(buf), start + len(sig))
    buf[start:end] += gain * sig[: end - start]


def room(x: np.ndarray, *, wet: float, rt60: float, pre_delay: float = 0.006, seed: int = 7) -> np.ndarray:
    """A small synthetic chamber: decaying, band-limited noise convolved with the dry mix."""
    n_ir = int(round((rt60 + pre_delay) * SR))
    tt = np.arange(n_ir) / SR - pre_delay
    decay_env = np.where(tt >= 0, np.exp(-6.9 * np.maximum(tt, 0) / rt60), 0.0)
    rng = np.random.default_rng(seed)
    ir = bandpass(rng.standard_normal(n_ir), 260, 5600) * decay_env
    energy = float(np.sqrt(np.sum(ir * ir)))
    if energy <= 1e-9:
        return x
    ir /= energy
    conv = np.convolve(x, ir, mode="full")[: len(x)]
    return x + wet * conv


def finish(buf: np.ndarray, peak: float = 0.88, fade: float = 0.02) -> np.ndarray:
    buf = buf - float(np.mean(buf))
    buf = bandpass(buf, 28, None)
    n_fade = min(len(buf), int(round(fade * SR)))
    if n_fade > 1:
        buf[-n_fade:] *= raised_cos(n_fade)[::-1]
    top = float(np.max(np.abs(buf)))
    if top > 1e-9:
        buf *= peak / top
    return buf


def build_tap() -> np.ndarray:
    buf = np.zeros(int(0.085 * SR))
    place(buf, tone(hz("D6"), 0.078, decay=0.017, attack=0.0012, release=0.012, partials=PLUCK), 0.0)
    place(buf, noise_burst(0.008, 3200, 9000, attack=0.001, decay=0.0018, release=0.002, seed=11), 0.0, 0.10)
    return finish(buf, 0.88, fade=0.006)


def build_toggle() -> np.ndarray:
    buf = np.zeros(int(0.175 * SR))
    place(buf, tone(hz("D6"), 0.09, decay=0.014, attack=0.0015, release=0.015, partials=PLUCK), 0.0, 0.9)
    place(buf, tone(hz("A5"), 0.085, decay=0.016, attack=0.0015, release=0.015, partials=PLUCK), 0.062, 0.72)
    return finish(buf, 0.82, fade=0.006)


def build_send() -> np.ndarray:
    buf = np.zeros(int(0.44 * SR))
    bubble = tone(
        hz("A5"), 0.30, decay=0.115, attack=0.006, release=0.06, partials=WATER,
        glide=hz("E6"), glide_time=0.13,
    )
    place(buf, bubble, 0.0, 0.86)
    spark = tone(hz("A6"), 0.22, decay=0.07, attack=0.003, release=0.05, partials=PLUCK)
    place(buf, spark, 0.155, 0.22)
    air = noise_burst(0.24, 1300, 5600, attack=0.05, decay=0.14, release=0.05, seed=3)
    place(buf, air, 0.0, 0.035)
    return finish(buf, 0.84, fade=0.03)


def build_think() -> np.ndarray:
    buf = np.zeros(int(0.285 * SR))
    bubble = tone(
        hz("A4"), 0.24, decay=0.13, attack=0.007, release=0.06, partials=WATER,
        glide=hz("D5"), glide_time=0.09,
    )
    place(buf, bubble, 0.0, 0.8)
    cushion = tone(hz("A3"), 0.25, decay=0.2, attack=0.03, release=0.08, partials=SOFT)
    place(buf, cushion, 0.0, 0.14)
    return finish(buf, 0.76, fade=0.03)


def build_cancel() -> np.ndarray:
    buf = np.zeros(int(0.39 * SR))
    bubble = tone(
        hz("A5"), 0.28, decay=0.13, attack=0.006, release=0.07, partials=WATER,
        glide=hz("D5"), glide_time=0.12,
    )
    place(buf, bubble, 0.0, 0.8)
    puff = noise_burst(0.18, 700, 3000, attack=0.02, decay=0.09, release=0.05, seed=5)
    place(buf, puff, 0.0, 0.03)
    return finish(buf, 0.8, fade=0.035)


def build_done() -> np.ndarray:
    buf = np.zeros(int(1.24 * SR))
    sequence = [
        ("D5", 0.0, 0.52, 0.60),
        ("F#5", 0.09, 0.56, 0.55),
        ("A5", 0.18, 0.58, 0.52),
        ("D6", 0.29, 0.68, 0.50),
    ]
    for idx, (note, at, dur, gain) in enumerate(sequence):
        place(
            buf,
            tone(hz(note), dur, decay=0.34, attack=0.004, release=0.12, partials=GLASS, seed=idx + 1),
            at,
            gain,
        )
    place(buf, tone(hz("D4"), 1.1, decay=0.5, attack=0.04, release=0.25, partials=SOFT), 0.0, 0.20)
    place(buf, tone(hz("A4"), 1.0, decay=0.45, attack=0.04, release=0.22, partials=SOFT), 0.0, 0.12)
    place(
        buf,
        tone(hz("A6"), 0.5, decay=0.2, attack=0.005, release=0.15, partials=PLUCK),
        0.43,
        0.08,
    )
    buf = room(buf, wet=0.17, rt60=0.72, seed=21)
    return finish(buf, 0.9, fade=0.12)


def build_notify() -> np.ndarray:
    buf = np.zeros(int(1.34 * SR))
    place(buf, tone(hz("A5"), 1.05, decay=0.46, attack=0.005, release=0.3, partials=GLASS, seed=31), 0.0, 0.56)
    place(buf, tone(hz("E6"), 1.0, decay=0.42, attack=0.005, release=0.28, partials=GLASS, seed=32), 0.14, 0.50)
    place(buf, tone(hz("A4"), 1.05, decay=0.5, attack=0.03, release=0.25, partials=SOFT), 0.0, 0.14)
    # A quiet delayed reflection makes this read as a call rather than a completion flourish.
    place(buf, tone(hz("E6"), 0.55, decay=0.22, attack=0.01, release=0.2, partials=WARM_GLASS), 0.46, 0.10)
    buf = room(buf, wet=0.22, rt60=0.9, seed=33)
    return finish(buf, 0.86, fade=0.16)


def build_error() -> np.ndarray:
    buf = np.zeros(int(0.86 * SR))
    place(
        buf,
        tone(hz("F#4"), 0.55, decay=0.23, attack=0.008, release=0.14, partials=MUTED, glide=hz("F#4") * 0.98, glide_time=0.18, seed=41),
        0.0,
        0.56,
    )
    place(
        buf,
        tone(hz("D4"), 0.55, decay=0.25, attack=0.008, release=0.16, partials=MUTED, glide=hz("D4") * 0.975, glide_time=0.18, seed=42),
        0.135,
        0.62,
    )
    place(buf, tone(hz("D3"), 0.5, decay=0.2, attack=0.012, release=0.15, partials=SOFT), 0.135, 0.2)
    thud = noise_burst(0.16, 80, 650, attack=0.002, decay=0.035, release=0.08, seed=43)
    place(buf, thud, 0.135, 0.05)
    buf = room(buf, wet=0.09, rt60=0.5, seed=44)
    return finish(buf, 0.8, fade=0.12)


def build_startup() -> np.ndarray:
    buf = np.zeros(int(1.5 * SR))
    sequence = [
        ("D5", 0.0, 0.66, 0.45),
        ("A5", 0.12, 0.68, 0.43),
        ("F#5", 0.24, 0.68, 0.40),
        ("D6", 0.39, 0.86, 0.44),
    ]
    for idx, (note, at, dur, gain) in enumerate(sequence):
        place(
            buf,
            tone(hz(note), dur, decay=0.38, attack=0.005, release=0.18, partials=WARM_GLASS, seed=50 + idx),
            at,
            gain,
        )
    place(buf, tone(hz("D4"), 1.3, decay=0.6, attack=0.08, release=0.3, partials=SOFT), 0.0, 0.22)
    place(buf, tone(hz("A4"), 1.2, decay=0.55, attack=0.08, release=0.28, partials=SOFT), 0.0, 0.13)
    buf = room(buf, wet=0.2, rt60=0.95, seed=51)
    return finish(buf, 0.88, fade=0.2)


BUILDERS = {
    "tap": build_tap,
    "toggle": build_toggle,
    "send": build_send,
    "think": build_think,
    "cancel": build_cancel,
    "done": build_done,
    "notify": build_notify,
    "error": build_error,
    "startup": build_startup,
}

DESCRIPTIONS = {
    "tap": "轻触交互元素",
    "toggle": "开关、复制、模式切换",
    "send": "发送消息",
    "think": "模型开始思考",
    "cancel": "取消或停止",
    "done": "一轮完成",
    "notify": "等待审批或提问",
    "error": "一轮执行失败",
    "startup": "开场动机（试听用）",
}


def wav_bytes(y: np.ndarray) -> bytes:
    pcm = np.clip(np.round(y * 32767.0), -32768, 32767).astype("<i2")
    stream = BytesIO()
    with wave.open(stream, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return stream.getvalue()


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    meta = {}
    b64 = {}
    for name, builder in BUILDERS.items():
        y = builder()
        raw = wav_bytes(y)
        (ASSETS / f"{name}.wav").write_bytes(raw)
        b64[name] = base64.b64encode(raw).decode("ascii")
        rms = float(np.sqrt(np.mean(y * y)))
        meta[name] = {
            "file": f"assets/{name}.wav",
            "duration_ms": round(len(y) / SR * 1000),
            "sample_rate": SR,
            "channels": 1,
            "peak": round(float(np.max(np.abs(y))), 3),
            "rms_db": round(20 * math.log10(max(rms, 1e-9)), 1),
            "description": DESCRIPTIONS[name],
            "bytes": len(raw),
        }
        print(f"{name:8s} {meta[name]['duration_ms']:4d} ms  {len(raw):6d} bytes  peak {meta[name]['peak']:.2f}  rms {meta[name]['rms_db']} dB")

    (ASSETS / "sounds.json").write_text(
        json.dumps(
            {
                "name": "Tidal Glass",
                "theme": "DSH 潮汐玻璃",
                "sample_rate": SR,
                "sounds": meta,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    preview_html = """<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DSH 潮汐玻璃 · 交互音效试听</title>
<style>
  :root { color-scheme: light dark; --ink: #12312d; --paper: #eef8f5; --card: #ffffffcc; --accent: #0d9488; }
  @media (prefers-color-scheme: dark) { :root { --ink: #d8f3ee; --paper: #0d1f1c; --card: #14302bd9; } }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 34px 20px 50px; background: radial-gradient(circle at 20% 0%, #b9ece1 0, transparent 42%), var(--paper); color: var(--ink); font-family: "Segoe UI", "Microsoft YaHei", system-ui, sans-serif; }
  main { max-width: 880px; margin: 0 auto; }
  h1 { margin: 0; font-size: 27px; letter-spacing: .02em; }
  .sub { opacity: .72; margin: 8px 0 24px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }
  button.sound { text-align: left; padding: 15px 16px; border-radius: 18px; border: 1px solid #2c8b7d33; background: var(--card); color: inherit; cursor: pointer; font: inherit; display: flex; align-items: center; gap: 12px; transition: transform .12s ease, border-color .12s ease; }
  button.sound:hover { transform: translateY(-2px); border-color: var(--accent); }
  button.sound:active { transform: scale(.985); }
  .glyph { width: 40px; height: 40px; flex: none; border-radius: 50%; display: grid; place-items: center; background: #0d94881f; font-size: 20px; }
  .name { font-weight: 650; font-size: 15px; }
  .desc { opacity: .7; font-size: 12px; margin-top: 3px; }
  .ms { margin-left: auto; opacity: .5; font-size: 11px; font-variant-numeric: tabular-nums; }
  .playall { margin-top: 22px; padding: 11px 18px; border-radius: 999px; border: 1px solid var(--accent); background: transparent; color: inherit; font: inherit; cursor: pointer; }
  footer { margin-top: 26px; opacity: .55; font-size: 12px; }
</style>
<main>
  <h1>DSH 潮汐玻璃</h1>
  <div class="sub">一套玻璃马林巴与水泡气质的交互音效 · 点击卡片单独试听</div>
  <div class="grid">
    __CARDS__
  </div>
  <button class="playall" id="playall">▶ 连续试听整组</button>
  <footer>全部声音由脚本合成，可自由用于本机 DSH 界面 · 32 kHz / 16-bit mono WAV</footer>
</main>
<script>
const cards = [...document.querySelectorAll('button.sound')];
cards.forEach(card => card.addEventListener('click', () => {
  const audio = new Audio(card.dataset.src);
  audio.volume = 0.8;
  audio.play();
}));
document.getElementById('playall').addEventListener('click', async () => {
  for (const card of cards) {
    const audio = new Audio(card.dataset.src);
    audio.volume = 0.8;
    await audio.play();
    await new Promise(resolve => audio.addEventListener('ended', resolve, { once: true }));
    await new Promise(resolve => setTimeout(resolve, 90));
  }
});
</script>
</html>
"""
    glyphs = {
        "tap": "·",
        "toggle": "◐",
        "send": "➤",
        "think": "…",
        "cancel": "×",
        "done": "✓",
        "notify": "!",
        "error": "!",
        "startup": "♪",
    }
    cards = []
    for name in BUILDERS:
        info = meta[name]
        cards.append(
            f'<button class="sound" data-src="{info["file"]}">'
            f'<span class="glyph">{glyphs[name]}</span>'
            f'<span><span class="name">{name}</span><div class="desc">{DESCRIPTIONS[name]}</div></span>'
            f'<span class="ms">{info["duration_ms"]} ms</span></button>'
        )
    (ASSETS / "preview.html").write_text(preview_html.replace("__CARDS__", "\n    ".join(cards)), encoding="utf-8")

    template = (ROOT / "src" / "client.template.js").read_text(encoding="utf-8")
    marker = "/*__SOUND_DATA__*/{}"
    if marker not in template:
        raise RuntimeError("client.template.js is missing the /*__SOUND_DATA__*/{} marker")
    embedded = "/*__SOUND_DATA__*/" + json.dumps(b64, ensure_ascii=False, separators=(",", ":"))
    (ROOT / "client.js").write_text(template.replace(marker, embedded), encoding="utf-8")
    total = sum(v["bytes"] for v in meta.values())
    print(f"embedded {total} raw audio bytes in client.js ({total * 4 / 3:.0f} base64 bytes)")


if __name__ == "__main__":
    main()
