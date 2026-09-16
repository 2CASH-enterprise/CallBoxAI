"""
Appel de démo public depuis la landing page (section 1 du cahier des
charges — vitrine commerciale). Contrairement à toutes les autres routes,
celle-ci n'est PAS protégée par organization_id/JWT : n'importe quel
visiteur du site peut la déclencher, sans compte. Elle déclenche un VRAI
appel téléphonique payant — d'où la limite anti-abus stricte (section 29).
"""
import logging
import re
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.demo_call_log import DemoCallLog

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/public", tags=["public"])

PHONE_REGEX = re.compile(r"^\+?[0-9]{8,15}$")
DAILY_LIMIT_PER_PHONE = 1


class DemoCallRequest(BaseModel):
    phone_number: str
    target_slug: str | None = None  # section prospection : cible l'agent précis de cette cible, sinon l'agent générique


class DemoCallResult(BaseModel):
    success: bool
    message: str


class PublicTargetInfo(BaseModel):
    company_name: str
    sector: str


def _clean_phone(raw: str) -> str:
    return re.sub(r"[\s\-.()]", "", raw.strip())


@router.get("/demo/{slug}", response_model=PublicTargetInfo)
def get_public_target_info(slug: str, db: Session = Depends(get_db)):
    """
    Informations affichées sur la page de démo personnalisée d'une cible
    (outil interne de prospection) — jamais de donnée sensible, seulement
    ce qui est nécessaire pour personnaliser l'accueil ("Votre réceptionniste
    IA est prêt, [Nom de l'hôtel]").
    """
    from app.models.prospecting_campaign import ProspectingTarget, ProspectingCampaign, advance_target_status

    target = db.query(ProspectingTarget).filter(ProspectingTarget.demo_page_slug == slug).first()
    if not target or not target.demo_agent_id:
        raise HTTPException(status_code=404, detail="Cette page de démo n'existe pas ou n'est plus disponible.")

    # Signal de suivi (section prospection) : visiter la page confirme à la
    # fois le clic depuis l'email ET la visite — une seule requête, jamais
    # de recul si un statut plus avancé existe déjà (advance_target_status).
    if advance_target_status(target, "page_visited"):
        db.commit()

    campaign = db.query(ProspectingCampaign).filter(ProspectingCampaign.id == target.campaign_id).first()
    return PublicTargetInfo(company_name=target.company_name, sector=campaign.sector if campaign else "")


@router.get("/track/open/{target_id}")
def track_email_opened(target_id: str, db: Session = Depends(get_db)):
    """
    Pixel de suivi invisible (1x1, section prospection) — embarqué dans le
    HTML de l'email, déclenché quand le client mail charge les images.
    Signal approximatif par nature (beaucoup de clients bloquent les images
    par défaut) : une absence de déclenchement ne prouve jamais que l'email
    n'a pas été lu. Résilience (section 29) : cette route ne doit JAMAIS
    échouer visiblement — l'image transparente est renvoyée même si le
    suivi lui-même échoue en coulisses.
    """
    import uuid as uuid_module
    from fastapi.responses import Response

    TRANSPARENT_PIXEL = bytes.fromhex(
        "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
    )

    try:
        from app.models.prospecting_campaign import ProspectingTarget, advance_target_status

        target = db.query(ProspectingTarget).filter(ProspectingTarget.id == uuid_module.UUID(target_id)).first()
        if target and advance_target_status(target, "opened"):
            db.commit()
    except Exception:
        logger.exception("Échec du suivi d'ouverture d'email pour la cible %s", target_id)

    return Response(content=TRANSPARENT_PIXEL, media_type="image/gif")


@router.post("/demo-call", response_model=DemoCallResult)
def request_demo_call(payload: DemoCallRequest, db: Session = Depends(get_db)):
    phone = _clean_phone(payload.phone_number)
    if not PHONE_REGEX.match(phone):
        raise HTTPException(status_code=400, detail="Numéro de téléphone invalide (format international attendu).")

    since = datetime.utcnow() - timedelta(hours=24)
    recent_count = db.query(DemoCallLog).filter(
        DemoCallLog.phone_number == phone, DemoCallLog.created_at >= since
    ).count()
    if recent_count >= DAILY_LIMIT_PER_PHONE:
        raise HTTPException(
            status_code=429,
            detail="Ce numéro a déjà testé la démo aujourd'hui — réessayez demain, ou contactez-nous directement.",
        )

    # Résout l'agent Retell à appeler : celui de la cible précise (section
    # prospection) si un slug est transmis, sinon l'agent générique de la
    # landing page (comportement existant, inchangé).
    retell_agent_id = settings.demo_agent_retell_id
    target = None
    if payload.target_slug:
        from app.models.prospecting_campaign import ProspectingTarget
        from app.models.agent import Agent

        target = db.query(ProspectingTarget).filter(ProspectingTarget.demo_page_slug == payload.target_slug).first()
        if not target or not target.demo_agent_id:
            raise HTTPException(status_code=404, detail="Cette page de démo n'existe pas ou n'est plus disponible.")
        agent = db.query(Agent).filter(Agent.id == target.demo_agent_id).first()
        if not agent or not agent.retell_agent_id:
            raise HTTPException(status_code=503, detail="L'agent de démo de cet établissement n'est pas encore prêt.")
        retell_agent_id = agent.retell_agent_id

    if not retell_agent_id or not settings.demo_from_number:
        logger.warning("Appel de démo demandé mais aucun agent Retell/DEMO_FROM_NUMBER disponible")
        raise HTTPException(status_code=503, detail="La démo n'est pas disponible pour le moment, réessayez plus tard.")

    try:
        from app.providers.voice.retell_provider import RetellProvider

        provider = RetellProvider(api_key=settings.retell_api_key, agent_id=retell_agent_id)
        provider.create_phone_call(to_number=phone, from_number=settings.demo_from_number)
    except Exception:
        logger.exception("Échec du déclenchement de l'appel de démo pour %s", phone)
        raise HTTPException(status_code=502, detail="Échec du déclenchement de l'appel, réessayez dans un instant.")

    db.add(DemoCallLog(phone_number=phone))

    if target:
        from app.models.prospecting_campaign import advance_target_status

        advance_target_status(target, "called")

    db.commit()

    return DemoCallResult(success=True, message="Vous allez recevoir un appel dans quelques instants !")
