"""A small QR code encoder: byte mode, versions 1-10, error correction L or M.

encode(text) returns (size, rows) where rows[y][x] is 1 for a dark module. It
follows the QR spec (ISO 18004) and the layout of Project Nayuki's reference
encoder, cut down to what a URL on a badge needs.
"""

# per version 1-10: error correction codewords per block, and number of blocks
_ECC_PER_BLOCK = {"L": (7, 10, 15, 20, 26, 18, 20, 24, 30, 18),
                  "M": (10, 16, 26, 18, 24, 16, 18, 22, 22, 26)}
_BLOCKS = {"L": (1, 1, 1, 1, 1, 2, 2, 2, 2, 4),
           "M": (1, 1, 1, 2, 2, 4, 4, 4, 5, 5)}
_FORMAT = {"L": 1, "M": 0}


def _raw_modules(ver):
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        align = ver // 7 + 2
        result -= (25 * align - 10) * align - 55
        if ver >= 7:
            result -= 36
    return result


def _data_codewords(ver, ecl):
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[ecl][ver - 1] * _BLOCKS[ecl][ver - 1]


def _gf_mul(x, y):
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 2)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _alignment(ver, size):
    if ver == 1:
        return []
    count = ver // 7 + 2
    step = (ver * 8 + count * 3 + 5) // (count * 4 - 4) * 2
    result = [size - 7 - i * step for i in range(count - 1)]
    result.append(6)
    result.reverse()
    return result


def _mask_bit(mask, x, y):
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return x * y % 2 + x * y % 3 == 0
    if mask == 6:
        return (x * y % 2 + x * y % 3) % 2 == 0
    return ((x + y) % 2 + x * y % 3) % 2 == 0


class _Grid:
    def __init__(self, ver):
        self.size = size = ver * 4 + 17
        self.dark = [bytearray(size) for _ in range(size)]
        self.fixed = [bytearray(size) for _ in range(size)]

    def set(self, x, y, dark):
        self.dark[y][x] = 1 if dark else 0
        self.fixed[y][x] = 1


def _function_patterns(grid, ver):
    size = grid.size
    for i in range(size):
        grid.set(6, i, i % 2 == 0)
        grid.set(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    grid.set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    spots = _alignment(ver, size)
    last = len(spots) - 1
    for i, ay in enumerate(spots):
        for j, ax in enumerate(spots):
            if (i == 0 and j == 0) or (i == 0 and j == last) or (i == last and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    grid.set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
    _format_bits(grid, "M", 0)      # reserve the format area; drawn for real later
    if ver >= 7:
        rem = ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = ver << 12 | rem
        for i in range(18):
            bit = (bits >> i) & 1
            a, b = size - 11 + i % 3, i // 3
            grid.set(a, b, bit)
            grid.set(b, a, bit)


def _format_bits(grid, ecl, mask):
    size = grid.size
    data = _FORMAT[ecl] << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    bits = (data << 10 | rem) ^ 0x5412
    bit = lambda i: (bits >> i) & 1
    for i in range(6):
        grid.set(8, i, bit(i))
    grid.set(8, 7, bit(6))
    grid.set(8, 8, bit(7))
    grid.set(7, 8, bit(8))
    for i in range(9, 15):
        grid.set(14 - i, 8, bit(i))
    for i in range(8):
        grid.set(size - 1 - i, 8, bit(i))
    for i in range(8, 15):
        grid.set(8, size - 15 + i, bit(i))
    grid.set(8, size - 8, 1)


def _codewords(data, ver, ecl):
    blocks_n = _BLOCKS[ecl][ver - 1]
    ecc_len = _ECC_PER_BLOCK[ecl][ver - 1]
    raw = _raw_modules(ver) // 8
    short_n = blocks_n - raw % blocks_n
    short_len = raw // blocks_n
    divisor = _rs_divisor(ecc_len)
    blocks, k = [], 0
    for i in range(blocks_n):
        take = short_len - ecc_len + (0 if i < short_n else 1)
        dat = list(data[k:k + take])
        k += take
        ecc = _rs_remainder(dat, divisor)
        if i < short_n:
            dat.append(0)
        blocks.append(dat + ecc)
    result = []
    for i in range(len(blocks[0])):
        for j, block in enumerate(blocks):
            if i != short_len - ecc_len or j >= short_n:
                result.append(block[i])
    return result


def _place(grid, codewords):
    size = grid.size
    total = len(codewords) * 8
    i = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            y = size - 1 - vert if upward else vert
            for x in (right, right - 1):
                if not grid.fixed[y][x] and i < total:
                    grid.dark[y][x] = (codewords[i >> 3] >> (7 - (i & 7))) & 1
                    i += 1
        right -= 2


def _apply_mask(grid, mask):
    for y in range(grid.size):
        row, fixed = grid.dark[y], grid.fixed[y]
        for x in range(grid.size):
            if not fixed[x] and _mask_bit(mask, x, y):
                row[x] ^= 1


def _penalty(grid):
    size, dark = grid.size, grid.dark
    score = 0
    lines = [bytes(row) for row in dark]
    lines += [bytes(dark[y][x] for y in range(size)) for x in range(size)]
    for line in lines:
        run, prev = 0, -1
        for v in line:
            if v == prev:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run, prev = 1, v
        padded = b"\x00" * 4 + line + b"\x00" * 4
        for pattern in (b"\x01\x00\x01\x01\x01\x00\x01\x00\x00\x00\x00",
                        b"\x00\x00\x00\x00\x01\x00\x01\x01\x01\x00\x01"):
            at = padded.find(pattern)
            while at >= 0:
                score += 40
                at = padded.find(pattern, at + 1)
    for y in range(size - 1):
        for x in range(size - 1):
            v = dark[y][x]
            if v == dark[y][x + 1] == dark[y + 1][x] == dark[y + 1][x + 1]:
                score += 3
    count = sum(sum(row) for row in dark)
    total = size * size
    score += (abs(count * 20 - total * 10) + total - 1) // total * 10 - 10 if count * 20 != total * 10 else 0
    return score


def encode(text, ecl="M", mask=None):
    data = text.encode() if isinstance(text, str) else bytes(text)
    for ver in range(1, 11):
        count_bits = 8 if ver < 10 else 16
        capacity = _data_codewords(ver, ecl) * 8
        if 4 + count_bits + len(data) * 8 <= capacity:
            break
    else:
        raise ValueError("text too long for a QR code here")

    bits = []

    def put(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(4, 4)
    put(len(data), count_bits)
    for b in data:
        put(b, 8)
    put(0, min(4, capacity - len(bits)))
    put(0, (-len(bits)) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    words = [int("".join(str(b) for b in bits[i:i + 8]), 2) for i in range(0, len(bits), 8)]

    grid = _Grid(ver)
    _function_patterns(grid, ver)
    _place(grid, _codewords(words, ver, ecl))

    best = None
    for candidate in ((mask,) if mask is not None else range(8)):
        _apply_mask(grid, candidate)
        _format_bits(grid, ecl, candidate)
        if mask is not None:
            break
        score = _penalty(grid)
        if best is None or score < best[0]:
            best = (score, candidate)
        _apply_mask(grid, candidate)        # undo
    if mask is None:
        _apply_mask(grid, best[1])
        _format_bits(grid, ecl, best[1])
    return grid.size, grid.dark
