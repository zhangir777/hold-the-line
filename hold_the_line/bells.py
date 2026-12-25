"""Bell strikes as a small WAV file, at telephone quality."""

import io
import math
import struct
import wave

RATE = 8000
STRIKE = 0.42  # seconds between strikes in a group
PAUSE = 1.0  # extra silence between groups


def strike_times(groups: tuple[int, ...]) -> list[float]:
    times, at = [], 0.3
    for count in groups:
        for _ in range(count):
            times.append(at)
            at += STRIKE
        at += PAUSE
    return times


def seconds(groups: tuple[int, ...]) -> float:
    return strike_times(groups)[-1] + 1.2


def wav(groups: tuple[int, ...]) -> bytes:
    samples = [0.0] * int(seconds(groups) * RATE)
    for start in strike_times(groups):
        first = int(start * RATE)
        for i in range(min(int(1.1 * RATE), len(samples) - first)):
            t = i / RATE
            ring = math.sin(math.tau * 880 * t) + 0.5 * math.sin(math.tau * 2217 * t)
            samples[first + i] += 0.32 * ring * math.exp(-7 * t)
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        limited = (max(-1.0, min(1.0, s)) for s in samples)
        file.writeframes(b"".join(struct.pack("<h", int(s * 32000)) for s in limited))
    return out.getvalue()
