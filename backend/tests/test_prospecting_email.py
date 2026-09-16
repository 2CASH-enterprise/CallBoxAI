"""
Tests de la préparation et de l'envoi de l'email de prospection (étape 5/N)
— jamais d'envoi automatique, toujours un geste explicite par cible.
"""
from unittest.mock import patch

from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-email@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


def _create_target_with_agent(client, admin_headers, email="contact@hotel-test.fr"):
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test email", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    csv_content = f"nom,email\nHôtel Email Test,{email}\n" if email else "nom\nHôtel Email Test\n"
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", csv_content, "text/csv")}, headers=admin_headers,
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
    return campaign, response.json()


# ---------- Préparation ----------

def test_prepare_email_requires_agent_created_first(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns", json={"name": "Test", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel Sans Agent\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={}, headers=admin_headers,
    )
    assert response.status_code == 400


def test_prepare_email_generates_default_content_with_demo_link(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    with patch("app.core.config.settings") as mock_settings:
        mock_settings.frontend_base_url = "https://callbox-ai.com"
        response = client.post(
            f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
            json={}, headers=admin_headers,
        )
    body = response.json()
    assert "Hôtel Email Test" in body["email_subject"]
    assert target["demo_page_slug"] in body["email_body"]
    assert body["status"] == "email_prepared"


def test_prepare_email_accepts_manual_override(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={"subject": "Objet personnalisé", "body": "Corps personnalisé"}, headers=admin_headers,
    )
    body = response.json()
    assert body["email_subject"] == "Objet personnalisé"
    assert body["email_body"] == "Corps personnalisé"


# ---------- Envoi ----------

def test_send_email_requires_target_email(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers, email=None)
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={}, headers=admin_headers,
    )

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/send-email", headers=admin_headers
    )
    assert response.status_code == 400


def test_send_email_requires_prepared_content(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    response = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/send-email", headers=admin_headers
    )
    assert response.status_code == 400


def test_send_email_succeeds_and_updates_status(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={}, headers=admin_headers,
    )

    with patch("app.providers.email.mock.MockEmailProvider.send") as mock_send:
        response = client.post(
            f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/send-email", headers=admin_headers
        )

    assert response.status_code == 200
    assert response.json()["status"] == "sent"
    mock_send.assert_called_once()
    call_kwargs = mock_send.call_args.kwargs
    assert call_kwargs["to_email"] == "contact@hotel-test.fr"


def test_send_email_never_sent_automatically_on_prepare(client, db_session):
    """Test central : préparer l'email ne l'envoie JAMAIS — un geste explicite séparé est requis."""
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)

    with patch("app.providers.email.mock.MockEmailProvider.send") as mock_send:
        client.post(
            f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
            json={}, headers=admin_headers,
        )
        mock_send.assert_not_called()


def test_send_email_handles_smtp_failure_gracefully(client):
    admin_headers = get_super_admin_headers(client)
    campaign, target = _create_target_with_agent(client, admin_headers)
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={}, headers=admin_headers,
    )

    with patch("app.providers.email.mock.MockEmailProvider.send", side_effect=Exception("Panne SMTP simulée")):
        response = client.post(
            f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/send-email", headers=admin_headers
        )
    assert response.status_code == 502

    targets = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()
    assert targets[0]["status"] == "email_prepared"  # jamais passé à "sent" en cas d'échec
