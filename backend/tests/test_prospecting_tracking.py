"""
Tests du suivi de campagne (section prospection) — ouverture d'email,
visite de la page de démo, appel effectivement passé. Jamais de recul de
statut, quel que soit l'ordre réel des événements.
"""
from unittest.mock import patch, MagicMock

from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-tracking@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


def _create_target_with_agent(client, admin_headers):
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test suivi", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel Suivi\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    client.patch(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}",
        json={"extracted_info": "Check-in 14h.", "status": "sent"}, headers=admin_headers,
    )
    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json={"name": "Agent test", "system_prompt": "Tu es l'accueil.", "category": "hotellerie"},
        headers=admin_headers,
    )
    return campaign, response.json()


# ---------- advance_target_status : la fonction elle-même ----------

def test_advance_target_status_moves_forward():
    from app.models.prospecting_campaign import advance_target_status, ProspectingTarget

    target = ProspectingTarget(company_name="Test", status="sent")
    changed = advance_target_status(target, "opened")
    assert changed is True
    assert target.status == "opened"


def test_advance_target_status_never_goes_backward():
    from app.models.prospecting_campaign import advance_target_status, ProspectingTarget

    target = ProspectingTarget(company_name="Test", status="called")
    changed = advance_target_status(target, "opened")
    assert changed is False
    assert target.status == "called"  # inchangé


def test_advance_target_status_ignores_invalid_status():
    from app.models.prospecting_campaign import advance_target_status, ProspectingTarget

    target = ProspectingTarget(company_name="Test", status="sent")
    changed = advance_target_status(target, "statut_n_importe_quoi")
    assert changed is False
    assert target.status == "sent"


# ---------- Pixel de suivi d'ouverture ----------

def test_tracking_pixel_returns_image_even_for_unknown_target(client):
    """Résilience (section 29) : le pixel ne doit JAMAIS échouer visiblement, même pour une cible inconnue."""
    import uuid as uuid_module

    response = client.get(f"/public/track/open/{uuid_module.uuid4()}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/gif"


def test_tracking_pixel_never_crashes_on_invalid_id(client):
    response = client.get("/public/track/open/ceci-n-est-pas-un-uuid")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/gif"


def test_tracking_pixel_advances_status_to_opened(client, db_session):
    from app.models.prospecting_campaign import ProspectingTarget
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    client.get(f"/public/track/open/{target['id']}")

    updated = db_session.query(ProspectingTarget).filter(ProspectingTarget.id == uuid_module.UUID(target["id"])).first()
    assert updated.status == "opened"


def test_tracking_pixel_never_regresses_status(client, db_session):
    from app.models.prospecting_campaign import ProspectingTarget
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)
    db_target = db_session.query(ProspectingTarget).filter(ProspectingTarget.id == uuid_module.UUID(target["id"])).first()
    db_target.status = "called"
    db_session.commit()

    client.get(f"/public/track/open/{target['id']}")

    db_session.refresh(db_target)
    assert db_target.status == "called"  # jamais redescendu à "opened"


# ---------- Visite de la page de démo ----------

def test_visiting_demo_page_advances_status_to_page_visited(client, db_session):
    from app.models.prospecting_campaign import ProspectingTarget
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    client.get(f"/public/demo/{target['demo_page_slug']}")

    updated = db_session.query(ProspectingTarget).filter(ProspectingTarget.id == uuid_module.UUID(target["id"])).first()
    assert updated.status == "page_visited"


# ---------- Appel de démo effectivement passé ----------

def test_demo_call_advances_status_to_called(client, db_session):
    from app.models.prospecting_campaign import ProspectingTarget
    from app.models.agent import Agent
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    demo_agent = db_session.query(Agent).filter(Agent.id == uuid_module.UUID(target["demo_agent_id"])).first()
    demo_agent.retell_agent_id = "retell_agent_tracking_test"
    db_session.commit()

    with patch("app.api.routes.public_demo.settings") as mock_settings:
        mock_settings.demo_agent_retell_id = "generic_fallback"
        mock_settings.demo_from_number = "+15550000000"
        mock_settings.retell_api_key = "fake_key"
        with patch("app.providers.voice.retell_provider.RetellProvider"):
            client.post("/public/demo-call", json={"phone_number": "+33612340099", "target_slug": target["demo_page_slug"]})

    updated = db_session.query(ProspectingTarget).filter(ProspectingTarget.id == uuid_module.UUID(target["id"])).first()
    assert updated.status == "called"


# ---------- Intégration : le pixel est bien embarqué dans l'email envoyé ----------

def test_sent_email_includes_tracking_pixel(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)
    client.patch(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}",
        json={"email": "contact@hotel-suivi.fr"}, headers=admin_headers,
    )
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={}, headers=admin_headers,
    )

    with patch("app.providers.email.mock.MockEmailProvider.send") as mock_send:
        with patch("app.core.config.settings") as mock_settings:
            mock_settings.frontend_base_url = "https://callbox-ai.com"
            mock_settings.public_base_url = "https://api.callbox-ai.com"
            mock_settings.smtp_host = "mailhog"
            mock_settings.smtp_port = 1025
            mock_settings.smtp_from_email = "test@callbox-ai.com"
            client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/send-email", headers=admin_headers)

    html_body = mock_send.call_args.kwargs["html_body"]
    assert f"/public/track/open/{target['id']}" in html_body
