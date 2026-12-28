"""
Tests de la signature "voix-v1" (contrat bob-callboxai-openapi-v1.yaml).
"""
import time

from app.core.bob_signature import build_voix_headers, compute_voix_signature, verify_voix_signature


def test_round_trip_valid_signature():
    secret = "un-secret-partage-de-test"
    body = b'{"agence_id": "abc"}'
    headers = build_voix_headers(secret, body)

    valid, reason = verify_voix_signature(
        secret, headers["X-Voix-Version"], headers["X-Voix-Horodatage"], headers["X-Voix-Signature"], body
    )
    assert valid is True
    assert reason is None


def test_signature_format_has_sha256_prefix():
    sig = compute_voix_signature("secret", "1234567890", b"")
    assert sig.startswith("sha256=")
    assert len(sig) == len("sha256=") + 64


def test_wrong_secret_is_rejected():
    body = b"{}"
    headers = build_voix_headers("bon-secret", body)
    valid, reason = verify_voix_signature(
        "mauvais-secret", headers["X-Voix-Version"], headers["X-Voix-Horodatage"], headers["X-Voix-Signature"], body
    )
    assert valid is False


def test_tampered_body_is_rejected():
    secret = "secret"
    headers = build_voix_headers(secret, b'{"a": 1}')
    valid, reason = verify_voix_signature(
        secret, headers["X-Voix-Version"], headers["X-Voix-Horodatage"], headers["X-Voix-Signature"], b'{"a": 2}'
    )
    assert valid is False


def test_timestamp_too_old_is_rejected():
    secret = "secret"
    old_timestamp = str(int(time.time()) - 6 * 60)  # 6 minutes, au-delà de la tolérance de 5
    sig = compute_voix_signature(secret, old_timestamp, b"")
    valid, reason = verify_voix_signature(secret, "1", old_timestamp, sig, b"")
    assert valid is False
    assert "tolérance" in reason.lower()


def test_timestamp_within_tolerance_is_accepted():
    secret = "secret"
    timestamp = str(int(time.time()) - 4 * 60)  # 4 minutes, dans la tolérance
    sig = compute_voix_signature(secret, timestamp, b"")
    valid, reason = verify_voix_signature(secret, "1", timestamp, sig, b"")
    assert valid is True


def test_missing_version_header_is_rejected():
    valid, reason = verify_voix_signature("secret", None, "123", "sha256=abc", b"")
    assert valid is False


def test_wrong_version_is_rejected():
    valid, reason = verify_voix_signature("secret", "2", "123", "sha256=" + "0" * 64, b"")
    assert valid is False


def test_malformed_signature_header_is_rejected():
    valid, reason = verify_voix_signature("secret", "1", str(int(time.time())), "not-a-valid-signature", b"")
    assert valid is False


def test_empty_body_matches_get_request_convention():
    """Corps vide pour une requête GET (section du contrat) — doit fonctionner normalement."""
    secret = "secret"
    headers = build_voix_headers(secret, b"")
    valid, reason = verify_voix_signature(
        secret, headers["X-Voix-Version"], headers["X-Voix-Horodatage"], headers["X-Voix-Signature"], b""
    )
    assert valid is True
