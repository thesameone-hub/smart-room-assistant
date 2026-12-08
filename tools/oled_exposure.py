"""Host-side OLED exposure comparison for pixel-movement schemes.

Works on 160x128 frames rendered by the firmware drawing code (4-bpp, one hex digit per pixel).
It is a comparison aid for movement schemes. It does not measure wear and says nothing about
permanent burn-in: real panels need physical, long-term observation.
"""
from __future__ import annotations

W, H = 160, 128
SAFE = (2, 2, W - 2, H - 2)  # x0, y0, x1, y1 (exclusive end): the permanent 2 px safe margin


def parse_frame(line: str) -> list[int]:
    if len(line) != W * H:
        raise ValueError("frame must be 160x128 hex digits")
    return [int(c, 16) for c in line]


def lit(frame: list[int]) -> list[tuple[int, int, int]]:
    return [(i % W, i // W, v) for i, v in enumerate(frame) if v]


def ink_bbox(frame: list[int]) -> tuple[int, int, int, int] | None:
    pts = lit(frame)
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def slack_px(frame: list[int]) -> int:
    """Largest symmetric shift that keeps every lit pixel inside the safe rectangle."""
    box = ink_bbox(frame)
    if box is None:
        return 6
    return max(0, min(box[0] - SAFE[0], box[1] - SAFE[1], SAFE[2] - box[2], SAFE[3] - box[3]))


def fits(frame: list[int], positions: list[tuple[int, int]]) -> bool:
    box = ink_bbox(frame)
    if box is None:
        return True
    return all(
        box[0] + dx >= SAFE[0] and box[1] + dy >= SAFE[1] and box[2] + dx <= SAFE[2] and box[3] + dy <= SAFE[3]
        for dx, dy in positions
    )


def exposure(frame: list[int], positions: list[tuple[int, int]]) -> dict[tuple[int, int], int]:
    """Summed luminance per pixel while the frame visits `positions` (one dwell each)."""
    pts = lit(frame)
    acc: dict[tuple[int, int], int] = {}
    for dx, dy in positions:
        for x, y, v in pts:
            key = (x + dx, y + dy)
            acc[key] = acc.get(key, 0) + v
    return acc


def summary(frame: list[int], positions: list[tuple[int, int]]) -> dict[str, float]:
    """peak: highest mean luminance any pixel receives (static frame = its own brightest value).
    spread: lit-pixel count touched, a measure of how widely the same ink is distributed."""
    acc = exposure(frame, positions)
    n = max(1, len(positions))
    return {"peak": max(acc.values(), default=0) / n, "touched": float(len(acc))}
