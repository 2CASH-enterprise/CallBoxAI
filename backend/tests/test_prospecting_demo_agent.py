"""
Tests de la création automatique de l'agent de démo par cible (étape 3/N
de l'outil interne de prospection) — aucun numéro dédié, organisation
"maison" unique partagée entre toutes les campagnes.
"""
from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-demoagent@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


def _create_campaign_with_analyzed_target(client, admin_headers):
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test agent démo", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,site_internet\nHôtel Démo,https://hotel-demo.fr\n", "text/csv")},
        headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    client.patch(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}",
        json={"extracted_info": "Check-in 14h, animaux acceptés, parking gratuit.", "status": "analyzed"},
        headers=admin_headers,
    )
    return campaign, target


DEMO_AGENT_PAYLOAD = {
    "name": "Agent Réceptionniste Hôtel",
    "system_prompt": "Tu es la réceptionniste virtuelle de l'hôtel.",
    "category": "hotellerie",
    "source_template": "hotellerie",
    "pms_enabled": True,
}


def test_create_demo_agent_requires_analyzed_target(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns", json={"name": "Test", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel Sans Fiche\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json=DEMO_AGENT_PAYLOAD, headers=admin_headers,
    )
    assert response.status_code == 400


def test_create_demo_agent_succeeds_and_updates_target(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_campaign_with_analyzed_target(client, admin_headers)

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json=DEMO_AGENT_PAYLOAD, headers=admin_headers,
    )
    body = response.json()
    assert body["status"] == "agent_created"
    assert body["demo_agent_id"] is not None


def test_created_agent_prompt_includes_target_specific_info(client, db_session):
    """Test central : le prompt de l'agent créé contient bien les infos propres à cette cible."""
    from app.models.agent import Agent
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_campaign_with_analyzed_target(client, admin_headers)

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json=DEMO_AGENT_PAYLOAD, headers=admin_headers,
    )
    agent_id = response.json()["demo_agent_id"]
    agent = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(agent_id)).first()

    assert "Check-in 14h" in agent.system_prompt
    assert "Hôtel Démo" in agent.system_prompt
    assert "Tu es la réceptionniste virtuelle" in agent.system_prompt  # le prompt de base est bien conservé


def test_created_agent_uses_dedicated_demo_organization(client, db_session):
    from app.models.agent import Agent
    from app.models.organization import Organization
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_campaign_with_analyzed_target(client, admin_headers)

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json=DEMO_AGENT_PAYLOAD, headers=admin_headers,
    )
    agent_id = response.json()["demo_agent_id"]
    agent = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(agent_id)).first()
    organization = db_session.query(Organization).filter(Organization.id == agent.organization_id).first()

    assert organization.name == "CallBoxAI — Démonstrations prospection"


def test_demo_organization_is_reused_across_multiple_targets(client, db_session):
    """Une seule organisation maison, jamais une nouvelle par cible ou par campagne."""
    from app.models.agent import Agent
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target1 = _create_campaign_with_analyzed_target(client, admin_headers)

    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,site_internet\nHôtel Démo 2,https://hotel-demo-2.fr\n", "text/csv")},
        headers=admin_headers,
    )
    targets = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()
    target2 = next(t for t in targets if t["company_name"] == "Hôtel Démo 2")
    client.patch(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target2['id']}",
        json={"extracted_info": "Autre hôtel.", "status": "analyzed"}, headers=admin_headers,
    )

    r1 = client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target1['id']}/create-agent", json=DEMO_AGENT_PAYLOAD, headers=admin_headers)
    r2 = client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target2['id']}/create-agent", json=DEMO_AGENT_PAYLOAD, headers=admin_headers)

    agent1 = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(r1.json()["demo_agent_id"])).first()
    agent2 = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(r2.json()["demo_agent_id"])).first()

    assert agent1.organization_id == agent2.organization_id  # même organisation maison


def test_create_demo_agent_for_nonexistent_target_returns_404(client):
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns", json={"name": "Test", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{uuid_module.uuid4()}/create-agent",
        json=DEMO_AGENT_PAYLOAD, headers=admin_headers,
    )
    assert response.status_code == 404


def test_create_demo_agent_requires_super_admin(client):
    response = client.post(
        "/admin/prospecting-campaigns/00000000-0000-0000-0000-000000000000/targets/00000000-0000-0000-0000-000000000000/create-agent",
        json=DEMO_AGENT_PAYLOAD,
    )
    assert response.status_code == 401  # aucun jeton transmis du tout
