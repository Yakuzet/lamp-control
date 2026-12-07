import asyncio
import os

from cryptography.hazmat.primitives.asymmetric import ec

from .config import MeshConfig, Node
from .crypto import aes_cmac, ccm_encrypt, k1, s1
from .proxy import TYPE_PROVISIONING, ProxyConnection

ERRORS = {
    1: "Invalid PDU", 2: "Invalid format", 3: "Unexpected PDU", 4: "Confirmation failed",
    5: "Out of resources", 6: "Decryption failed", 7: "Unexpected error", 8: "Cannot assign addresses",
    9: "Invalid data",
}


class ProvisioningError(Exception):
    pass


async def provision(conn: ProxyConnection, cfg: MeshConfig, mac: str, uuid: str,
                    attention_s: int = 5, log=print) -> Node:
    q: asyncio.Queue = asyncio.Queue()
    conn.handler = lambda t, p: q.put_nowait(p) if t == TYPE_PROVISIONING and p else None

    async def send(pdu_type: int, params: bytes) -> None:
        await conn.send(TYPE_PROVISIONING, bytes([pdu_type]) + params)

    async def recv(expected: int, timeout: float = 30) -> bytes:
        try:
            p = await asyncio.wait_for(q.get(), timeout)
        except asyncio.TimeoutError as err:
            raise ProvisioningError(f"The bulb did not respond (expected PDU 0x{expected:02x}).") from err
        if p[0] == 0x09:
            code = p[1] if len(p) > 1 else 0
            raise ProvisioningError(f"The bulb rejected provisioning: {ERRORS.get(code, code)}")
        if p[0] != expected:
            raise ProvisioningError(f"Unexpected PDU 0x{p[0]:02x} (expected 0x{expected:02x}).")
        return p[1:]

    invite = bytes([attention_s])
    await send(0x00, invite)
    caps = await recv(0x01)
    num_el = caps[0]
    algorithms = int.from_bytes(caps[1:3], "big")
    pubkey_type, static_oob = caps[3], caps[4]
    log(f"   Bulb capabilities: {num_el} element(s), algorithms=0x{algorithms:04x}, "
        f"OOB public key={pubkey_type}, static OOB={static_oob}, "
        f"output OOB size={caps[5]}, input OOB size={caps[8]}")
    if not algorithms & 1:
        raise ProvisioningError("The bulb does not support the FIPS P-256/CMAC algorithm.")
    if pubkey_type & 1:
        log("   Note: the bulb supports an OOB public key; continuing without OOB unless it is mandatory.")

    start = bytes([0x00, 0x00, 0x00, 0x00, 0x00])
    await send(0x02, start)

    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    my_pub = nums.x.to_bytes(32, "big") + nums.y.to_bytes(32, "big")
    await send(0x03, my_pub)
    dev_pub = await recv(0x03)
    try:
        peer = ec.EllipticCurvePublicNumbers(int.from_bytes(dev_pub[:32], "big"),
                                             int.from_bytes(dev_pub[32:64], "big"),
                                             ec.SECP256R1()).public_key()
    except ValueError as err:
        raise ProvisioningError("The bulb's public key is invalid.") from err
    secret = priv.exchange(ec.ECDH(), peer)

    conf_salt = s1(invite + caps + start + my_pub + dev_pub)
    conf_key = k1(secret, conf_salt, b"prck")
    auth = bytes(16)
    rand_p = os.urandom(16)
    await send(0x05, aes_cmac(conf_key, rand_p + auth))
    conf_d = await recv(0x05)
    await send(0x06, rand_p)
    rand_d = await recv(0x06)
    if aes_cmac(conf_key, rand_d + auth) != conf_d:
        raise ProvisioningError("The bulb's confirmation value did not match.")

    prov_salt = s1(conf_salt + rand_p + rand_d)
    session_key = k1(secret, prov_salt, b"prsk")
    session_nonce = k1(secret, prov_salt, b"prsn")[3:]
    device_key = k1(secret, prov_salt, b"prdk")
    unicast = cfg.next_address
    data = (cfg.net_key + cfg.net_key_index.to_bytes(2, "big") + b"\x00"
            + cfg.iv_index.to_bytes(4, "big") + unicast.to_bytes(2, "big"))
    await send(0x07, ccm_encrypt(session_key, session_nonce, data, 8))
    await recv(0x08)

    cfg.allocate_address(num_el)
    node = Node(name="LEDVANCE", mac=mac, uuid=uuid, unicast=unicast,
                device_key=device_key, num_elements=num_el)
    cfg.nodes.append(node)
    cfg.save()
    return node
