"""
Tests du pont d'outils Bob (appelé par Retell pendant l'appel) : relaie vers
"Chez Bob" en signant, avec repli neutre en cas d'échec/timeout.
"""
import uuid

import httpx
import pytest

from app.core.config import settings

TEST_SECRET = "secret-de-test"


@pytest.fixture(autouse=True)
def _bob_secret():
    previous = settings.bob_callbox_secret
    settings.bob_callbox_secret = TEST_SECRET
    yield
    settings.bob_callbox_secret = previous


class _FakeResponse:
    def __init__(self, json_data, status_code=200):
        self._json = json_data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("erreur", request=None, response=self)

    def json(self):
        return self._json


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
    response = client.post(
        f"/bob/tools/rechercher_biens?agence_id={agence_id}",
        json={"call": {"call_id": "call-123", "from_number": "+33612345678"}, "args": {"transaction": "LOCATION"}},
    )
    assert response.status_code == 200
    assert response.json()["a_dire"] == "Voici 2 biens."
    assert captured["url"] == f"{settings.bob_api_base_url}/voix/outils/rechercher_biens"
    assert captured["body"]["agence_id"] == agence_id
    assert captured["body"]["appel_id"] == "call-123"
    assert captured["body"]["appelant"] == "+33612345678"
    assert captured["body"]["arguments"] == {"transaction": "LOCATION"}
    assert captured["headers"]["X-Voix-Version"] == "1"


def test_tool_proxy_unknown_tool_is_404(client):
    response = client.post(f"/bob/tools/outil_inexistant?agence_id={uuid.uuid4()}", json={})
    assert response.status_code == 404


def test_tool_proxy_falls_back_on_timeout(client, monkeypatch):
    def fake_post(*args, **kwargs):
        raise httpx.TimeoutException("trop long")

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = client.post(
        f"/bob/tools/fiche_bien?agence_id={uuid.uuid4()}",
        json={"call": {"call_id": "call-1"}, "args": {"bien_id": "x"}},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert "transmets votre demande" in data["a_dire"]


def test_contexte_appel_falls_back_on_bob_unreachable(client, monkeypatch):
    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("injoignable")

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = client.post(
        f"/bob/tools/contexte_appel?agence_id={uuid.uuid4()}",
        json={"call": {"call_id": "call-1", "from_number": "+33600000000"}},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["plafond_atteint"] is True
    assert "accueil" in data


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

    response = client.post(
        f"/bob/tools/contexte_appel?agence_id={uuid.uuid4()}",
        json={"call": {"call_id": "call-1", "from_number": "+33600000000"}},
    )
    assert response.status_code == 200
    assert response.json()["plafond_atteint"] is False
