"""
Tests de l'extraction automatique d'adresse email depuis le contenu d'un
site web (section prospection) — l'export Atout France n'en fournit
jamais, le contenu du site est de toute façon déjà récupéré pour l'analyse.
"""
from unittest.mock import patch, MagicMock

from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-emailextract@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


# ---------- extract_email_from_text : la fonction elle-même ----------

def test_extract_email_finds_plausible_address():
    from app.core.website_fetch import extract_email_from_text

    text = "Bienvenue sur notre site.\nContactez-nous : contact@hotel-exemple.fr\nMerci de votre visite."
    assert extract_email_from_text(text) == "contact@hotel-exemple.fr"


def test_extract_email_returns_none_when_absent():
    from app.core.website_fetch import extract_email_from_text

    assert extract_email_from_text("Aucune adresse ici, juste du texte.") is None


def test_extract_email_filters_out_technical_domains():
    from app.core.website_fetch import extract_email_from_text

    text = "Erreur suivie par tracker@sentry.io\nContact réel : reservation@hotel-vrai.fr"
    assert extract_email_from_text(text) == "reservation@hotel-vrai.fr"


def test_extract_email_filters_placeholder_addresses():
    from app.core.website_fetch import extract_email_from_text

    text = "Exemple : nom@example.com — pas une vraie adresse."
    assert extract_email_from_text(text) is None


def test_extract_email_strips_trailing_punctuation():
    from app.core.website_fetch import extract_email_from_text

    text = "Notre email est contact@hotel-test.fr."
    assert extract_email_from_text(text) == "contact@hotel-test.fr"


# ---------- Intégration : l'analyse renseigne bien l'email de la cible ----------

def test_analyze_target_fills_missing_email(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test extraction email", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,site_internet\nHôtel Sans Email,https://hotel-sans-email.fr\n", "text/csv")},
        headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    assert target["email"] is None

    with patch("app.core.website_fetch.fetch_website_text", return_value="Contactez-nous : reservation@hotel-sans-email.fr"):
        with patch("app.api.routes.prospecting_campaigns._get_analysis_provider") as mock_get_provider:
            mock_provider = MagicMock()
            mock_provider.extract_practical_info.return_value = "Résumé généré."
            mock_get_provider.return_value = mock_provider

            client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/analyze", headers=admin_headers)

    updated = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    assert updated["email"] == "reservation@hotel-sans-email.fr"


def test_analyze_target_never_overwrites_existing_email(client):
    """Test central : un email déjà connu (importé ou saisi manuellement) n'est jamais écrasé."""
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test préservation email", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,site_internet,email\nHôtel Avec Email,https://hotel-avec-email.fr,deja-connu@hotel.fr\n", "text/csv")},
        headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]

    with patch("app.core.website_fetch.fetch_website_text", return_value="Contact : autre-adresse@hotel-avec-email.fr"):
        with patch("app.api.routes.prospecting_campaigns._get_analysis_provider") as mock_get_provider:
            mock_provider = MagicMock()
            mock_provider.extract_practical_info.return_value = "Résumé généré."
            mock_get_provider.return_value = mock_provider

            client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/analyze", headers=admin_headers)

    updated = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    assert updated["email"] == "deja-connu@hotel.fr"  # jamais remplacé


def test_analyze_target_leaves_email_empty_when_none_found_on_site(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test aucun email", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,site_internet\nHôtel Sans Trace,https://hotel-sans-trace.fr\n", "text/csv")},
        headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]

    with patch("app.core.website_fetch.fetch_website_text", return_value="Aucune adresse email visible sur cette page."):
        with patch("app.api.routes.prospecting_campaigns._get_analysis_provider") as mock_get_provider:
            mock_provider = MagicMock()
            mock_provider.extract_practical_info.return_value = "Résumé généré."
            mock_get_provider.return_value = mock_provider

            client.post(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/analyze", headers=admin_headers)

    updated = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]
    assert updated["email"] is None
