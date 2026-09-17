"""
Tests de la réessai automatique en cas de limite de fréquence dépassée
(429) — indispensable pour l'analyse en lot, où plusieurs cibles sont
traitées en succession rapide.
"""
from unittest.mock import patch, MagicMock

from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-ratelimit@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


# ---------- Détection d'une erreur de limite de fréquence ----------

def test_is_rate_limit_error_detects_status_code_429():
    from app.api.routes.prospecting_campaigns import _is_rate_limit_error

    class FakeError(Exception):
        status_code = 429

    assert _is_rate_limit_error(FakeError()) is True


def test_is_rate_limit_error_detects_message_text():
    from app.api.routes.prospecting_campaigns import _is_rate_limit_error

    assert _is_rate_limit_error(Exception("Rate limit exceeded")) is True
    assert _is_rate_limit_error(Exception("429 Too Many Requests")) is True


def test_is_rate_limit_error_ignores_other_errors():
    from app.api.routes.prospecting_campaigns import _is_rate_limit_error

    assert _is_rate_limit_error(Exception("Clé API invalide")) is False


# ---------- Réessai automatique ----------

def test_extract_with_retry_succeeds_after_rate_limit(client):
    from app.api.routes.prospecting_campaigns import _extract_with_retry

    class FakeRateLimitError(Exception):
        status_code = 429

    mock_provider = MagicMock()
    mock_provider.extract_practical_info.side_effect = [FakeRateLimitError("Rate limit exceeded"), "Résultat après réessai"]

    with patch("time.sleep"):  # n'attend pas réellement pendant le test
        result = _extract_with_retry(mock_provider, "texte", "Hôtel Test")

    assert result == "Résultat après réessai"
    assert mock_provider.extract_practical_info.call_count == 2


def test_extract_with_retry_gives_up_after_max_retries(client):
    from app.api.routes.prospecting_campaigns import _extract_with_retry

    class FakeRateLimitError(Exception):
        status_code = 429

    mock_provider = MagicMock()
    mock_provider.extract_practical_info.side_effect = FakeRateLimitError("Rate limit exceeded")

    with patch("time.sleep"):
        try:
            _extract_with_retry(mock_provider, "texte", "Hôtel Test", max_retries=2)
            assert False, "aurait dû lever une exception"
        except FakeRateLimitError:
            pass

    assert mock_provider.extract_practical_info.call_count == 3  # tentative initiale + 2 réessais


def test_extract_with_retry_never_retries_non_rate_limit_errors(client):
    """Une erreur non liée au quota (ex. clé invalide) ne doit jamais être réessayée inutilement."""
    from app.api.routes.prospecting_campaigns import _extract_with_retry

    mock_provider = MagicMock()
    mock_provider.extract_practical_info.side_effect = Exception("Clé API invalide")

    with patch("time.sleep") as mock_sleep:
        try:
            _extract_with_retry(mock_provider, "texte", "Hôtel Test")
            assert False, "aurait dû lever une exception"
        except Exception:
            pass

    assert mock_provider.extract_practical_info.call_count == 1  # aucun réessai
    mock_sleep.assert_not_called()


# ---------- Intégration : analyse d'une cible avec limite de fréquence ----------

def test_analyze_target_succeeds_after_transient_rate_limit(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test quota", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom,site_internet\nHôtel Quota,https://hotel-quota.fr\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()[0]

    class FakeRateLimitError(Exception):
        status_code = 429

    with patch("app.core.website_fetch.fetch_website_text", return_value="Contenu du site."):
        with patch("app.api.routes.prospecting_campaigns._get_analysis_provider") as mock_get_provider:
            mock_provider = MagicMock()
            mock_provider.extract_practical_info.side_effect = [FakeRateLimitError("Rate limit exceeded"), "Résumé après réessai."]
            mock_get_provider.return_value = mock_provider

            with patch("time.sleep"):
                response = client.post(
                    f"/admin/prospecting-campaigns/{campaign['id']}/targets/{target['id']}/analyze", headers=admin_headers
                )

    assert response.json()["success"] is True
    targets = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()
    assert "Résumé après réessai" in targets[0]["extracted_info"]
