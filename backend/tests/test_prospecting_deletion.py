"""
Tests de la suppression de campagne/cible (outil interne de prospection) —
nettoyage des lots de test avant un vrai lancement.
"""
from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-deletion@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


def test_delete_campaign_removes_campaign_and_targets(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test suppression", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel A\nHôtel B\n", "text/csv")}, headers=admin_headers,
    )

    response = client.delete(f"/admin/prospecting-campaigns/{campaign['id']}", headers=admin_headers)
    body = response.json()
    assert body["deleted"] is True
    assert body["targets_deleted"] == 2

    campaigns = client.get("/admin/prospecting-campaigns", headers=admin_headers).json()
    assert not any(c["id"] == campaign["id"] for c in campaigns)


def test_delete_nonexistent_campaign_returns_404(client):
    import uuid as uuid_module

    admin_headers = get_super_admin_headers(client)
    response = client.delete(f"/admin/prospecting-campaigns/{uuid_module.uuid4()}", headers=admin_headers)
    assert response.status_code == 404


def test_delete_campaign_requires_super_admin(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns", json={"name": "Test", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()

    response = client.delete(f"/admin/prospecting-campaigns/{campaign['id']}")
    assert response.status_code == 401


def test_delete_single_target(client):
    admin_headers = get_super_admin_headers(client)
    campaign = client.post(
        "/admin/prospecting-campaigns", json={"name": "Test", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel Doublon\nHôtel Gardé\n", "text/csv")}, headers=admin_headers,
    )
    targets = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()
    to_delete = next(t for t in targets if t["company_name"] == "Hôtel Doublon")

    response = client.delete(f"/admin/prospecting-campaigns/{campaign['id']}/targets/{to_delete['id']}", headers=admin_headers)
    assert response.json()["deleted"] is True

    remaining = client.get(f"/admin/prospecting-campaigns/{campaign['id']}/targets", headers=admin_headers).json()
    assert len(remaining) == 1
    assert remaining[0]["company_name"] == "Hôtel Gardé"


def test_delete_target_from_wrong_campaign_returns_404(client):
    admin_headers = get_super_admin_headers(client)
    campaign_a = client.post(
        "/admin/prospecting-campaigns", json={"name": "A", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()
    campaign_b = client.post(
        "/admin/prospecting-campaigns", json={"name": "B", "sector": "hôtellerie", "agent_template_key": "hotellerie"}, headers=admin_headers
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign_a['id']}/import",
        files={"file": ("cibles.csv", "nom\nHôtel A\n", "text/csv")}, headers=admin_headers,
    )
    target = client.get(f"/admin/prospecting-campaigns/{campaign_a['id']}/targets", headers=admin_headers).json()[0]

    response = client.delete(f"/admin/prospecting-campaigns/{campaign_b['id']}/targets/{target['id']}", headers=admin_headers)
    assert response.status_code == 404
