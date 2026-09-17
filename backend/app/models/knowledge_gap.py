"""
Questions sans réponse (section 10/42 — intelligence assistée) — l'agent
signale en direct, pendant l'appel, chaque question à laquelle il n'a pas
su répondre faute d'information dans sa base de connaissances. Le client
peut ensuite consulter ces questions et enrichir sa base en conséquence —
un apprentissage assisté, jamais automatique.
"""
import uuid
from datetime import datetime

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Boolean

from app.core.database import Base
from app.models.distributor import GUID


class KnowledgeGap(Base):
    __tablename__ = "knowledge_gaps"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    organization_id = Column(GUID(), ForeignKey("organizations.id"), nullable=False)
    agent_id = Column(GUID(), ForeignKey("agents.id"), nullable=True)
    call_id = Column(GUID(), ForeignKey("calls.id"), nullable=True)

    question = Column(Text, nullable=False)
    resolved = Column(Boolean, default=False)
    resolved_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
