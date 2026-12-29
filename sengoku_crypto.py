import base64
import hashlib
import json

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def _sha(s):
    return hashlib.sha256(s.encode()).digest()


def _swap(s):
    h = len(s) // 2
    return s[h:] + s[:h]


def _cipher(key_seed, iv_seed):
    return Cipher(algorithms.AES(_sha(_swap(key_seed))), modes.CBC(_sha(iv_seed)[:16]))


def _encrypt(data, cipher):
    p = padding.PKCS7(128).padder()
    e = cipher.encryptor()
    return e.update(p.update(data) + p.finalize()) + e.finalize()


def _decrypt(data, cipher):
    d = cipher.decryptor()
    u = padding.PKCS7(128).unpadder()
    return u.update(d.update(data) + d.finalize()) + u.finalize()


def _outer(prefix):
    b64 = base64.b64encode(prefix.encode()).decode()
    return _cipher(b64[0::2], b64[1::2])


def _to_json(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def decode_request(body):
    """Devuelve (prefijo, datos comunes, cuerpo)."""
    raw = base64.b64decode(body)
    prefix = raw[:24].decode()
    outer = json.loads(_decrypt(raw[24:], _outer(prefix)))
    device = outer["c"]["deviceId"]
    inner = _decrypt(base64.b64decode(outer["d"]), _cipher(device, device))
    return prefix, outer["c"], json.loads(inner)


def encode_response(prefix, device_id, data, common):
    inner = _encrypt(_to_json(data), _cipher(device_id, device_id))
    outer = {"c": common, "d": base64.b64encode(inner).decode()}
    enc = _encrypt(_to_json(outer), _outer(prefix))
    return base64.b64encode(prefix.encode() + enc).decode()
