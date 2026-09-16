"""
Tests de la généralisation du mécanisme d'appel de démo (étape 4/N de
l'outil interne de prospection) — cible l'agent précis d'une cible, via son
slug de page publique, sans jamais de numéro dédié.
"""
from unittest.mock import patch

from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-publicdemo@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


def _create_target_with_agent(client, admin_headers):
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test démo publique", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel Public Démo\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    client.patch(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}",
        json={"extracted_info": "Check-in 14h.", "status": "analyzed"}, headers=admin_headers,
    )
    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json={"name": "Agent test", "system_prompt": "Tu es l'accueil.", "category": "hotellerie"},
        headers=admin_headers,
    )
    return response.json()


# ---------- Génération du slug ----------

def test_create_agent_generates_a_slug(client):
    admin_headers = get_super_admin_headers(client)
    target = _create_target_with_agent(client, admin_headers)

    assert target["demo_page_slug"] is not None
    assert "hotel-public-demo" in target["demo_page_slug"]


def test_slugs_are_unique_for_similarly_named_targets(client):
    admin_headers = get_super_admin_headers(client)
    target1 = _create_target_with_agent(client, admin_headers)
    target2 = _create_target_with_agent(client, admin_headers)  # même nom "Hôtel Public Démo"

    assert target1["demo_page_slug"] != target2["demo_page_slug"]


# ---------- Endpoint public d'information ----------

def test_get_public_target_info(client):
    admin_headers = get_super_admin_headers(client)
    target = _create_target_with_agent(client, admin_headers)

    response = client.get(f"/public/demo/{target['demo_page_slug']}")
    body = response.json()
    assert body["company_name"] == "Hôtel Public Démo"
    assert body["sector"] == "hôtellerie"


def test_get_public_target_info_404_for_unknown_slug(client):
    response = client.get("/public/demo/slug-inexistant")
    assert response.status_code == 404


def test_public_target_info_requires_no_authentication(client):
    """Confirme qu'aucun jeton n'est nécessaire — page publique, section prospection."""
    admin_headers = get_super_admin_headers(client)
    target = _create_target_with_agent(client, admin_headers)

    response = client.get(f"/public/demo/{target['demo_page_slug']}")  # sans headers d'authentification
    assert response.status_code == 200


# ---------- Appel de démo ciblé (target_slug) ----------

def test_demo_call_with_target_slug_uses_that_agent(client, db_session):
    from app.models.agent import Agent
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    target = _create_target_with_agent(client, admin_headers)

    demo_agent = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(target["demo_agent_id"])).first()
    demo_agent.retell_agent_id = "retell_agent_demo_specific"
    db_session.commit()

    with patch("app.api.routes.public_demo.settings") as mock_settings:
        mock_settings.demo_agent_retell_id = "retell_agent_generic_fallback"
        mock_settings.demo_from_number = "+15550000000"
        mock_settings.retell_api_key = "fake_key"

        with patch("app.providers.voice.retell_provider.RetellProvider") as MockProvider:
            mock_instance = MockProvider.return_value

            response = client.post(
                "/public/demo-call",
                json={"phone_number": "+33612340001", "target_slug": target["demo_page_slug"]},
            )

    assert response.status_code == 200
    # Vérifie que le BON agent (celui de la cible) a été utilisé pour construire le fournisseur, pas le générique
    MockProvider.assert_called_once_with(api_key="fake_key", agent_id="retell_agent_demo_specific")


def test_demo_call_without_target_slug_uses_generic_agent(client):
    """Comportement historique de la landing page, inchangé si aucun slug n'est transmis."""
    with patch("app.api.routes.public_demo.settings") as mock_settings:
        mock_settings.demo_agent_retell_id = "retell_agent_generic_fallback"
        mock_settings.demo_from_number = "+15550000000"
        mock_settings.retell_api_key = "fake_key"

        with patch("app.providers.voice.retell_provider.RetellProvider") as MockProvider:
            response = client.post("/public/demo-call", json={"phone_number": "+33612340002"})

    assert response.status_code == 200
    MockProvider.assert_called_once_with(api_key="fake_key", agent_id="retell_agent_generic_fallback")


def test_demo_call_with_unknown_target_slug_returns_404(client):
    with patch("app.api.routes.public_demo.settings") as mock_settings:
        mock_settings.demo_agent_retell_id = "retell_agent_generic_fallback"
        mock_settings.demo_from_number = "+15550000000"

        response = client.post(
            "/public/demo-call",
            json={"phone_number": "+33612340003", "target_slug": "slug-inexistant"},
        )
    assert response.status_code == 404


def test_demo_call_with_target_having_no_retell_agent_yet_returns_503(client, db_session):
    """L'agent existe en base mais n'a jamais été réellement provisionné côté Retell (ex. clé API absente)."""
    from app.models.agent import Agent
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    target = _create_target_with_agent(client, admin_headers)

    demo_agent = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(target["demo_agent_id"])).first()
    demo_agent.retell_agent_id = None
    db_session.commit()

    with patch("app.api.routes.public_demo.settings") as mock_settings:
        mock_settings.demo_agent_retell_id = "retell_agent_generic_fallback"
        mock_settings.demo_from_number = "+15550000000"

        response = client.post(
            "/public/demo-call",
            json={"phone_number": "+33612340004", "target_slug": target["demo_page_slug"]},
        )
    assert response.status_code == 503
