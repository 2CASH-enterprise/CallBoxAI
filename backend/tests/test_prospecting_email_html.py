"""
Tests de la version HTML de l'email de prospection — mise en page soignée,
générée à partir du texte brut relu par le Super Admin, jamais stockée
séparément.
"""
from unittest.mock import patch


def test_build_html_email_includes_company_name_and_cta():
    from app.core.prospecting_email_html import build_html_email

    html = build_html_email("Hôtel Test", "Bonjour,\n\nContenu du message.", "https://callbox-ai.com/demo/hotel-test-abc123")

    assert "Hôtel Test" in html
    assert "https://callbox-ai.com/demo/hotel-test-abc123" in html
    assert "Votre réceptionniste IA est prêt" in html


def test_build_html_email_escapes_html_special_characters():
    """Sécurité (section 24) : un nom d'entreprise avec des caractères spéciaux ne doit jamais casser le HTML."""
    from app.core.prospecting_email_html import build_html_email

    html = build_html_email("Hôtel <Test> & Spa", "Contenu.", "https://callbox-ai.com/demo/test")

    assert "<Test>" not in html  # jamais injecté tel quel
    assert "&lt;Test&gt;" in html or "&amp;lt;" in html  # correctement échappé


def test_build_html_email_converts_paragraphs():
    from app.core.prospecting_email_html import build_html_email

    html = build_html_email("Hôtel Test", "Premier paragraphe.\n\nSecond paragraphe.", "https://callbox-ai.com/demo/test")

    assert html.count("<p ") >= 2


def test_build_html_email_reflects_edited_body():
    """Le HTML doit refléter fidèlement une version éditée, pas un contenu généré séparément."""
    from app.core.prospecting_email_html import build_html_email

    html = build_html_email("Hôtel Test", "Message totalement personnalisé et inhabituel.", "https://callbox-ai.com/demo/test")

    assert "Message totalement personnalisé et inhabituel." in html


# ---------- Intégration : l'endpoint d'envoi transmet bien le HTML ----------

def get_super_admin_headers(client):
    from tests.conftest import auth_headers

    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-htmlemail@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


def test_send_email_passes_html_body_to_provider(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test HTML", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,email\nHôtel HTML,contact@hotel-html.fr\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    client.patch(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}",
        json={"extracted_info": "Check-in 14h.", "status": "analyzed"}, headers=admin_headers,
    )
    target = client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/create-agent",
        json={"name": "Agent test", "system_prompt": "Tu es l'accueil.", "category": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/prepare-email",
        json={}, headers=admin_headers,
    )

    with patch("app.providers.email.mock.MockEmailProvider.send") as mock_send:
        client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/send-email", headers=admin_headers)

    call_kwargs = mock_send.call_args.kwargs
    assert call_kwargs["html_body"] is not None
    assert "Hôtel HTML" in call_kwargs["html_body"]
