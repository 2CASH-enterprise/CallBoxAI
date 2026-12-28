"""
Tests du cycle de vie d'une agence Bob (contrat bob-callboxai-openapi-v1.yaml,
endpoints "Chez CallBoxAI" : PUT/DELETE/consommation/essai).
"""
import json
import uuid

import pytest

from app.core.bob_signature import build_voix_headers
from app.core.config import settings

TEST_SECRET = "secret-de-test-pour-les-tests-uniquement"


@pytest.fixture(autouse=True)
def _bob_secret():
    previous = settings.bob_callbox_secret
    settings.bob_callbox_secret = TEST_SECRET
    yield
    settings.bob_callbox_secret = previous


def _signed(method, client, url, body: dict | None = None):
    raw = json.dumps(body or {}, separators=(",", ":")).encode("utf-8") if body is not None else b""
    headers = build_voix_headers(TEST_SECRET, raw)
    if body is not None:
        return getattr(client, method)(url, content=raw, headers=headers)
    return getattr(client, method)(url, headers=headers)


ACTIVATION_PAYLOAD = {
    "actif": True,
    "nom_affiche": "Agence du Parc",
    "ville": "Lyon",
    "horaires": [{"jour": 0, "debut": "09:00", "fin": "18:00"}],
    "fuseau": "Europe/Paris",
    "transfert": {"numero": "+33601020304", "plages": [{"jour": 0, "debut": "09:00", "fin": "18:00"}]},
    "url_bob": "https://agenc-ai.com/bob/api/v1/voix",
    "plafond_minutes_mois": 300,
    "voix": "fr_marie_neutral",
}


def test_put_without_signature_is_rejected(client):
    response = client.put(f"/api/bob/agences/{uuid.uuid4()}", json=ACTIVATION_PAYLOAD)
    assert response.status_code == 401


def test_put_with_wrong_secret_is_rejected(client):
    raw = json.dumps(ACTIVATION_PAYLOAD, separators=(",", ":")).encode("utf-8")
    headers = build_voix_headers("mauvais-secret", raw)
    response = client.put(f"/api/bob/agences/{uuid.uuid4()}", content=raw, headers=headers)
    assert response.status_code == 401


def test_put_creates_agency_en_preparation_without_number(client):
    agence_id = str(uuid.uuid4())
    response = _signed("put", client, f"/api/bob/agences/{agence_id}", ACTIVATION_PAYLOAD)
    assert response.status_code == 200
    data = response.json()
    assert data["statut"] == "EN_PREPARATION"
    assert data["numero_renvoi"] is None


def test_put_is_idempotent(client, db_session):
    from app.models.bob_agency import BobAgency

    agence_id = str(uuid.uuid4())
    _signed("put", client, f"/api/bob/agences/{agence_id}", ACTIVATION_PAYLOAD)
    updated_payload = {**ACTIVATION_PAYLOAD, "nom_affiche": "Agence du Parc (renommée)"}
    _signed("put", client, f"/api/bob/agences/{agence_id}", updated_payload)

    agencies = db_session.query(BobAgency).filter(BobAgency.agence_id == agence_id).all()
    assert len(agencies) == 1
    assert agencies[0].nom_affiche == "Agence du Parc (renommée)"


def test_delete_cuts_agency(client, db_session):
    from app.models.bob_agency import BobAgency

    agence_id = str(uuid.uuid4())
    _signed("put", client, f"/api/bob/agences/{agence_id}", ACTIVATION_PAYLOAD)
    response = _signed("delete", client, f"/api/bob/agences/{agence_id}")
    assert response.status_code == 200
    assert response.json()["statut"] == "COUPE"

    agency = db_session.query(BobAgency).filter(BobAgency.agence_id == agence_id).first()
    assert agency.actif is False
    assert agency.coupe_le is not None


def test_delete_unknown_agency_is_404(client):
    response = _signed("delete", client, f"/api/bob/agences/{uuid.uuid4()}")
    assert response.status_code == 404


def test_consommation_unknown_agency_is_404(client):
    response = _signed("get", client, f"/api/bob/agences/{uuid.uuid4()}/consommation?mois=2026-12")
    assert response.status_code == 404


def test_consommation_computes_minutes_from_calls(client, db_session):
    from datetime import datetime

    from app.models.bob_agency import BobAgency
    from app.models.call import Call

    agence_id = str(uuid.uuid4())
    _signed("put", client, f"/api/bob/agences/{agence_id}", ACTIVATION_PAYLOAD)
    bob_agency = db_session.query(BobAgency).filter(BobAgency.agence_id == agence_id).first()

    db_session.add(Call(
        organization_id=bob_agency.organization_id, agent_id=uuid.uuid4(), direction="inbound",
        status="completed", duration_seconds=125, started_at=datetime(2026, 12, 15),
    ))
    db_session.add(Call(
        organization_id=bob_agency.organization_id, agent_id=uuid.uuid4(), direction="inbound",
        status="completed", duration_seconds=95, started_at=datetime(2026, 12, 20),
    ))
    # Appel hors du mois demandé — ne doit pas compter
    db_session.add(Call(
        organization_id=bob_agency.organization_id, agent_id=uuid.uuid4(), direction="inbound",
        status="completed", duration_seconds=500, started_at=datetime(2026, 11, 20),
    ))
    db_session.commit()

    response = _signed("get", client, f"/api/bob/agences/{agence_id}/consommation?mois=2026-12")
    assert response.status_code == 200
    data = response.json()
    assert data["appels"] == 2
    assert data["minutes"] == round((125 + 95) / 60, 2)
    assert data["plafond_minutes_mois"] == 300


def test_essai_without_provisioned_agent_is_503(client):
    agence_id = str(uuid.uuid4())
    _signed("put", client, f"/api/bob/agences/{agence_id}", ACTIVATION_PAYLOAD)
    response = _signed("post", client, f"/api/bob/agences/{agence_id}/essai")
    assert response.status_code == 503


def test_put_without_secret_configured_returns_503(client):
    settings.bob_callbox_secret = ""
    raw = json.dumps(ACTIVATION_PAYLOAD, separators=(",", ":")).encode("utf-8")
    response = client.put(f"/api/bob/agences/{uuid.uuid4()}", content=raw, headers={"X-Voix-Version": "1"})
    assert response.status_code == 503
