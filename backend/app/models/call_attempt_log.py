"""
Journal des tentatives d'appel sortant (section 42/43) — sert UNIQUEMENT à
faire respecter la limite réglementaire française de 4 appels (tentative
comprise, réussie ou non) par consommateur sur une fenêtre glissante de 30
jours, pour un même professionnel (article R.223-2 du Code de la
consommation, décret n°2026-662 du 23 juillet 2026).

Distinct du modèle Call : une tentative est journalisée ICI dès que le
Compliance Check l'autorise, que l'appel aboutisse ou non — alors que Call,
en mode Mock, n'est créé que pour un appel effectivement "complété" (section
40.3), ce qui ne suffirait pas à compter les tentatives sans réponse exigées
par cette règle.
"""
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey

from app.core.database import Base
from app.models.distributor import GUID


class CallAttemptLog(Base):
    __tablename__ = "call_attempt_logs"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    organization_id = Column(GUID(), ForeignKey("organizations.id"), nullable=False)
    contact_id = Column(GUID(), ForeignKey("contacts.id"), nullable=False)
    campaign_id = Column(GUID(), ForeignKey("campaigns.id"), nullable=True)
    attempted_at = Column(DateTime, default=datetime.utcnow)
