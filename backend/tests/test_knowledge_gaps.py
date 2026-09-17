"""
Tests de l'intelligence assistée (section 10/42) — l'agent signale en
direct les questions sans réponse, le client consulte et résout ensuite,
jamais un apprentissage automatique.
"""
from tests.conftest import auth_headers, register_user


def setup_org(client):
    token, org_id = register_user(client)
    return {**auth_headers(token), "x-organization-id": org_id}


def _setup_agent_with_retell_id(client, db_session, headers, retell_agent_id):
    from app.models.agent import Agent
    import uuid as uuid_module

    agent = client.post("/agents", json={"name": "Agent test"}, headers=headers).json()
    db_agent = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(agent["id"])).first()
    db_agent.retell_agent_id = retell_agent_id
    db_session.commit()
    return agent


# ---------- Outil en direct : signalement pendant l'appel ----------

def test_flag_knowledge_gap_creates_record_when_call_found(client, db_session):
    from app.models.knowledge_gap import KnowledgeGap

    headers = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers, "retell_gap_001")

    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_001", "agent_id": "retell_gap_001", "direction": "inbound", "from_number": "+33612980099"},
    })

    response = client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_001"}, "args": {"question": "Avez-vous une navette aéroport ?"}},
    )
    assert response.status_code == 200

    gaps = db_session.query(KnowledgeGap).filter(KnowledgeGap.question == "Avez-vous une navette aéroport ?").all()
    assert len(gaps) == 1
    assert gaps[0].resolved is False


def test_flag_knowledge_gap_never_crashes_when_call_not_found(client):
    """Résilience (section 29) : jamais d'erreur qui interromprait la conversation."""
    response = client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_inexistant"}, "args": {"question": "Une question ?"}},
    )
    assert response.status_code == 200


def test_flag_knowledge_gap_never_creates_orphan_record_without_call(client, db_session):
    """Test central : sans appel retrouvé, aucun enregistrement orphelin — organization_id est obligatoire."""
    from app.models.knowledge_gap import KnowledgeGap

    count_before = db_session.query(KnowledgeGap).count()
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_inexistant_xyz"}, "args": {"question": "Une question orpheline ?"}},
    )
    count_after = db_session.query(KnowledgeGap).count()
    assert count_after == count_before


def test_flag_knowledge_gap_ignores_empty_question(client, db_session):
    from app.models.knowledge_gap import KnowledgeGap

    headers = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers, "retell_gap_002")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_002", "agent_id": "retell_gap_002", "direction": "inbound", "from_number": "+33612980098"},
    })

    count_before = db_session.query(KnowledgeGap).count()
    response = client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_002"}, "args": {"question": "   "}},
    )
    assert response.status_code == 200
    assert db_session.query(KnowledgeGap).count() == count_before


# ---------- Consultation, résolution, suppression côté client ----------

def test_list_knowledge_gaps(client, db_session):
    headers = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers, "retell_gap_003")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_003", "agent_id": "retell_gap_003", "direction": "inbound", "from_number": "+33612980097"},
    })
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_003"}, "args": {"question": "Quel est le tarif week-end ?"}},
    )

    gaps = client.get("/knowledge/gaps", headers=headers).json()
    assert len(gaps) == 1
    assert gaps[0]["question"] == "Quel est le tarif week-end ?"
    assert gaps[0]["resolved"] is False


def test_list_knowledge_gaps_isolated_between_organizations(client, db_session):
    headers_a = setup_org(client)
    headers_b = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers_a, "retell_gap_004")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_004", "agent_id": "retell_gap_004", "direction": "inbound", "from_number": "+33612980096"},
    })
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_004"}, "args": {"question": "Question privée org A"}},
    )

    gaps_b = client.get("/knowledge/gaps", headers=headers_b).json()
    assert gaps_b == []


def test_resolve_knowledge_gap(client, db_session):
    headers = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers, "retell_gap_005")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_005", "agent_id": "retell_gap_005", "direction": "inbound", "from_number": "+33612980095"},
    })
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_005"}, "args": {"question": "Question à résoudre"}},
    )
    gap = client.get("/knowledge/gaps", headers=headers).json()[0]

    response = client.post(f"/knowledge/gaps/{gap['id']}/resolve", headers=headers)
    body = response.json()
    assert body["resolved"] is True
    assert body["resolved_at"] is not None


def test_list_knowledge_gaps_filters_by_resolved(client, db_session):
    headers = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers, "retell_gap_006")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_006", "agent_id": "retell_gap_006", "direction": "inbound", "from_number": "+33612980094"},
    })
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_006"}, "args": {"question": "Question filtrée"}},
    )
    gap = client.get("/knowledge/gaps", headers=headers).json()[0]
    client.post(f"/knowledge/gaps/{gap['id']}/resolve", headers=headers)

    unresolved = client.get("/knowledge/gaps?resolved=false", headers=headers).json()
    assert unresolved == []

    resolved = client.get("/knowledge/gaps?resolved=true", headers=headers).json()
    assert len(resolved) == 1


def test_delete_knowledge_gap(client, db_session):
    headers = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers, "retell_gap_007")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_007", "agent_id": "retell_gap_007", "direction": "inbound", "from_number": "+33612980093"},
    })
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_007"}, "args": {"question": "Question à supprimer"}},
    )
    gap = client.get("/knowledge/gaps", headers=headers).json()[0]

    response = client.delete(f"/knowledge/gaps/{gap['id']}", headers=headers)
    assert response.json()["deleted"] is True
    assert client.get("/knowledge/gaps", headers=headers).json() == []


def test_resolve_gap_from_wrong_organization_returns_404(client, db_session):
    headers_a = setup_org(client)
    headers_b = setup_org(client)
    _setup_agent_with_retell_id(client, db_session, headers_a, "retell_gap_008")
    client.post("/webhooks/retell", json={
        "event": "call_started",
        "call": {"call_id": "call_gap_008", "agent_id": "retell_gap_008", "direction": "inbound", "from_number": "+33612980092"},
    })
    client.post(
        "/webhooks/retell/tools/flag-knowledge-gap",
        json={"name": "flag_knowledge_gap", "call": {"call_id": "call_gap_008"}, "args": {"question": "Question org A"}},
    )
    gap = client.get("/knowledge/gaps", headers=headers_a).json()[0]

    response = client.post(f"/knowledge/gaps/{gap['id']}/resolve", headers=headers_b)
    assert response.status_code == 404
