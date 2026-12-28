"""
Tests de l'envoi "fin-appel" à Bob et de son déclenchement automatique
depuis le webhook Retell (call_analyzed) pour un appel rattaché à une
agence Bob.
"""
import uuid
from datetime import datetime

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
    def __init__(self, status_code=200):
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("erreur", request=None, response=self)

    def json(self):
        return {"status": "ok"}


# ---------- _map_call_outcome_to_bob_issue ----------

class FakeCall:
    def __init__(self, transferred_at=None, action_taken=None):
        self.transferred_at = transferred_at
        self.action_taken = action_taken


def test_maps_transfer_to_transfere():
    from app.api.routes.bob_integration import _map_call_outcome_to_bob_issue

    assert _map_call_outcome_to_bob_issue(FakeCall(transferred_at=datetime.utcnow())) == "TRANSFERE"


def test_maps_rdv_action_to_rdv_pris():
    from app.api.routes.bob_integration import _map_call_outcome_to_bob_issue

    assert _map_call_outcome_to_bob_issue(FakeCall(action_taken="Rendez-vous pris")) == "RDV_PRIS"


def test_maps_unknown_action_to_raccroche():
    from app.api.routes.bob_integration import _map_call_outcome_to_bob_issue

    assert _map_call_outcome_to_bob_issue(FakeCall(action_taken=None)) == "RACCROCHE"


# ---------- send_fin_appel ----------

def test_send_fin_appel_signs_and_posts(db_session, monkeypatch):
    from app.api.routes.bob_integration import send_fin_appel
    from app.models.bob_agency import BobAgency
    from app.models.call import Call
    from app.models.organization import Organization

    org = Organization(name="Bob — Agence Test")
    db_session.add(org)
    db_session.flush()
    bob_agency = BobAgency(agence_id=str(uuid.uuid4()), organization_id=org.id, nom_affiche="Agence Test")
    db_session.add(bob_agency)

    call = Call(
        organization_id=org.id, agent_id=uuid.uuid4(), direction="inbound", status="completed",
        provider_call_id="call-xyz", duration_seconds=180, started_at=datetime.utcnow(), summary="Client intéressé par un T3.",
    )
    db_session.add(call)
    db_session.commit()

    captured = {}

    def fake_post(url, content, headers, timeout):
        captured["url"] = url
        import json as _json

        captured["body"] = _json.loads(content)
        return _FakeResponse()

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    send_fin_appel(db_session, call, bob_agency, "RENSEIGNE")

    assert captured["url"] == f"{settings.bob_api_base_url}/voix/fin-appel"
    assert captured["body"]["agence_id"] == bob_agency.agence_id
    assert captured["body"]["appel_id"] == "call-xyz"
    assert captured["body"]["issue"] == "RENSEIGNE"
    assert captured["body"]["duree_s"] == 180


def test_send_fin_appel_includes_outils_et_projet_depuis_bob_call_event(db_session, monkeypatch):
    """
    Point 3 signalé par Bob (28/12/2026) : outils/projet doivent venir des
    outils réellement appelés pendant l'appel (BobCallEvent), pas être
    absents comme avant.
    """
    from app.api.routes.bob_integration import send_fin_appel
    from app.models.bob_agency import BobAgency
    from app.models.bob_call_event import BobCallEvent
    from app.models.call import Call
    from app.models.organization import Organization

    org = Organization(name="Bob — Agence Outils")
    db_session.add(org)
    db_session.flush()
    bob_agency = BobAgency(agence_id=str(uuid.uuid4()), organization_id=org.id, nom_affiche="Agence Outils")
    db_session.add(bob_agency)
    call = Call(
        organization_id=org.id, agent_id=uuid.uuid4(), direction="inbound", status="completed",
        provider_call_id="call-outils-1", duration_seconds=90, started_at=datetime.utcnow(), summary="Appel test.",
    )
    db_session.add(call)
    db_session.add_all([
        BobCallEvent(provider_call_id="call-outils-1", outil="rechercher_biens", arguments={"transaction": "LOCATION"}),
        BobCallEvent(provider_call_id="call-outils-1", outil="fiche_projet", arguments={"projet": "LOCATION"}),
        BobCallEvent(provider_call_id="call-outils-1", outil="prendre_rdv", arguments={"nom": "Martin"}),
    ])
    db_session.commit()

    captured = {}

    def fake_post(url, content, headers, timeout):
        import json as _json
        captured["body"] = _json.loads(content)
        return _FakeResponse()

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    send_fin_appel(db_session, call, bob_agency, "RDV_PRIS")

    assert captured["body"]["outils"] == ["rechercher_biens", "fiche_projet", "prendre_rdv"]
    assert captured["body"]["projet"] == "LOCATION"


def test_send_fin_appel_includes_transcription_structuree(db_session, monkeypatch):
    """La transcription structurée Retell (transcript_object) doit être transmise à Bob, rôles traduits agent/appelant."""
    from app.api.routes.bob_integration import send_fin_appel
    from app.models.bob_agency import BobAgency
    from app.models.call import Call
    from app.models.organization import Organization

    org = Organization(name="Bob — Agence Transcription")
    db_session.add(org)
    db_session.flush()
    bob_agency = BobAgency(agence_id=str(uuid.uuid4()), organization_id=org.id, nom_affiche="Agence Transcription")
    db_session.add(bob_agency)
    call = Call(
        organization_id=org.id, agent_id=uuid.uuid4(), direction="inbound", status="completed",
        provider_call_id="call-transcript-1", duration_seconds=60, started_at=datetime.utcnow(), summary="Appel test.",
    )
    db_session.add(call)
    db_session.commit()

    captured = {}

    def fake_post(url, content, headers, timeout):
        import json as _json
        captured["body"] = _json.loads(content)
        return _FakeResponse()

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    raw_call_data = {
        "transcript_object": [
            {"role": "agent", "content": "Bonjour, Agence du Parc.", "words": [{"word": "Bonjour", "start": 0.5}]},
            {"role": "user", "content": "Je cherche un T3.", "words": [{"word": "Je", "start": 3.2}]},
        ],
    }
    send_fin_appel(db_session, call, bob_agency, "RENSEIGNE", raw_call_data=raw_call_data)

    transcription = captured["body"]["transcription"]
    assert transcription == [
        {"role": "agent", "texte": "Bonjour, Agence du Parc.", "t": 0.5},
        {"role": "appelant", "texte": "Je cherche un T3.", "t": 3.2},
    ]


def test_send_fin_appel_never_raises_on_failure(db_session, monkeypatch):
    """Résilience (section 29) : un échec d'envoi ne doit jamais remonter d'exception à l'appelant."""
    from app.api.routes.bob_integration import send_fin_appel
    from app.models.bob_agency import BobAgency
    from app.models.call import Call
    from app.models.organization import Organization

    org = Organization(name="Bob — Agence Test 2")
    db_session.add(org)
    db_session.flush()
    bob_agency = BobAgency(agence_id=str(uuid.uuid4()), organization_id=org.id, nom_affiche="Agence Test 2")
    call = Call(organization_id=org.id, agent_id=uuid.uuid4(), direction="inbound", status="completed")
    db_session.add(call)
    db_session.commit()

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("injoignable")

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    send_fin_appel(db_session, call, bob_agency, "ERREUR")  # ne doit pas lever


# ---------- Déclenchement automatique depuis le webhook Retell ----------

def test_retell_webhook_sends_fin_appel_for_bob_agent(client, db_session, monkeypatch):
    from app.models.agent import Agent
    from app.models.bob_agency import BobAgency
    from app.models.call import Call
    from app.models.organization import Organization

    org = Organization(name="Bob — Agence Webhook")
    db_session.add(org)
    db_session.flush()
    agent = Agent(organization_id=org.id, name="Bob — Agence Webhook", retell_agent_id="retell-agent-1")
    db_session.add(agent)
    db_session.flush()
    bob_agency = BobAgency(agence_id=str(uuid.uuid4()), organization_id=org.id, agent_id=agent.id, nom_affiche="Agence Webhook")
    db_session.add(bob_agency)

    call = Call(
        organization_id=org.id, agent_id=agent.id, direction="inbound", status="in_progress",
        provider="retell", provider_call_id="retell-call-1", started_at=datetime.utcnow(),
    )
    db_session.add(call)
    db_session.commit()

    sent = {}

    def fake_post(url, content, headers, timeout):
        sent["called"] = True
        import json as _json
        sent["body"] = _json.loads(content)
        return _FakeResponse()

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = client.post("/webhooks/retell", json={
        "event": "call_analyzed",
        "call": {
            "call_id": "retell-call-1",
            "agent_id": "retell-agent-1",
            "transcript": "Agent: Bonjour.\nUser: Je cherche un appartement.",
            "call_analysis": {"call_summary": "Client cherche un T2."},
        },
    })
    assert response.status_code == 200
    assert sent.get("called") is True
    # Le webhook doit transmettre le payload brut jusqu'à send_fin_appel pour
    # que la transcription soit construite (point 3 signalé par Bob).
    assert sent["body"]["transcription"] == [
        {"role": "agent", "texte": "Bonjour.", "t": 0},
        {"role": "appelant", "texte": "Je cherche un appartement.", "t": 0},
    ]


def test_retell_webhook_skips_fin_appel_for_ordinary_agent(client, db_session, monkeypatch):
    """Un agent ordinaire (sans BobAgency associée) ne doit jamais déclencher d'appel à Bob."""
    from app.models.agent import Agent
    from app.models.call import Call
    from app.models.organization import Organization

    org = Organization(name="Client ordinaire")
    db_session.add(org)
    db_session.flush()
    agent = Agent(organization_id=org.id, name="Agent Hôtel", retell_agent_id="retell-agent-ordinaire")
    db_session.add(agent)
    db_session.flush()
    call = Call(
        organization_id=org.id, agent_id=agent.id, direction="inbound", status="in_progress",
        provider="retell", provider_call_id="retell-call-2", started_at=datetime.utcnow(),
    )
    db_session.add(call)
    db_session.commit()

    def fake_post(*args, **kwargs):
        raise AssertionError("Ne doit jamais être appelé pour un agent sans BobAgency")

    monkeypatch.setattr("app.api.routes.bob_integration.httpx.post", fake_post)

    response = client.post("/webhooks/retell", json={
        "event": "call_analyzed",
        "call": {"call_id": "retell-call-2", "agent_id": "retell-agent-ordinaire", "call_analysis": {"call_summary": "ok"}},
    })
    assert response.status_code == 200
