"""
Tests de la newsletter interne (Super Admin uniquement) — articles, abonnés,
import depuis la prospection, envoi avec désabonnement.
"""
from unittest.mock import patch

from tests.conftest import auth_headers


def get_super_admin_headers(client):
    response = client.post(
        "/auth/bootstrap-super-admin",
        json={"email": "superadmin-newsletter@example.com", "password": "TestPassword123", "full_name": "Admin Test"},
    )
    token = response.json()["access_token"]
    return auth_headers(token)


# ---------- Articles ----------

def test_create_article_requires_super_admin(client):
    response = client.post("/admin/newsletter/articles", json={"title": "Test", "content": "Contenu"})
    assert response.status_code == 401


def test_create_and_list_articles(client):
    admin_headers = get_super_admin_headers(client)
    response = client.post(
        "/admin/newsletter/articles", json={"title": "Nouveauté", "content": "Voici du contenu."}, headers=admin_headers
    )
    body = response.json()
    assert body["status"] == "draft"
    assert body["cta_text"] == "Tester l'agent vocal"

    articles = client.get("/admin/newsletter/articles", headers=admin_headers).json()
    assert len(articles) == 1


def test_update_draft_article(client):
    admin_headers = get_super_admin_headers(client)
    article = client.post(
        "/admin/newsletter/articles", json={"title": "Brouillon", "content": "Texte"}, headers=admin_headers
    ).json()

    response = client.patch(
        f"/admin/newsletter/articles/{article['id']}", json={"title": "Titre corrigé"}, headers=admin_headers
    )
    assert response.json()["title"] == "Titre corrigé"


def test_delete_article(client):
    admin_headers = get_super_admin_headers(client)
    article = client.post(
        "/admin/newsletter/articles", json={"title": "À supprimer", "content": "Texte"}, headers=admin_headers
    ).json()

    response = client.delete(f"/admin/newsletter/articles/{article['id']}", headers=admin_headers)
    assert response.json()["deleted"] is True


# ---------- Abonnés ----------

def test_create_subscriber(client):
    admin_headers = get_super_admin_headers(client)
    response = client.post(
        "/admin/newsletter/subscribers", json={"email": "test@exemple.fr"}, headers=admin_headers
    )
    body = response.json()
    assert body["is_active"] is True
    assert body["unsubscribed_at"] is None


def test_create_subscriber_rejects_duplicate_email(client):
    admin_headers = get_super_admin_headers(client)
    client.post("/admin/newsletter/subscribers", json={"email": "doublon@exemple.fr"}, headers=admin_headers)

    response = client.post("/admin/newsletter/subscribers", json={"email": "doublon@exemple.fr"}, headers=admin_headers)
    assert response.status_code == 400


def test_delete_subscriber(client):
    admin_headers = get_super_admin_headers(client)
    subscriber = client.post(
        "/admin/newsletter/subscribers", json={"email": "asupprimer@exemple.fr"}, headers=admin_headers
    ).json()

    response = client.delete(f"/admin/newsletter/subscribers/{subscriber['id']}", headers=admin_headers)
    assert response.json()["deleted"] is True


# ---------- Import depuis la prospection ----------

def _create_prospecting_target_with_email(client, admin_headers, email):
    campaign = client.post(
        "/admin/prospecting-campaigns",
        json={"name": "Test import newsletter", "sector": "hôtellerie", "agent_template_key": "hotellerie"},
        headers=admin_headers,
    ).json()
    client.post(
        f"/admin/prospecting-campaigns/{campaign['id']}/import",
        files={"file": ("cibles.csv", f"nom,email\nHôtel Test,{email}\n", "text/csv")}, headers=admin_headers,
    )


def test_import_from_prospecting_adds_new_emails(client):
    admin_headers = get_super_admin_headers(client)
    _create_prospecting_target_with_email(client, admin_headers, "hotel1@exemple.fr")

    response = client.post("/admin/newsletter/subscribers/import-from-prospecting", headers=admin_headers)
    body = response.json()
    assert body["added"] == 1

    subscribers = client.get("/admin/newsletter/subscribers", headers=admin_headers).json()
    assert any(s["email"] == "hotel1@exemple.fr" and s["source"] == "prospecting_import" for s in subscribers)


def test_import_from_prospecting_never_duplicates(client):
    admin_headers = get_super_admin_headers(client)
    _create_prospecting_target_with_email(client, admin_headers, "hotel2@exemple.fr")

    client.post("/admin/newsletter/subscribers/import-from-prospecting", headers=admin_headers)
    response = client.post("/admin/newsletter/subscribers/import-from-prospecting", headers=admin_headers)

    body = response.json()
    assert body["added"] == 0
    assert body["already_present"] == 1


def test_import_from_prospecting_never_overwrites_manual_subscriber(client):
    """Un email déjà abonné manuellement garde sa source d'origine, jamais réécrasée."""
    admin_headers = get_super_admin_headers(client)
    client.post("/admin/newsletter/subscribers", json={"email": "deja-manuel@exemple.fr"}, headers=admin_headers)
    _create_prospecting_target_with_email(client, admin_headers, "deja-manuel@exemple.fr")

    client.post("/admin/newsletter/subscribers/import-from-prospecting", headers=admin_headers)

    subscribers = client.get("/admin/newsletter/subscribers", headers=admin_headers).json()
    match = next(s for s in subscribers if s["email"] == "deja-manuel@exemple.fr")
    assert match["source"] == "manual"


# ---------- Envoi ----------

def test_send_article_requires_active_subscribers(client):
    admin_headers = get_super_admin_headers(client)
    article = client.post(
        "/admin/newsletter/articles", json={"title": "Test", "content": "Contenu"}, headers=admin_headers
    ).json()

    response = client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)
    assert response.status_code == 400


def test_send_article_succeeds_and_marks_as_sent(client):
    admin_headers = get_super_admin_headers(client)
    client.post("/admin/newsletter/subscribers", json={"email": "abonne1@exemple.fr"}, headers=admin_headers)
    article = client.post(
        "/admin/newsletter/articles", json={"title": "Grande nouvelle", "content": "Contenu de l'article."}, headers=admin_headers
    ).json()

    with patch("app.providers.email.mock.MockEmailProvider.send") as mock_send:
        response = client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)

    assert response.json()["sent"] == 1
    mock_send.assert_called_once()

    articles = client.get("/admin/newsletter/articles", headers=admin_headers).json()
    assert articles[0]["status"] == "sent"


def test_send_article_never_sends_to_unsubscribed(client, db_session):
    admin_headers = get_super_admin_headers(client)
    subscriber = client.post(
        "/admin/newsletter/subscribers", json={"email": "desabonne@exemple.fr"}, headers=admin_headers
    ).json()

    from app.models.newsletter import NewsletterSubscriber
    import uuid as uuid_module
    from datetime import datetime

    db_subscriber = db_session.query(NewsletterSubscriber).filter(NewsletterSubscriber.id == uuid_module.UUID(subscriber["id"])).first()
    db_subscriber.unsubscribed_at = datetime.utcnow()
    db_session.commit()

    article = client.post(
        "/admin/newsletter/articles", json={"title": "Test", "content": "Contenu"}, headers=admin_headers
    ).json()

    response = client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)
    assert response.status_code == 400  # aucun abonné actif


def test_send_article_includes_personalized_unsubscribe_link(client):
    admin_headers = get_super_admin_headers(client)
    client.post(
        "/admin/newsletter/subscribers", json={"email": "avecunlien@exemple.fr"}, headers=admin_headers
    )
    article = client.post(
        "/admin/newsletter/articles", json={"title": "Test lien", "content": "Contenu"}, headers=admin_headers
    ).json()

    with patch("app.providers.email.mock.MockEmailProvider.send") as mock_send:
        client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)

    html_body = mock_send.call_args.kwargs["html_body"]
    assert "/public/newsletter/unsubscribe/" in html_body


def test_send_already_sent_article_fails(client):
    admin_headers = get_super_admin_headers(client)
    client.post("/admin/newsletter/subscribers", json={"email": "abonne2@exemple.fr"}, headers=admin_headers)
    article = client.post(
        "/admin/newsletter/articles", json={"title": "Test", "content": "Contenu"}, headers=admin_headers
    ).json()

    with patch("app.providers.email.mock.MockEmailProvider.send"):
        client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)

    response = client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)
    assert response.status_code == 400


def test_update_sent_article_fails(client):
    admin_headers = get_super_admin_headers(client)
    client.post("/admin/newsletter/subscribers", json={"email": "abonne3@exemple.fr"}, headers=admin_headers)
    article = client.post(
        "/admin/newsletter/articles", json={"title": "Test", "content": "Contenu"}, headers=admin_headers
    ).json()

    with patch("app.providers.email.mock.MockEmailProvider.send"):
        client.post(f"/admin/newsletter/articles/{article['id']}/send", headers=admin_headers)

    response = client.patch(f"/admin/newsletter/articles/{article['id']}", json={"title": "Nouveau titre"}, headers=admin_headers)
    assert response.status_code == 400


# ---------- Désabonnement public ----------

def test_unsubscribe_via_public_link(client, db_session):
    admin_headers = get_super_admin_headers(client)
    subscriber = client.post(
        "/admin/newsletter/subscribers", json={"email": "sedesabonner@exemple.fr"}, headers=admin_headers
    ).json()

    # Le token n'est jamais exposé par l'API admin (donnée sensible) — on le récupère en base pour ce test
    from app.models.newsletter import NewsletterSubscriber
    import uuid as uuid_module

    db_subscriber = db_session.query(NewsletterSubscriber).filter(NewsletterSubscriber.id == uuid_module.UUID(subscriber["id"])).first()
    token = db_subscriber.unsubscribe_token

    response = client.get(f"/public/newsletter/unsubscribe/{token}")
    assert response.status_code == 200
    assert response.json()["unsubscribed"] is True

    updated = client.get("/admin/newsletter/subscribers", headers=admin_headers).json()
    match = next(s for s in updated if s["id"] == subscriber["id"])
    assert match["is_active"] is False


def test_unsubscribe_is_idempotent(client, db_session):
    admin_headers = get_super_admin_headers(client)
    subscriber = client.post(
        "/admin/newsletter/subscribers", json={"email": "idempotent@exemple.fr"}, headers=admin_headers
    ).json()

    from app.models.newsletter import NewsletterSubscriber
    import uuid as uuid_module

    db_subscriber = db_session.query(NewsletterSubscriber).filter(NewsletterSubscriber.id == uuid_module.UUID(subscriber["id"])).first()
    token = db_subscriber.unsubscribe_token

    r1 = client.get(f"/public/newsletter/unsubscribe/{token}")
    r2 = client.get(f"/public/newsletter/unsubscribe/{token}")
    assert r1.status_code == 200
    assert r2.status_code == 200  # jamais d'erreur, même en se désabonnant deux fois


def test_unsubscribe_with_invalid_token_returns_404(client):
    response = client.get("/public/newsletter/unsubscribe/token-inexistant-xyz")
    assert response.status_code == 404


def test_unsubscribe_requires_no_authentication(client, db_session):
    """Confirme qu'un lien d'email peut être ouvert sans être connecté."""
    admin_headers = get_super_admin_headers(client)
    subscriber = client.post(
        "/admin/newsletter/subscribers", json={"email": "sansauth@exemple.fr"}, headers=admin_headers
    ).json()

    from app.models.newsletter import NewsletterSubscriber
    import uuid as uuid_module

    db_subscriber = db_session.query(NewsletterSubscriber).filter(NewsletterSubscriber.id == uuid_module.UUID(subscriber["id"])).first()
    token = db_subscriber.unsubscribe_token

    response = client.get(f"/public/newsletter/unsubscribe/{token}")  # sans headers d'authentification
    assert response.status_code == 200
