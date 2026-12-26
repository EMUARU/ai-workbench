"""A QR code for an address, so nobody types one on a phone. Bytes, error correction M,
versions 1 to 6 (106 bytes), ISO/IEC 18004."""

from __future__ import annotations

# version -> (error-correction words per block, blocks, data words per block)
_M = {
    1: (10, 1, 16),
    2: (16, 1, 28),
    3: (26, 1, 44),
    4: (18, 2, 32),
    5: (24, 2, 43),
    6: (16, 4, 27),
}

_EXP = [1]
for _ in range(254):
    _EXP.append((_EXP[-1] << 1) ^ (0x11D if _EXP[-1] & 0x80 else 0))
_LOG = {v: i for i, v in enumerate(_EXP)}


def _mul(a: int, b: int) -> int:
    return _EXP[(_LOG[a] + _LOG[b]) % 255] if a and b else 0


def _correction(data: list[int], n: int) -> list[int]:
    gen = [1]
    for i in range(n):
        gen = [a ^ _mul(b, _EXP[i]) for a, b in zip([*gen, 0], [0, *gen], strict=True)]
    rest = [*data, *[0] * n]
    for i in range(len(data)):
        lead = rest[i]
        for j, g in enumerate(gen):
            rest[i + j] ^= _mul(g, lead)
    return rest[len(data) :]


def _words(text: bytes, version: int) -> list[int]:
    n, blocks, size = _M[version]
    bits = f"0100{len(text):08b}" + "".join(f"{b:08b}" for b in text)
    room = blocks * size * 8
    bits += "0" * min(4, room - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(blocks * size - len(words))]
    data = [words[i * size : (i + 1) * size] for i in range(blocks)]
    extra = [_correction(block, n) for block in data]
    return [w for part in (data, extra) for row in zip(*part, strict=True) for w in row]


def _penalty(m: list[list[int]]) -> int:
    size, score = len(m), 0
    for lines in (m, list(zip(*m, strict=True))):
        for line in lines:
            row = "".join(map(str, line))
            run = 1
            for a, b in zip(row, row[1:] + "x", strict=True):
                if a == b:
                    run += 1
                    continue
                score += run - 2 if run >= 5 else 0
                run = 1
            for i in range(size - 10):
                score += 40 * (row[i : i + 11] in ("10111010000", "00001011101"))
    for y in range(size - 1):
        for x in range(size - 1):
            score += 3 * (m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1])
    dark = sum(map(sum, m)) * 100 / size**2
    return score + 10 * int(abs(dark - 50) // 5)


_MASKS = (
    lambda y, x: (y + x) % 2 == 0,
    lambda y, x: y % 2 == 0,
    lambda y, x: x % 3 == 0,
    lambda y, x: (y + x) % 3 == 0,
    lambda y, x: (y // 2 + x // 3) % 2 == 0,
    lambda y, x: y * x % 2 + y * x % 3 == 0,
    lambda y, x: (y * x % 2 + y * x % 3) % 2 == 0,
    lambda y, x: ((y + x) % 2 + y * x % 3) % 2 == 0,
)


def matrix(text: str) -> list[list[int]]:
    """Rows of 0 and 1 (dark), without the light border of 4 that has to go around it."""
    data = text.encode()
    fits = [v for v, (_, blocks, size) in _M.items() if len(data) + 2 <= blocks * size]
    if not fits:
        raise ValueError("too long for this QR code")
    version = fits[0]
    size = 17 + 4 * version
    m: list[list[int | None]] = [[None] * size for _ in range(size)]

    def square(cy: int, cx: int, rings: tuple[int, ...]) -> None:
        r = len(rings) - 1
        for y in range(max(0, cy - r), min(size, cy + r + 1)):
            for x in range(max(0, cx - r), min(size, cx + r + 1)):
                m[y][x] = rings[max(abs(y - cy), abs(x - cx))]

    for cy, cx in ((3, 3), (3, size - 4), (size - 4, 3)):
        square(cy, cx, (1, 1, 0, 1, 0))
    if version > 1:
        square(size - 7, size - 7, (1, 0, 1))
    for i in range(8, size - 8):
        m[6][i] = m[i][6] = 1 - i % 2
    m[size - 8][8] = 1
    # where the format goes, twice; the first bit is the highest one
    first = [(8, x) for x in (0, 1, 2, 3, 4, 5, 7, 8)] + [(y, 8) for y in (7, 5, 4, 3, 2, 1, 0)]
    second = [(y, 8) for y in range(size - 1, size - 8, -1)]
    second += [(8, x) for x in range(size - 8, size)]
    for y, x in (*first, *second):
        m[y][x] = 0

    bits = "".join(f"{w:08b}" for w in _words(data, version))
    free, up = [], True
    for right in (x for x in range(size - 1, 0, -2)):
        col = right if right > 6 else right - 1
        for y in range(size - 1, -1, -1) if up else range(size):
            free += [(y, x) for x in (col, col - 1) if m[y][x] is None]
        up = not up

    best = None
    for number, mask in enumerate(_MASKS):
        out = [list(row) for row in m]
        for i, (y, x) in enumerate(free):
            out[y][x] = (int(bits[i]) if i < len(bits) else 0) ^ mask(y, x)
        form = number << 10  # level M is 00
        for shift in range(4, -1, -1):
            if form >> (shift + 10) & 1:
                form ^= 0x537 << shift
        form = (number << 10 | form) ^ 0x5412
        for cells in (first, second):
            for i, (y, x) in enumerate(cells):
                out[y][x] = form >> (14 - i) & 1
        score = _penalty(out)
        if best is None or score < best[0]:
            best = (score, out)
    return best[1]
