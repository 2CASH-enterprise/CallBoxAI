"""
Newsletter interne (Super Admin uniquement, jamais visible des clients) —
articles envoyés par email, avec un vrai mécanisme de désabonnement
(obligatoire pour toute communication marketing récurrente).
"""
import secrets
import uuid
from datetime import datetime

from sqlalchemy import Column, String, Text, DateTime, Boolean

from app.core.database import Base
from app.models.distributor import GUID


def _generate_unsubscribe_token() -> str:
    return secrets.token_urlsafe(24)


class NewsletterSubscriber(Base):
    __tablename__ = "newsletter_subscribers"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    email = Column(String, nullable=False, unique=True)
    first_name = Column(String, nullable=True)
    source = Column(String, nullable=True)  # ex. "prospecting_import", "manual"

    subscribed_at = Column(DateTime, default=datetime.utcnow)
    unsubscribed_at = Column(DateTime, nullable=True)
    unsubscribe_token = Column(String, nullable=False, unique=True, default=_generate_unsubscribe_token)

    @property
    def is_active(self) -> bool:
        return self.unsubscribed_at is None


class NewsletterArticle(Base):
    __tablename__ = "newsletter_articles"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    title = Column(String, nullable=False)
    content = Column(Text, nullable=False)  # texte, converti en paragraphes HTML à l'envoi
    cta_text = Column(String, default="Tester l'agent vocal")
    cta_url = Column(String, nullable=True)  # vide = renvoie vers la landing page (widget de démo déjà présent)

    status = Column(String, default="draft")  # "draft" | "sent"
    sent_at = Column(DateTime, nullable=True)
    recipients_count = Column(String, nullable=True)  # nombre d'abonnés au moment de l'envoi, conservé comme trace

    created_at = Column(DateTime, default=datetime.utcnow)
