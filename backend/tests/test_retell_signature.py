"""
Tests de app.core.retell_signature (vérification X-Retell-Signature), le
format documenté par Retell : v={timestamp_ms},d={hmac_sha256(corps+timestamp)}.
"""
import hashlib
import hmac
import time

from app.core.retell_signature import verify_retell_signature

SECRET = "ma-cle-retell-de-test"


def _sign(body: bytes, timestamp_ms: int, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode(), body + str(timestamp_ms).encode(), hashlib.sha256).hexdigest()
    return f"v={timestamp_ms},d={digest}"


def test_valid_signature_round_trips():
    body = b'{"hello": "world"}'
    now_ms = int(time.time() * 1000)
    header = _sign(body, now_ms)
    valid, reason = verify_retell_signature(body, SECRET, header, now_ms=now_ms)
    assert valid is True
    assert reason is None


def test_wrong_secret_is_rejected():
    body = b'{"hello": "world"}'
    now_ms = int(time.time() * 1000)
    header = _sign(body, now_ms, secret="autre-cle")
    valid, reason = verify_retell_signature(body, SECRET, header, now_ms=now_ms)
    assert valid is False


def test_tampered_body_is_rejected():
    now_ms = int(time.time() * 1000)
    header = _sign(b'{"hello": "world"}', now_ms)
    valid, reason = verify_retell_signature(b'{"hello": "WORLD"}', SECRET, header, now_ms=now_ms)
    assert valid is False


def test_missing_header_is_rejected():
    valid, reason = verify_retell_signature(b"{}", SECRET, None)
    assert valid is False
    assert "manquant" in reason


def test_missing_api_key_is_rejected():
    valid, reason = verify_retell_signature(b"{}", "", "v=1,d=" + "0" * 64)
    assert valid is False
    assert "non configurée" in reason


def test_malformed_header_is_rejected():
    valid, reason = verify_retell_signature(b"{}", SECRET, "not-the-right-format")
    assert valid is False


def test_timestamp_too_old_is_rejected():
    body = b'{"a": 1}'
    old_ms = int(time.time() * 1000) - 10 * 60 * 1000  # 10 minutes dans le passé
    header = _sign(body, old_ms)
    valid, reason = verify_retell_signature(body, SECRET, header, now_ms=int(time.time() * 1000))
    assert valid is False
    assert "tolérance" in reason


def test_timestamp_within_tolerance_is_accepted():
    body = b'{"a": 1}'
    now_ms = int(time.time() * 1000)
    recent_ms = now_ms - 2 * 60 * 1000  # 2 minutes, sous la tolérance de 5
    header = _sign(body, recent_ms)
    valid, _ = verify_retell_signature(body, SECRET, header, now_ms=now_ms)
    assert valid is True
