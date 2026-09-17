"""
Newsletter interne (Super Admin uniquement, section growth/prospection) —
articles envoyés par email aux abonnés, avec un CTA vers la démo (le même
mécanisme que le widget "Testez-moi" de la landing page) et un vrai
désabonnement (obligatoire pour toute communication marketing récurrente,
pas seulement une bonne pratique).
"""
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_super_admin
from app.models.user import User
from app.models.newsletter import NewsletterSubscriber, NewsletterArticle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/newsletter", tags=["newsletter"])
public_router = APIRouter(prefix="/public/newsletter", tags=["newsletter-public"])


# ---------- Schémas ----------

class ArticleCreate(BaseModel):
    title: str
    content: str
    cta_text: str = "Tester l'agent vocal"
    cta_url: str | None = None


class ArticleUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    cta_text: str | None = None
    cta_url: str | None = None


class ArticleOut(BaseModel):
    id: uuid.UUID
    title: str
    content: str
    cta_text: str
    cta_url: str | None
    status: str
    sent_at: datetime | None
    recipients_count: str | None
    created_at: datetime

    class Config:
        from_attributes = True


class SubscriberOut(BaseModel):
    id: uuid.UUID
    email: str
    first_name: str | None
    source: str | None
    subscribed_at: datetime
    unsubscribed_at: datetime | None
    is_active: bool

    class Config:
        from_attributes = True


class SubscriberCreate(BaseModel):
    email: str
    first_name: str | None = None


class ImportFromProspectingResult(BaseModel):
    added: int
    already_present: int
    skipped_no_email: int


class SendResult(BaseModel):
    sent: int
    failed: int


# ---------- Articles ----------

@router.post("/articles", response_model=ArticleOut)
def create_article(payload: ArticleCreate, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    article = NewsletterArticle(**payload.model_dump())
    db.add(article)
    db.commit()
    db.refresh(article)
    return article


@router.get("/articles", response_model=list[ArticleOut])
def list_articles(db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    return db.query(NewsletterArticle).order_by(NewsletterArticle.created_at.desc()).all()


@router.patch("/articles/{article_id}", response_model=ArticleOut)
def update_article(
    article_id: uuid.UUID, payload: ArticleUpdate, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)
):
    article = db.query(NewsletterArticle).filter(NewsletterArticle.id == article_id).first()
    if not article:
        raise HTTPException(status_code=404, detail="Article introuvable")
    if article.status == "sent":
        raise HTTPException(status_code=400, detail="Un article déjà envoyé ne peut plus être modifié.")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(article, field, value)
    db.commit()
    db.refresh(article)
    return article


@router.delete("/articles/{article_id}")
def delete_article(article_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    article = db.query(NewsletterArticle).filter(NewsletterArticle.id == article_id).first()
    if not article:
        raise HTTPException(status_code=404, detail="Article introuvable")
    db.delete(article)
    db.commit()
    return {"deleted": True}


@router.post("/articles/{article_id}/send", response_model=SendResult)
def send_article(article_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    """
    Envoi RÉEL à tous les abonnés actifs — jamais automatique, toujours un
    geste explicite. Chaque email est personnalisé avec le lien de
    désabonnement propre à cet abonné (jamais un lien générique).
    """
    import time

    article = db.query(NewsletterArticle).filter(NewsletterArticle.id == article_id).first()
    if not article:
        raise HTTPException(status_code=404, detail="Article introuvable")
    if article.status == "sent":
        raise HTTPException(status_code=400, detail="Cet article a déjà été envoyé.")

    subscribers = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.unsubscribed_at.is_(None)).all()
    if not subscribers:
        raise HTTPException(status_code=400, detail="Aucun abonné actif — rien à envoyer.")

    from app.core.config import settings
    from app.providers.email.mock import MockEmailProvider
    from app.core.newsletter_email_html import build_newsletter_email_html

    provider = MockEmailProvider(
        host=settings.smtp_host, port=settings.smtp_port, from_email=settings.smtp_from_email,
        from_name=settings.smtp_from_name or None, username=settings.smtp_username or None, password=settings.smtp_password or None,
    )
    cta_url = article.cta_url or settings.frontend_base_url or "https://callbox-ai.com"

    sent, failed = 0, 0
    for i, subscriber in enumerate(subscribers):
        if i > 0:
            time.sleep(0.4)  # espace les envois, pour rester raisonnable vis-à-vis du fournisseur SMTP
        unsubscribe_url = f"{settings.public_base_url.rstrip('/')}/public/newsletter/unsubscribe/{subscriber.unsubscribe_token}"
        html_body = build_newsletter_email_html(article.title, article.content, article.cta_text, cta_url, unsubscribe_url)
        try:
            provider.send(to_email=subscriber.email, subject=article.title, body=article.content, html_body=html_body)
            sent += 1
        except Exception:
            logger.exception("Échec de l'envoi de la newsletter à %s", subscriber.email)
            failed += 1

    article.status = "sent"
    article.sent_at = datetime.utcnow()
    article.recipients_count = str(sent)
    db.commit()

    return SendResult(sent=sent, failed=failed)


# ---------- Abonnés ----------

@router.get("/subscribers", response_model=list[SubscriberOut])
def list_subscribers(db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    return db.query(NewsletterSubscriber).order_by(NewsletterSubscriber.subscribed_at.desc()).all()


@router.post("/subscribers", response_model=SubscriberOut)
def create_subscriber(payload: SubscriberCreate, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    existing = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Cette adresse est déjà abonnée.")

    subscriber = NewsletterSubscriber(email=payload.email, first_name=payload.first_name, source="manual")
    db.add(subscriber)
    db.commit()
    db.refresh(subscriber)
    return subscriber


@router.delete("/subscribers/{subscriber_id}")
def delete_subscriber(subscriber_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    subscriber = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.id == subscriber_id).first()
    if not subscriber:
        raise HTTPException(status_code=404, detail="Abonné introuvable")
    db.delete(subscriber)
    db.commit()
    return {"deleted": True}


@router.post("/subscribers/import-from-prospecting", response_model=ImportFromProspectingResult)
def import_from_prospecting(db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    """
    Geste explicite (jamais automatique) : ajoute à la newsletter toutes
    les adresses email connues parmi les cibles de prospection, pas déjà
    abonnées. Point d'attention (section 42/43) : ces adresses ont été
    collectées pour un objectif précis (démonstration ponctuelle) —
    l'inscription à une newsletter récurrente est un acte distinct, à ne
    déclencher que consciemment, jamais en silence.
    """
    from app.models.prospecting_campaign import ProspectingTarget

    targets_with_email = db.query(ProspectingTarget).filter(ProspectingTarget.email.isnot(None)).all()
    existing_emails = {s.email for s in db.query(NewsletterSubscriber.email).all()}

    added, already_present, skipped = 0, 0, 0
    for target in targets_with_email:
        if not target.email:
            skipped += 1
            continue
        if target.email in existing_emails:
            already_present += 1
            continue
        db.add(NewsletterSubscriber(email=target.email, source="prospecting_import"))
        existing_emails.add(target.email)
        added += 1

    db.commit()
    return ImportFromProspectingResult(added=added, already_present=already_present, skipped_no_email=skipped)


# ---------- Désabonnement public ----------

@public_router.get("/unsubscribe/{token}")
def unsubscribe(token: str, db: Session = Depends(get_db)):
    """
    Endpoint public (aucune authentification) — le lien présent dans
    chaque email envoyé. Idempotent : redemander le désabonnement d'une
    adresse déjà désabonnée ne provoque jamais d'erreur.
    """
    subscriber = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.unsubscribe_token == token).first()
    if not subscriber:
        raise HTTPException(status_code=404, detail="Lien de désabonnement invalide ou déjà utilisé.")

    if subscriber.unsubscribed_at is None:
        subscriber.unsubscribed_at = datetime.utcnow()
        db.commit()

    return {"unsubscribed": True, "email": subscriber.email}
