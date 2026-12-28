"""
Agence immobilière Bob (contrat bob-callboxai-openapi-v1.yaml, v1.0 du
28/12/2026) : CallBoxAI fait la VOIX et la LIGNE en débordement d'appels
entrants pour une agence gérée par Bob (données et espace agence restent
chez Bob — "pas de second CRM ni de second agenda").

Une BobAgency est créée/mise à jour de façon idempotente par Bob via
PUT /api/bob/agences/{agence_id}, jamais par un utilisateur CallBoxAI
directement. organization_id/agent_id pointent vers une Organization/Agent
CallBoxAI "normaux" (créés ici à la première activation) — c'est ce qui
permet de réutiliser tel quel tout le provisionnement Retell existant
(provision_agent), sans dupliquer cette logique.
"""
import uuid
from datetime import datetime

from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, Boolean, JSON

from app.core.database import Base
from app.models.distributor import GUID


class BobAgency(Base):
    __tablename__ = "bob_agencies"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)

    # Identifiant Bob de l'agence (agence_id du contrat) — jamais deviné,
    # toujours fourni par Bob. Unique : une BobAgency par agence Bob.
    agence_id = Column(String, nullable=False, unique=True, index=True)

    # Organisation/Agent CallBoxAI "normaux" créés à la première activation
    # (un par agence — jamais partagés entre agences Bob, contrairement à
    # l'organisation unique de démonstration de la prospection).
    organization_id = Column(GUID(), ForeignKey("organizations.id"), nullable=False)
    agent_id = Column(GUID(), ForeignKey("agents.id"), nullable=True)

    # Dernière Activation reçue de Bob (section "Activation" du contrat),
    # conservée telle quelle pour reconstruire le contexte à tout moment
    # (nom affiché, ville, horaires, fuseau, transfert, plafond, voix) sans
    # avoir à redemander à Bob.
    nom_affiche = Column(String, nullable=False)
    ville = Column(String, nullable=True)
    horaires = Column(JSON, nullable=True)  # liste de {jour, debut, fin}
    transfert_numero = Column(String, nullable=True)
    transfert_plages = Column(JSON, nullable=True)
    plafond_minutes_mois = Column(Integer, nullable=False, default=300)
    voix = Column(String, nullable=True, default="fr_marie_neutral")

    # Statut ACTIF | EN_PREPARATION | COUPE (schéma ActivationReponse) —
    # EN_PREPARATION tant que numero_renvoi n'est pas encore attribué (la
    # ligne SIP OVH se provisionne manuellement pour l'instant, voir
    # app.providers.telephony.ovh_provider).
    statut = Column(String, nullable=False, default="EN_PREPARATION")
    actif = Column(Boolean, nullable=False, default=True)

    # Numéro vers lequel l'agence renvoie ses appels (E.164) — attribué une
    # fois pour toutes, reste le même tant que l'agence ne coupe pas l'agent
    # plus de 30 jours (coupe_le ci-dessous).
    numero_renvoi = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # Renseigné par DELETE /agences/{agence_id} — le numéro n'est libéré
    # (et les transcriptions effacées) que 30 jours après cette date, jamais
    # géré automatiquement ici tant que la tâche planifiée correspondante
    # n'existe pas (voir purge_old_calls.py pour le même principe sur Call).
    coupe_le = Column(DateTime, nullable=True)
