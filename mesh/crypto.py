from cryptography.hazmat.primitives import cmac
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

ZERO16 = bytes(16)


def aes_cmac(key: bytes, msg: bytes) -> bytes:
    c = cmac.CMAC(algorithms.AES(key))
    c.update(msg)
    return c.finalize()


def e(key: bytes, block: bytes) -> bytes:
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return enc.update(block) + enc.finalize()


def ccm_encrypt(key: bytes, nonce: bytes, data: bytes, mic_len: int) -> bytes:
    return AESCCM(key, tag_length=mic_len).encrypt(nonce, data, None)


def ccm_decrypt(key: bytes, nonce: bytes, data: bytes, mic_len: int) -> bytes:
    return AESCCM(key, tag_length=mic_len).decrypt(nonce, data, None)


def s1(m: bytes) -> bytes:
    return aes_cmac(ZERO16, m)


def k1(n: bytes, salt: bytes, p: bytes) -> bytes:
    return aes_cmac(aes_cmac(salt, n), p)


def k2(n: bytes, p: bytes = b"\x00") -> tuple[int, bytes, bytes]:
    t = aes_cmac(s1(b"smk2"), n)
    t1 = aes_cmac(t, p + b"\x01")
    t2 = aes_cmac(t, t1 + p + b"\x02")
    t3 = aes_cmac(t, t2 + p + b"\x03")
    return t1[15] & 0x7F, t2, t3


def k3(n: bytes) -> bytes:
    return aes_cmac(aes_cmac(s1(b"smk3"), n), b"id64\x01")[8:]


def k4(n: bytes) -> int:
    return aes_cmac(aes_cmac(s1(b"smk4"), n), b"id6\x01")[15] & 0x3F


def identity_key(netkey: bytes) -> bytes:
    return k1(netkey, s1(b"nkik"), b"id128\x01")


def node_identity_hash(netkey: bytes, random8: bytes, address: int) -> bytes:
    return e(identity_key(netkey), b"\xff" * 6 + random8 + address.to_bytes(2, "big"))[8:]
