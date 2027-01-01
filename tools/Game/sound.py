"""把下載的錄音做成可以無縫重播的音檔，由 assets.py 呼叫。錄音以 ffmpeg 解碼，原始檔只讀不改。"""

import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfiltfilt

RATE = 48000


def read(ffmpeg: Path, file: Path, start: float = 0, length: float | None = None, channels: int = 2, slow: float = 1) -> np.ndarray:
    cut = ["-ss", str(start / slow)] + (["-t", str(length / slow)] if length else []) + (["-af", f"atempo={slow}"] if slow != 1 else [])  # 放慢但音高不變，時間軸跟著變長
    raw = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(file), *cut, "-ac", str(channels), "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<f4").reshape(-1, channels).astype(float)


def band(x: np.ndarray, low: float | None, high: float | None) -> np.ndarray:
    for edge, kind in ((low, "highpass"), (high, "lowpass")):
        if edge:
            x = sosfiltfilt(butter(2, edge, kind, fs=RATE, output="sos"), x, axis=0)
    return x


def loop(x: np.ndarray, fade: float, align: bool = False) -> np.ndarray:
    """把結尾疊進開頭，首尾相接時聽不出接縫。align 為有固定節奏的聲音（引擎），先對齊再疊。"""
    n = int(fade * RATE)
    if align:
        head = x[:n].mean(axis=1)
        reach = RATE // 10  # 往前找 0.1 秒，涵蓋兩次以上的點火
        shifts = [float(head @ x[len(x) - n - k : len(x) - k].mean(axis=1)) for k in range(reach)]
        x = x[: len(x) - int(np.argmax(shifts))]
    t = np.linspace(0, 1, n)[:, None]
    up, down = (t, 1 - t) if align else (np.sin(t * np.pi / 2), np.cos(t * np.pi / 2))
    return np.vstack([x[-n:] * down + x[:n] * up, x[n:-n]])


def steady(x: np.ndarray, seconds: float, amount: float) -> np.ndarray:
    """減少忽大忽小。amount 1 為完全拉平。"""
    n = int(seconds * RATE)
    loud = np.sqrt(smooth((x**2).mean(axis=1), n) + 1e-12)
    return x * ((np.median(loud) / loud) ** amount)[:, None]


def hush(x: np.ndarray, over: float) -> np.ndarray:
    """突然變大聲的地方（例如浪頭）柔和壓低，超過平時 over dB 的部分只留一成五。"""
    loud = np.sqrt(smooth((x**2).mean(axis=1), int(0.2 * RATE)) + 1e-12)
    much = np.maximum(20 * np.log10(loud / np.median(loud)) - over, 0)
    return x * (10 ** (-0.85 * much / 20))[:, None]


def smooth(v: np.ndarray, n: int) -> np.ndarray:
    for _ in range(2):
        c = np.cumsum(np.pad(v, (n // 2 + 1, n - n // 2 - 1), "reflect"))
        v = (c[n:] - c[:-n])[: len(v)] / n
    return np.maximum(v, 0)


def quiet(x: np.ndarray, floor: float = 0.12) -> np.ndarray:
    """壓低錄音機本身的底噪：每個頻率取最安靜時的大小當底噪。"""
    size, hop = 2048, 512
    win = np.hanning(size + 1)[:-1]
    out = np.zeros((len(x) + size, x.shape[1]))
    for c in range(x.shape[1]):
        v = np.pad(x[:, c], (0, size))
        frames = np.lib.stride_tricks.sliding_window_view(v, size)[::hop] * win
        f = np.fft.rfft(frames, axis=1)
        mag = np.abs(f)
        noise = np.percentile(mag[::4], 30, axis=0) * 1.8
        gain = np.maximum(1 - (noise / np.maximum(mag, 1e-12)) ** 2, floor)
        gain = (gain + np.roll(gain, 1, axis=0) + np.roll(gain, 2, axis=0)) / 3
        back = np.fft.irfft(f * gain, size, axis=1) * win
        for i, row in enumerate(back):
            out[i * hop : i * hop + size, c] += row
    return out[: len(x)] / 1.5


def level(x: np.ndarray, rms_db: float) -> np.ndarray:
    """調到指定平均音量，過高的瞬間柔和壓低，不會破音。"""
    x = x * 10 ** (rms_db / 20) / np.sqrt((x**2).mean())
    limit = 0.7
    over = np.abs(x) > limit
    x[over] = np.sign(x[over]) * (limit + (1 - limit) * np.tanh((np.abs(x[over]) - limit) / (1 - limit)))
    return x * 0.97


def echo(x: np.ndarray, seconds: float = 2.2) -> np.ndarray:
    """隧道裡的回音。用循環卷積，結果仍然首尾相接。"""
    n = int(seconds * RATE)
    rng = np.random.default_rng(5)
    tail = rng.normal(size=(n, 2)) * np.exp(-np.arange(n) / RATE * 6.9 / seconds)[:, None]
    tail = band(np.pad(tail, ((0, len(x) - n), (0, 0))), 90, 2600)
    return np.fft.irfft(np.fft.rfft(x.mean(axis=1)[:, None], axis=0) * np.fft.rfft(tail, axis=0), len(x), axis=0)


def once(x: np.ndarray, peak: float, soft: float = 0.005) -> np.ndarray:
    """只播一次的聲音：前後淡入淡出（soft 是淡入幾秒），調到指定的最大音量。"""
    x = x.copy()
    head, tail = int(RATE * soft), min(len(x) // 4, RATE // 4)
    x[:head] *= np.linspace(0, 1, head)[:, None]
    x[-tail:] *= np.linspace(1, 0, tail)[:, None]
    return x * peak / np.abs(x).max()


def save(path: Path, x: np.ndarray):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(x.shape[1])
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(np.rint(np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def make(ffmpeg: Path, file: Path, name: str, start: float = 0, length: float | None = None, low: float | None = None, high: float | None = None,
         rms: float = -26, fade: float = 6, even: float = 0, clean: bool = False, air: float = 1, engine: bool = False, peak: float | None = None, soft: float = 0.005, slow: float = 1, over: float | None = None) -> dict[str, np.ndarray]:
    x = band(read(ffmpeg, file, start, length, slow=slow), low, high)
    if clean:
        x = quiet(x)
    if even:
        x = steady(x, 6, even)
    if over is not None:
        x = hush(x, over)
    if air != 1:  # 4.5 kHz 以上的蟲鳴，聽久了刺耳
        x = x - (1 - air) * band(x, 4500, None)
    if peak:
        return {name: once(x, peak, soft)}
    x = loop(x, fade, engine)
    out = {name: level(x, rms)}
    if engine:
        out[f"{name}_echo"] = level(echo(x), rms)
    return out
