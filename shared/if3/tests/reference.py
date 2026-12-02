"""Independent byte-level implementation of the IF-3 event digest wire specification."""
import struct

MASK = (1 << 64) - 1
H1 = bytes(range(16))
H2 = bytes(range(16, 32))


def siphash24(key, message):
    k0, k1 = struct.unpack("<QQ", key)
    state = [k0 ^ 0x736F6D6570736575, k1 ^ 0x646F72616E646F6D,
             k0 ^ 0x6C7967656E657261, k1 ^ 0x7465646279746573]

    def rotate(x, n):
        return ((x << n) | (x >> (64 - n))) & MASK

    def mix(x, y, n):
        state[x] = (state[x] + state[y]) & MASK
        state[y] = rotate(state[y], n) ^ state[x]

    def rounds(n):
        for _ in range(n):
            mix(0, 1, 13)
            state[0] = rotate(state[0], 32)
            mix(2, 3, 16)
            mix(0, 3, 21)
            mix(2, 1, 17)
            state[2] = rotate(state[2], 32)

    tail = len(message) % 8
    end = len(message) - tail
    packed = message[:end] + message[end:].ljust(7, b"\0") + bytes((len(message) % 256,))
    for (word,) in struct.iter_unpack("<Q", packed):
        state[3] ^= word
        rounds(2)
        state[0] ^= word
    state[2] ^= 0xff
    rounds(4)
    a, b, c, d = state
    return a ^ b ^ c ^ d


def encode(kind, coords):
    if kind not in (1, 2) or not coords or len(coords) != len(set(coords)):
        raise ValueError("invalid canonical event")
    return b"IF3E\x01" + bytes((kind, 0, 0)) + struct.pack(
        f"<Q{len(coords)}q", len(coords), *coords)


def summarize(events):
    events = [(k, tuple(t)) for k, t in events]
    if len(events) != len(set(events)) or len({len(t) for _, t in events}) > 1:
        raise ValueError("duplicate event or mixed arity")
    first = second = entered = 0
    for kind, coords in events:
        wire = encode(kind, coords)
        first = (first + siphash24(H1, wire)) & MASK
        second ^= siphash24(H2, wire)
        entered += kind == 1
    return {"n_entered": entered, "n_exited": len(events) - entered,
            "digest": {"count": len(events), "sum_h1": f"{first:016x}", "xor_h2": f"{second:016x}"}}


if __name__ == "__main__":
    # Published SipHash reference vectors for key 00..0f and prefix of bytes 00..3f.
    assert [siphash24(H1, bytes(range(n))) for n in range(4)] == [
        0x726FDB47DD0E0E31, 0x74F839C593DC67FD, 0x0D6C8009D9A94F5A, 0x85676696D7FB7E2D]
