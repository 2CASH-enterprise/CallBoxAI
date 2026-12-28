"""
Vérification de signature X-Retell-Signature sur /webhooks/retell (fin
d'appel), ajoutée le 28/12/2026 suite au signalement de Bob : le TODO
historique ("vérifier avant production") est désormais en place, avec la
même logique que sur /bob/tools/* (voir app.core.retell_signature).

Tous les autres fichiers de tests passent par la neutralisation de
tests/conftest.py (la signature n'était pas vérifiée avant ce correctif, et
re-signer ~45 appels existants n'aurait rien ajouté) — celui-ci retire
spécifiquement cette neutralisation pour vérifier l'application réelle.
"""
import hashlib
import hmac
import json
import time

from app.api.routes.webhooks import verify_retell_webhook_request
from app.core.config import settings
from app.main import app

TEST_RETELL_KEY = "retell-cle-de-test-webhook"


def _signature(body: bytes) -> str:
    timestamp_ms = str(int(time.time() * 1000))
    digest = hmac.new(TEST_RETELL_KEY.encode(), body + timestamp_ms.encode(), hashlib.sha256).hexdigest()
    return f"v={timestamp_ms},d={digest}"


def _unsigned_client(client):
    # Retire la neutralisation posée par la fixture `client` de conftest.py,
    # pour ce test précis seulement — la signature doit vraiment s'appliquer.
    app.dependency_overrides.pop(verify_retell_webhook_request, None)
    return client


def test_webhook_rejects_missing_signature(client):
    _unsigned_client(client)
    previous = settings.retell_api_key
    settings.retell_api_key = TEST_RETELL_KEY
    try:
        response = client.post("/webhooks/retell", json={"event": "call_started", "call": {"call_id": "x"}})
        assert response.status_code == 401
    finally:
        settings.retell_api_key = previous


def test_webhook_rejects_wrong_signature(client):
    _unsigned_client(client)
    previous = settings.retell_api_key
    settings.retell_api_key = TEST_RETELL_KEY
    try:
        body = {"event": "call_started", "call": {"call_id": "x"}}
        response = client.post(
            "/webhooks/retell",
            content=json.dumps(body),
            headers={"Content-Type": "application/json", "X-Retell-Signature": "v=123,d=0" * 32},
        )
        assert response.status_code == 401
    finally:
        settings.retell_api_key = previous


def test_webhook_accepts_valid_signature(client):
    _unsigned_client(client)
    previous = settings.retell_api_key
    settings.retell_api_key = TEST_RETELL_KEY
    try:
        body = {"event": "call_started", "call": {"call_id": "call-signe-ok"}}
        raw = json.dumps(body).encode()
        response = client.post(
            "/webhooks/retell",
            content=raw,
            headers={"Content-Type": "application/json", "X-Retell-Signature": _signature(raw)},
        )
        # call_started pour un agent inconnu est un no-op métier légitime
        # (voir _get_or_create_call) — ce qui compte ici, c'est que la
        # signature n'a PAS été rejetée (pas de 401).
        assert response.status_code == 200
        assert response.json()["status"] == "ignored"
    finally:
        settings.retell_api_key = previous
