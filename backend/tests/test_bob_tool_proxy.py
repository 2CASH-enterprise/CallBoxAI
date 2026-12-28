"""
Tests du pont d'outils Bob (appelé par Retell pendant l'appel) : relaie vers
"Chez Bob" en signant, avec repli neutre en cas d'échec/timeout. Depuis le
28/12/2026 (signalé par Bob, point 4), ces endpoints exigent une signature
Retell valide (X-Retell-Signature) — voir app.core.retell_signature.
"""
import json
import time
import uuid

import httpx
import pytest

from app.core.config import settings
from app.core.retell_signature import verify_retell_signature  # noqa: F401 (sanity import)
import hashlib
import hmac

TEST_SECRET = "secret-de-test"
TEST_RETELL_KEY = "retell-cle-de-test"


@pytest.fixture(autouse=True)
def _bob_secret():
    previous_bob = settings.bob_callbox_secret
    previous_retell = settings.retell_api_key
    settings.bob_callbox_secret = TEST_SECRET
    settings.retell_api_key = TEST_RETELL_KEY
    yield
    settings.bob_callbox_secret = previous_bob
    settings.retell_api_key = previous_retell


def _retell_signature(body: dict) -> dict:
    raw = json.dumps(body).encode()
    timestamp_ms = str(int(time.time() * 1000))
    digest = hmac.new(TEST_RETELL_KEY.encode(), raw + timestamp_ms.encode(), hashlib.sha256).hexdigest()
    return {"X-Retell-Signature": f"v={timestamp_ms},d={digest}"}


def _post(client, url, body):
    return client.post(url, json=body, headers=_retell_signature(body))


class _FakeResponse:
    def __init__(self, json_data, status_code=200):
        self._json = json_data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("erreur", request=None, response=self)

    def json(self):
        return self._json


def test_tool_proxy_rejects_missing_signature(client):
    response = client.post(
        f"/bob/tools/rechercher_biens?agence_id={uuid.uuid4()}",
        json={"call": {"call_id": "call-1"}, "args": {}},
    )
    assert response.status_code == 401


def test_tool_proxy_rejects_wrong_signature(client):
    body = {"call": {"call_id": "call-1"}, "args": {}}
    response = client.post(
        f"/bob/tools/rechercher_biens?agence_id={uuid.uuid4()}",
        json=body,
        headers={"X-Retell-Signature": "v=1,d=" + "0" * 64},
    )
    assert response.status_code == 401


def test_tool_proxy_forwards_call_and_args(client, monkeypatch):
    captured = {}

    def fake_post(url, content, headers, timeout):
        captured["url"] = url
        captured["headers"] = headers
        import json as _json

        captured["body"] = _json.loads(content)
        return _FakeResponse({"ok": True, "a_dire": "Voici 2 biens.", "donnees": {"biens": []}, "erreur": None})

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    agence_id = str(uuid.uuid4())
    response = _post(
        client,
        f"/bob/tools/rechercher_biens?agence_id={agence_id}",
        {"call": {"call_id": "call-123", "from_number": "+33612345678"}, "args": {"transaction": "LOCATION"}},
    )
    assert response.status_code == 200
    assert response.json()["a_dire"] == "Voici 2 biens."
    assert captured["url"] == f"{settings.bob_api_base_url}/voix/outils/rechercher_biens"
    assert captured["body"]["agence_id"] == agence_id
    assert captured["body"]["appel_id"] == "call-123"
    assert captured["body"]["appelant"] == "+33612345678"
    assert captured["body"]["arguments"] == {"transaction": "LOCATION"}
    assert captured["headers"]["X-Voix-Version"] == "1"


def test_tool_proxy_records_event_for_fin_appel(client, monkeypatch, db_session):
    from app.models.bob_call_event import BobCallEvent

    def fake_post(url, content, headers, timeout):
        return _FakeResponse({"ok": True, "a_dire": "C'est noté.", "donnees": {}, "erreur": None})

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    agence_id = str(uuid.uuid4())
    response = _post(
        client,
        f"/bob/tools/fiche_projet?agence_id={agence_id}",
        {"call": {"call_id": "call-proj-1"}, "args": {"projet": "LOCATION", "lieu": "Lyon"}},
    )
    assert response.status_code == 200

    events = db_session.query(BobCallEvent).filter(BobCallEvent.provider_call_id == "call-proj-1").all()
    assert len(events) == 1
    assert events[0].outil == "fiche_projet"
    assert events[0].arguments["projet"] == "LOCATION"


def test_tool_proxy_unknown_tool_is_404(client):
    response = _post(client, f"/bob/tools/outil_inexistant?agence_id={uuid.uuid4()}", {})
    assert response.status_code == 404


def test_tool_proxy_falls_back_on_timeout(client, monkeypatch):
    def fake_post(*args, **kwargs):
        raise httpx.TimeoutException("trop long")

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = _post(
        client,
        f"/bob/tools/fiche_bien?agence_id={uuid.uuid4()}",
        {"call": {"call_id": "call-1"}, "args": {"bien_id": "x"}},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert "transmets votre demande" in data["a_dire"]


def test_contexte_appel_falls_back_on_bob_unreachable(client, monkeypatch):
    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("injoignable")

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = _post(
        client,
        f"/bob/tools/contexte_appel?agence_id={uuid.uuid4()}",
        {"call": {"call_id": "call-1", "from_number": "+33600000000"}},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["plafond_atteint"] is True
    assert "accueil" in data
    assert data["numero_appelant_connu"] is True


def test_contexte_appel_forwards_successfully(client, monkeypatch):
    def fake_post(url, content, headers, timeout):
        assert url == f"{settings.bob_api_base_url}/voix/contexte"
        return _FakeResponse({
            "accueil": "Bonjour, Agence du Parc. Je suis Bob...",
            "ouvert_maintenant": True,
            "plafond_atteint": False,
            "message_secours": "",
            "question_rappel": "Acceptez-vous d'être rappelé ?",
            "pieces_location": ["pièce d'identité"],
        })

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = _post(
        client,
        f"/bob/tools/contexte_appel?agence_id={uuid.uuid4()}",
        {"call": {"call_id": "call-1", "from_number": "+33600000000"}},
    )
    assert response.status_code == 200
    assert response.json()["plafond_atteint"] is False


def test_contexte_appel_numero_inconnu_pour_essai_web(client, monkeypatch):
    """Essai web (section 'essai' du contrat) : pas de from_number du tout — numero_appelant_connu doit être faux."""
    def fake_post(url, content, headers, timeout):
        return _FakeResponse({
            "accueil": "Bonjour, Agence du Parc.",
            "ouvert_maintenant": True,
            "plafond_atteint": False,
            "message_secours": "",
            "question_rappel": "Acceptez-vous d'être rappelé ?",
            "pieces_location": [],
        })

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = _post(
        client,
        f"/bob/tools/contexte_appel?agence_id={uuid.uuid4()}",
        {"call": {"call_id": "call-web-1"}},
    )
    assert response.status_code == 200
    assert response.json()["numero_appelant_connu"] is False
