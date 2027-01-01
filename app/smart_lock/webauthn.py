"""Pure-Python WebAuthn Passkey (ES256 / RS256) verification using cryptography.

Clean-room implementation with zero third-party WebAuthn/CBOR dependencies:
- Minimal bounded RFC 8949 CBOR decoder (major types 0, 1, 2, 3, 4, 5, 7)
- AuthenticatorData parser (rpIdHash, UP/UV/AT flags, signCount, attestedCredentialData)
- COSE public key conversion for ES256 (P-256 / alg=-7) and RS256 (alg=-257)
- Registration & assertion verification with mandatory UP=1, UV=1, and monotonic signCount
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from app.smart_lock.models import SmartLockError

COSE_ALG_ES256 = -7
COSE_ALG_RS256 = -257
COSE_KTY_EC2 = 2
COSE_KTY_RSA = 3
COSE_CRV_P256 = 1

MAX_CBOR_DEPTH = 16
MAX_CBOR_ITEMS = 256
MAX_CBOR_BYTES = 65536
MAX_CRED_ID_BYTES = 1024


class WebAuthnError(SmartLockError):
    """WebAuthn protocol or cryptographic verification error."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "WEBAUTHN_ERROR",
        status_code: int = 400,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


def b64url_encode(data: bytes) -> str:
    """Encode raw bytes to unpadded URL-safe Base64."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise WebAuthnError("待编码数据必须为字节串", code="WEBAUTHN_INVALID_ENCODING")
    return base64.urlsafe_b64encode(bytes(data)).rstrip(b"=").decode("ascii")


def b64url_decode(val: str) -> bytes:
    """Strictly decode URL-safe Base64 (with or without trailing '=' padding)."""
    if not isinstance(val, str):
        raise WebAuthnError("Base64URL 字段格式无效", code="WEBAUTHN_INVALID_ENCODING")
    s = val.strip()
    if not s or len(s) > MAX_CBOR_BYTES * 2:
        raise WebAuthnError("Base64URL 长度无效", code="WEBAUTHN_INVALID_ENCODING")
    pad = "=" * (-len(s) % 4)
    try:
        return base64.urlsafe_b64decode(s + pad)
    except (ValueError, TypeError) as exc:
        raise WebAuthnError("Base64URL 解码失败", code="WEBAUTHN_INVALID_ENCODING") from exc


def _read_uint(buf: memoryview, offset: int, ai: int) -> tuple[int, int]:
    if ai < 24:
        return ai, offset
    if ai == 24:
        if offset + 1 > len(buf):
            raise WebAuthnError("CBOR 整数截断", code="WEBAUTHN_INVALID_CBOR")
        return buf[offset], offset + 1
    if ai == 25:
        if offset + 2 > len(buf):
            raise WebAuthnError("CBOR 整数截断", code="WEBAUTHN_INVALID_CBOR")
        return int.from_bytes(buf[offset : offset + 2], "big"), offset + 2
    if ai == 26:
        if offset + 4 > len(buf):
            raise WebAuthnError("CBOR 整数截断", code="WEBAUTHN_INVALID_CBOR")
        return int.from_bytes(buf[offset : offset + 4], "big"), offset + 4
    if ai == 27:
        if offset + 8 > len(buf):
            raise WebAuthnError("CBOR 整数截断", code="WEBAUTHN_INVALID_CBOR")
        return int.from_bytes(buf[offset : offset + 8], "big"), offset + 8
    raise WebAuthnError("不支持的 CBOR 附加信息编码", code="WEBAUTHN_INVALID_CBOR")


def _cbor_decode_from(
    buf: memoryview,
    offset: int,
    *,
    depth: int,
    max_depth: int,
    budget: list[int],
    max_bytes: int,
) -> tuple[Any, int]:
    if depth > max_depth:
        raise WebAuthnError("CBOR 嵌套层级超限", code="WEBAUTHN_CBOR_DEPTH_LIMIT")
    if budget[0] <= 0:
        raise WebAuthnError("CBOR 元素数量超限", code="WEBAUTHN_CBOR_ITEM_LIMIT")
    budget[0] -= 1

    if offset >= len(buf):
        raise WebAuthnError("CBOR 数据意外结束", code="WEBAUTHN_INVALID_CBOR")

    initial = buf[offset]
    major = initial >> 5
    ai = initial & 0x1F
    offset += 1

    if major == 0:
        return _read_uint(buf, offset, ai)

    if major == 1:
        val, next_off = _read_uint(buf, offset, ai)
        return -1 - val, next_off

    if major == 2:
        length, next_off = _read_uint(buf, offset, ai)
        if length > max_bytes or next_off + length > len(buf):
            raise WebAuthnError("CBOR 字节串长度无效", code="WEBAUTHN_INVALID_CBOR")
        return bytes(buf[next_off : next_off + length]), next_off + length

    if major == 3:
        length, next_off = _read_uint(buf, offset, ai)
        if length > max_bytes or next_off + length > len(buf):
            raise WebAuthnError("CBOR 字符串长度无效", code="WEBAUTHN_INVALID_CBOR")
        try:
            text = bytes(buf[next_off : next_off + length]).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WebAuthnError("CBOR UTF-8 解码失败", code="WEBAUTHN_INVALID_CBOR") from exc
        return text, next_off + length

    if major == 4:
        count, next_off = _read_uint(buf, offset, ai)
        if count > budget[0]:
            raise WebAuthnError("CBOR 数组元素数量超限", code="WEBAUTHN_CBOR_ITEM_LIMIT")
        items: list[Any] = []
        for _ in range(count):
            item, next_off = _cbor_decode_from(
                buf,
                next_off,
                depth=depth + 1,
                max_depth=max_depth,
                budget=budget,
                max_bytes=max_bytes,
            )
            items.append(item)
        return items, next_off

    if major == 5:
        count, next_off = _read_uint(buf, offset, ai)
        if count * 2 > budget[0]:
            raise WebAuthnError("CBOR 映射元素数量超限", code="WEBAUTHN_CBOR_ITEM_LIMIT")
        mapping: dict[Any, Any] = {}
        for _ in range(count):
            k, next_off = _cbor_decode_from(
                buf,
                next_off,
                depth=depth + 1,
                max_depth=max_depth,
                budget=budget,
                max_bytes=max_bytes,
            )
            if not isinstance(k, (int, str, bytes)):
                raise WebAuthnError("CBOR 映射键类型非法", code="WEBAUTHN_INVALID_CBOR")
            v, next_off = _cbor_decode_from(
                buf,
                next_off,
                depth=depth + 1,
                max_depth=max_depth,
                budget=budget,
                max_bytes=max_bytes,
            )
            mapping[k] = v
        return mapping, next_off

    if major == 7:
        if ai == 20:
            return False, offset
        if ai == 21:
            return True, offset
        if ai in (22, 23):
            return None, offset
        raise WebAuthnError(f"不支持的 CBOR 简单类型: {ai}", code="WEBAUTHN_INVALID_CBOR")

    raise WebAuthnError(f"不支持的 CBOR 主类型: {major}", code="WEBAUTHN_INVALID_CBOR")


def cbor_decode(
    data: bytes,
    *,
    max_depth: int = MAX_CBOR_DEPTH,
    max_items: int = MAX_CBOR_ITEMS,
    max_bytes: int = MAX_CBOR_BYTES,
) -> Any:
    """Decode a single bounded RFC 8949 CBOR item with zero trailing bytes allowed."""
    if not isinstance(data, (bytes, bytearray, memoryview)) or not data:
        raise WebAuthnError("CBOR 输入不能为空", code="WEBAUTHN_INVALID_CBOR")
    if len(data) > max_bytes:
        raise WebAuthnError("CBOR 数据大小超限", code="WEBAUTHN_INVALID_CBOR")
    buf = memoryview(data)
    budget = [max(1, int(max_items))]
    val, next_off = _cbor_decode_from(
        buf,
        0,
        depth=0,
        max_depth=max(1, int(max_depth)),
        budget=budget,
        max_bytes=max_bytes,
    )
    if next_off != len(buf):
        raise WebAuthnError("CBOR 数据包含多余尾部字节", code="WEBAUTHN_INVALID_CBOR")
    return val


def parse_authenticator_data(auth_data: bytes) -> dict[str, Any]:
    """Parse WebAuthn authenticatorData bytes (rpIdHash, flags, signCount, optional attestedCredentialData)."""
    if not isinstance(auth_data, (bytes, bytearray, memoryview)):
        raise WebAuthnError("authenticatorData 格式无效", code="WEBAUTHN_INVALID_AUTH_DATA")
    raw = bytes(auth_data)
    if len(raw) < 37 or len(raw) > MAX_CBOR_BYTES:
        raise WebAuthnError("authenticatorData 长度无效", code="WEBAUTHN_INVALID_AUTH_DATA")

    rp_id_hash = raw[0:32]
    flags = raw[32]
    sign_count = int.from_bytes(raw[33:37], "big")

    up = bool(flags & 0x01)
    uv = bool(flags & 0x04)
    be = bool(flags & 0x08)
    bs = bool(flags & 0x10)
    at = bool(flags & 0x40)
    ed = bool(flags & 0x80)

    parsed: dict[str, Any] = {
        "rp_id_hash": rp_id_hash,
        "flags": flags,
        "up": up,
        "uv": uv,
        "be": be,
        "bs": bs,
        "at": at,
        "ed": ed,
        "sign_count": sign_count,
    }

    offset = 37
    if at:
        if len(raw) < offset + 18:
            raise WebAuthnError("attestedCredentialData 长度不足", code="WEBAUTHN_INVALID_AUTH_DATA")
        aaguid = raw[offset : offset + 16]
        offset += 16
        cred_id_len = int.from_bytes(raw[offset : offset + 2], "big")
        offset += 2
        if cred_id_len < 1 or cred_id_len > MAX_CRED_ID_BYTES or len(raw) < offset + cred_id_len:
            raise WebAuthnError("credentialId 长度无效", code="WEBAUTHN_INVALID_AUTH_DATA")
        cred_id = raw[offset : offset + cred_id_len]
        offset += cred_id_len
        if offset >= len(raw):
            raise WebAuthnError("缺少 COSE 公钥数据", code="WEBAUTHN_INVALID_AUTH_DATA")

        budget = [MAX_CBOR_ITEMS]
        cose_key, next_off = _cbor_decode_from(
            memoryview(raw),
            offset,
            depth=0,
            max_depth=MAX_CBOR_DEPTH,
            budget=budget,
            max_bytes=MAX_CBOR_BYTES,
        )
        if not isinstance(cose_key, dict):
            raise WebAuthnError("COSE 公钥必须为 CBOR 映射", code="WEBAUTHN_INVALID_COSE_KEY")
        offset = next_off

        parsed["aaguid"] = aaguid
        parsed["credential_id"] = cred_id
        parsed["cose_key"] = cose_key

    if not ed and offset != len(raw):
        raise WebAuthnError("authenticatorData 包含未声明的尾部字节", code="WEBAUTHN_INVALID_AUTH_DATA")

    return parsed


def _cose_get(cose: dict[Any, Any], key: int) -> Any:
    if key in cose:
        return cose[key]
    skey = str(key)
    if skey in cose:
        return cose[skey]
    return None


def _as_bytes(val: Any, label: str) -> bytes:
    if isinstance(val, (bytes, bytearray)):
        return bytes(val)
    if isinstance(val, str):
        return b64url_decode(val)
    raise WebAuthnError(f"COSE 字段 {label} 格式无效", code="WEBAUTHN_INVALID_COSE_KEY")


def cose_key_to_public_key(cose: dict[Any, Any]) -> ec.EllipticCurvePublicKey | rsa.RSAPublicKey:
    """Convert a COSE public key map (ES256 or RS256) into a cryptography public key object."""
    if not isinstance(cose, dict):
        raise WebAuthnError("COSE 公钥格式无效", code="WEBAUTHN_INVALID_COSE_KEY")

    kty = _cose_get(cose, 1)
    alg = _cose_get(cose, 3)

    if kty == COSE_KTY_EC2 and alg == COSE_ALG_ES256:
        crv = _cose_get(cose, -1)
        if crv != COSE_CRV_P256:
            raise WebAuthnError("仅支持 P-256 椭圆曲线公钥", code="WEBAUTHN_UNSUPPORTED_ALG")
        x_bytes = _as_bytes(_cose_get(cose, -2), "x")
        y_bytes = _as_bytes(_cose_get(cose, -3), "y")
        if len(x_bytes) != 32 or len(y_bytes) != 32:
            raise WebAuthnError("P-256 公钥坐标长度必须为 32 字节", code="WEBAUTHN_INVALID_COSE_KEY")
        try:
            nums = ec.EllipticCurvePublicNumbers(
                int.from_bytes(x_bytes, "big"),
                int.from_bytes(y_bytes, "big"),
                ec.SECP256R1(),
            )
            return nums.public_key()
        except ValueError as exc:
            raise WebAuthnError("无效的 P-256 椭圆曲线点", code="WEBAUTHN_INVALID_COSE_KEY") from exc

    if kty == COSE_KTY_RSA and alg == COSE_ALG_RS256:
        n_bytes = _as_bytes(_cose_get(cose, -1), "n")
        e_bytes = _as_bytes(_cose_get(cose, -2), "e")
        n_int = int.from_bytes(n_bytes, "big")
        e_int = int.from_bytes(e_bytes, "big")
        if n_int.bit_length() < 2048 or e_int < 3 or (e_int % 2 == 0):
            raise WebAuthnError("RSA 公钥参数不满足安全强度要求", code="WEBAUTHN_INVALID_COSE_KEY")
        try:
            return rsa.RSAPublicNumbers(e_int, n_int).public_key()
        except ValueError as exc:
            raise WebAuthnError("无效的 RSA 公钥参数", code="WEBAUTHN_INVALID_COSE_KEY") from exc

    raise WebAuthnError("不支持的 Passkey 公钥算法（仅支持 ES256/RS256）", code="WEBAUTHN_UNSUPPORTED_ALG")


def public_key_to_cose_json(cose: dict[Any, Any]) -> str:
    """Validate and serialize a COSE public key map to canonical JSON string."""
    cose_key_to_public_key(cose)

    kty = int(_cose_get(cose, 1))
    alg = int(_cose_get(cose, 3))
    if kty == COSE_KTY_EC2 and alg == COSE_ALG_ES256:
        payload = {
            "1": COSE_KTY_EC2,
            "3": COSE_ALG_ES256,
            "-1": COSE_CRV_P256,
            "-2": b64url_encode(_as_bytes(_cose_get(cose, -2), "x")),
            "-3": b64url_encode(_as_bytes(_cose_get(cose, -3), "y")),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    if kty == COSE_KTY_RSA and alg == COSE_ALG_RS256:
        payload = {
            "1": COSE_KTY_RSA,
            "3": COSE_ALG_RS256,
            "-1": b64url_encode(_as_bytes(_cose_get(cose, -1), "n")),
            "-2": b64url_encode(_as_bytes(_cose_get(cose, -2), "e")),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    raise WebAuthnError("不支持的 COSE 公钥类型", code="WEBAUTHN_UNSUPPORTED_ALG")


def _parse_client_data(
    client_data_json_b64url: str,
    *,
    expected_type: str,
    expected_challenge: str,
    expected_origin: str,
) -> bytes:
    raw_bytes = b64url_decode(client_data_json_b64url)
    try:
        client_data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise WebAuthnError("clientDataJSON 解析失败", code="WEBAUTHN_INVALID_CLIENT_DATA") from exc

    if not isinstance(client_data, dict):
        raise WebAuthnError("clientDataJSON 必须为 JSON 对象", code="WEBAUTHN_INVALID_CLIENT_DATA")

    if client_data.get("type") != expected_type:
        raise WebAuthnError("clientDataJSON 类型不匹配", code="WEBAUTHN_INVALID_TYPE")

    supplied_challenge = str(client_data.get("challenge") or "")
    if not supplied_challenge or not hmac.compare_digest(supplied_challenge, expected_challenge):
        raise WebAuthnError("WebAuthn 挑战值不匹配", code="WEBAUTHN_CHALLENGE_MISMATCH", status_code=401)

    supplied_origin = str(client_data.get("origin") or "").rstrip("/")
    target_origin = str(expected_origin or "").rstrip("/")
    if not supplied_origin or not target_origin or not hmac.compare_digest(supplied_origin, target_origin):
        raise WebAuthnError("WebAuthn Origin 不匹配", code="WEBAUTHN_ORIGIN_MISMATCH", status_code=401)

    if client_data.get("crossOrigin") is True:
        raise WebAuthnError("禁止跨站 iframe 调用 WebAuthn", code="WEBAUTHN_CROSS_ORIGIN_FORBIDDEN", status_code=403)

    return raw_bytes


def verify_registration(
    challenge_b64url: str,
    expected_origin: str,
    expected_rp_id: str,
    client_data_json_b64url: str,
    attestation_object_b64url: str,
) -> dict[str, Any]:
    """Verify WebAuthn registration response (UP=1, UV=1, exact challenge/origin/rpId)."""
    _parse_client_data(
        client_data_json_b64url,
        expected_type="webauthn.create",
        expected_challenge=challenge_b64url,
        expected_origin=expected_origin,
    )

    attestation_raw = b64url_decode(attestation_object_b64url)
    attestation = cbor_decode(attestation_raw)
    if not isinstance(attestation, dict) or not isinstance(attestation.get("authData"), (bytes, bytearray)):
        raise WebAuthnError("attestationObject 缺少有效 authData", code="WEBAUTHN_INVALID_ATTESTATION")

    parsed = parse_authenticator_data(bytes(attestation["authData"]))
    expected_rp_hash = hashlib.sha256(expected_rp_id.encode("utf-8")).digest()
    if not hmac.compare_digest(parsed["rp_id_hash"], expected_rp_hash):
        raise WebAuthnError("WebAuthn RP ID 哈希不匹配", code="WEBAUTHN_RP_ID_MISMATCH", status_code=401)

    if not parsed["up"]:
        raise WebAuthnError("未检测到用户操作确认（UP=0）", code="WEBAUTHN_UP_REQUIRED", status_code=401)
    if not parsed["uv"]:
        raise WebAuthnError("必须完成生物识别或设备解锁验证（UV=0）", code="WEBAUTHN_UV_REQUIRED", status_code=401)
    if not parsed["at"] or "credential_id" not in parsed or "cose_key" not in parsed:
        raise WebAuthnError("注册响应缺少凭据公钥数据（AT=0）", code="WEBAUTHN_MISSING_CREDENTIAL")

    cose_key = parsed["cose_key"]
    pk_json = public_key_to_cose_json(cose_key)
    alg = int(_cose_get(cose_key, 3))

    return {
        "credential_id": b64url_encode(parsed["credential_id"]),
        "public_key_json": pk_json,
        "alg": alg,
        "sign_count": int(parsed["sign_count"]),
        "aaguid": parsed["aaguid"].hex(),
    }


def verify_assertion(
    challenge_b64url: str,
    expected_origin: str,
    expected_rp_id: str,
    stored_public_key_json: str,
    stored_sign_count: int,
    client_data_json_b64url: str,
    authenticator_data_b64url: str,
    signature_b64url: str,
) -> int:
    """Verify WebAuthn assertion signature (UP=1, UV=1, monotonic signCount) and return new sign_count."""
    client_data_bytes = _parse_client_data(
        client_data_json_b64url,
        expected_type="webauthn.get",
        expected_challenge=challenge_b64url,
        expected_origin=expected_origin,
    )

    auth_data_bytes = b64url_decode(authenticator_data_b64url)
    parsed = parse_authenticator_data(auth_data_bytes)

    expected_rp_hash = hashlib.sha256(expected_rp_id.encode("utf-8")).digest()
    if not hmac.compare_digest(parsed["rp_id_hash"], expected_rp_hash):
        raise WebAuthnError("WebAuthn RP ID 哈希不匹配", code="WEBAUTHN_RP_ID_MISMATCH", status_code=401)

    if not parsed["up"]:
        raise WebAuthnError("未检测到用户操作确认（UP=0）", code="WEBAUTHN_UP_REQUIRED", status_code=401)
    if not parsed["uv"]:
        raise WebAuthnError("必须完成生物识别或设备解锁验证（UV=0）", code="WEBAUTHN_UV_REQUIRED", status_code=401)

    try:
        cose_map = json.loads(stored_public_key_json)
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise WebAuthnError("已存储的 Passkey 公钥损坏", code="WEBAUTHN_INVALID_COSE_KEY", status_code=500) from exc

    pub_key = cose_key_to_public_key(cose_map)
    alg = int(_cose_get(cose_map, 3))
    signature = b64url_decode(signature_b64url)
    signed_payload = auth_data_bytes + hashlib.sha256(client_data_bytes).digest()

    try:
        if alg == COSE_ALG_ES256 and isinstance(pub_key, ec.EllipticCurvePublicKey):
            pub_key.verify(signature, signed_payload, ec.ECDSA(hashes.SHA256()))
        elif alg == COSE_ALG_RS256 and isinstance(pub_key, rsa.RSAPublicKey):
            pub_key.verify(signature, signed_payload, padding.PKCS1v15(), hashes.SHA256())
        else:
            raise WebAuthnError("不支持的签名算法", code="WEBAUTHN_UNSUPPORTED_ALG", status_code=400)
    except InvalidSignature as exc:
        raise WebAuthnError("Passkey 签名校验失败", code="WEBAUTHN_SIGNATURE_INVALID", status_code=401) from exc

    old_count = int(stored_sign_count or 0)
    new_count = int(parsed["sign_count"])
    if (old_count > 0 or new_count > 0) and new_count <= old_count:
        raise WebAuthnError(
            "检测到 Passkey 签名计数器未递增（疑似重放或凭据异常）",
            code="WEBAUTHN_SIGN_COUNT_REPLAY",
            status_code=401,
        )

    return new_count
