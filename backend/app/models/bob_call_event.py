"""
Trace, dans l'ordre, les outils du contrat Bob appelés pendant un appel
("Chez Bob" : rechercher_biens, fiche_bien, creneaux, prendre_rdv,
fiche_projet, accord_rappel, message_agence — jamais contexte_appel, qui
n'est pas un outil du contrat). Sert à reconstruire, à la fin de l'appel,
le champ `outils` (liste ordonnée) et `projet` (dernière valeur de
fiche_projet) exigés par FinAppel — on ne les avait nulle part ailleurs.

Enregistré AVANT l'appel à Bob (voir tool_proxy dans bob_integration.py),
pour refléter les outils réellement appelés par l'agent, même si la requête
vers Bob échoue ensuite (timeout, etc.) — c'est ce que l'agent a fait qui
compte ici, pas si Bob a répondu.
"""
from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, Integer, String

from app.core.database import Base


class BobCallEvent(Base):
    __tablename__ = "bob_call_events"

    id = Column(Integer, primary_key=True)
    provider_call_id = Column(String, nullable=False, index=True)
    outil = Column(String, nullable=False)
    arguments = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
