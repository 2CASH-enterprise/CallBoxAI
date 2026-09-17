"""
Outil interne de prospection Super Admin (section stratégie de croissance —
jamais visible des clients). Générique par secteur : une campagne cible un
secteur (hôtellerie aujourd'hui, centres de formation/cabinets médicaux
demain) et propose le modèle d'agent adapté à un lot de cibles.

Étape 1/N du chantier : socle (campagne, import de cibles). Les étapes
suivantes (analyse de site, création d'agent, page de démo, email) viendront
s'ajouter à ce même modèle, sans le reconstruire.
"""
import csv
import io
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_super_admin
from app.models.user import User
from app.models.prospecting_campaign import ProspectingCampaign, ProspectingTarget, TARGET_STATUSES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/prospecting-campaigns", tags=["prospecting-campaigns"])

MAX_TARGETS_PER_CAMPAIGN = 50

# Alias de colonnes reconnus à l'import — pensés pour accepter directement
# l'export Atout France (NOM COMMERCIAL, ADRESSE, SITE INTERNET...) sans
# renommage manuel préalable.
COMPANY_NAME_ALIASES = {"company_name", "nom", "nom_commercial", "établissement", "etablissement"}
ADDRESS_ALIASES = {"address", "adresse"}
PHONE_ALIASES = {"phone", "telephone", "téléphone"}
WEBSITE_ALIASES = {"website_url", "site_internet", "site internet", "website", "site_web"}
EMAIL_ALIASES = {"email", "mail"}
CONTACT_NAME_ALIASES = {"contact_name", "directeur", "contact", "propriétaire", "proprietaire"}


def _find_column(fieldnames: list[str], aliases: set[str]) -> str | None:
    normalized = {f.strip().lower().replace(" ", "_"): f for f in fieldnames}
    normalized_aliases = {a.replace(" ", "_") for a in aliases}
    for alias in normalized_aliases:
        if alias in normalized:
            return normalized[alias]
    return None


class CampaignCreate(BaseModel):
    name: str
    sector: str
    agent_template_key: str


class CampaignOut(BaseModel):
    id: uuid.UUID
    name: str
    sector: str
    agent_template_key: str
    created_at: datetime
    targets_count: int = 0

    class Config:
        from_attributes = True


class TargetOut(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    company_name: str
    address: str | None
    phone: str | None
    website_url: str | None
    email: str | None
    contact_name: str | None
    status: str
    extracted_info: str | None
    demo_agent_id: uuid.UUID | None
    demo_page_slug: str | None
    email_subject: str | None
    email_body: str | None
    created_at: datetime

    class Config:
        from_attributes = True


class TargetUpdate(BaseModel):
    company_name: str | None = None
    address: str | None = None
    phone: str | None = None
    website_url: str | None = None
    email: str | None = None
    contact_name: str | None = None
    status: str | None = None
    extracted_info: str | None = None
    email_subject: str | None = None
    email_body: str | None = None


class ImportSummary(BaseModel):
    imported: int
    skipped: int
    total_in_campaign: int


def _to_campaign_out(campaign: ProspectingCampaign, targets_count: int) -> CampaignOut:
    return CampaignOut(
        id=campaign.id, name=campaign.name, sector=campaign.sector,
        agent_template_key=campaign.agent_template_key, created_at=campaign.created_at,
        targets_count=targets_count,
    )


@router.post("", response_model=CampaignOut)
def create_campaign(payload: CampaignCreate, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    campaign = ProspectingCampaign(**payload.model_dump())
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return _to_campaign_out(campaign, targets_count=0)


@router.get("", response_model=list[CampaignOut])
def list_campaigns(db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    campaigns = db.query(ProspectingCampaign).order_by(ProspectingCampaign.created_at.desc()).all()
    results = []
    for c in campaigns:
        count = db.query(ProspectingTarget).filter(ProspectingTarget.campaign_id == c.id).count()
        results.append(_to_campaign_out(c, targets_count=count))
    return results


@router.get("/{campaign_id}/targets", response_model=list[TargetOut])
def list_targets(campaign_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    campaign = db.query(ProspectingCampaign).filter(ProspectingCampaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    return db.query(ProspectingTarget).filter(ProspectingTarget.campaign_id == campaign_id).order_by(ProspectingTarget.created_at).all()


@router.post("/{campaign_id}/import", response_model=ImportSummary)
async def import_targets(
    campaign_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_super_admin),
):
    """
    Import CSV d'un lot de cibles — plafonné à 50 par campagne (décision
    validée avec l'utilisateur), pour rester gérable avec la vérification
    humaine à chaque étape du parcours.
    """
    campaign = db.query(ProspectingCampaign).filter(ProspectingCampaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    existing_count = db.query(ProspectingTarget).filter(ProspectingTarget.campaign_id == campaign_id).count()
    if existing_count >= MAX_TARGETS_PER_CAMPAIGN:
        raise HTTPException(status_code=400, detail=f"Cette campagne a déjà atteint la limite de {MAX_TARGETS_PER_CAMPAIGN} cibles.")

    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    fieldnames = reader.fieldnames or []

    company_col = _find_column(fieldnames, COMPANY_NAME_ALIASES)
    if not company_col:
        raise HTTPException(status_code=400, detail="Colonne du nom d'établissement introuvable dans le fichier.")
    address_col = _find_column(fieldnames, ADDRESS_ALIASES)
    phone_col = _find_column(fieldnames, PHONE_ALIASES)
    website_col = _find_column(fieldnames, WEBSITE_ALIASES)
    email_col = _find_column(fieldnames, EMAIL_ALIASES)
    contact_col = _find_column(fieldnames, CONTACT_NAME_ALIASES)

    imported = 0
    skipped = 0
    remaining_capacity = MAX_TARGETS_PER_CAMPAIGN - existing_count

    for row in reader:
        if imported >= remaining_capacity:
            skipped += 1
            continue
        name = (row.get(company_col) or "").strip()
        if not name:
            skipped += 1
            continue

        db.add(ProspectingTarget(
            campaign_id=campaign_id,
            company_name=name,
            address=(row.get(address_col) or "").strip() or None if address_col else None,
            phone=(row.get(phone_col) or "").strip() or None if phone_col else None,
            website_url=(row.get(website_col) or "").strip() or None if website_col else None,
            email=(row.get(email_col) or "").strip() or None if email_col else None,
            contact_name=(row.get(contact_col) or "").strip() or None if contact_col else None,
        ))
        imported += 1

    db.commit()
    total = db.query(ProspectingTarget).filter(ProspectingTarget.campaign_id == campaign_id).count()
    return ImportSummary(imported=imported, skipped=skipped, total_in_campaign=total)


@router.patch("/{campaign_id}/targets/{target_id}", response_model=TargetOut)
def update_target(
    campaign_id: uuid.UUID,
    target_id: uuid.UUID,
    payload: TargetUpdate,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_super_admin),
):
    """
    Édition manuelle d'une cible — sert notamment à la vérification humaine
    (relecture/correction des informations extraites avant l'envoi).
    """
    target = db.query(ProspectingTarget).filter(
        ProspectingTarget.id == target_id, ProspectingTarget.campaign_id == campaign_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Cible introuvable pour cette campagne")

    updates = payload.model_dump(exclude_unset=True)
    if "status" in updates and updates["status"] is not None and updates["status"] not in TARGET_STATUSES:
        raise HTTPException(status_code=400, detail=f"Statut invalide (attendu parmi : {', '.join(TARGET_STATUSES)})")

    for field, value in updates.items():
        setattr(target, field, value)

    db.commit()
    db.refresh(target)
    return target


def _get_analysis_provider():
    """
    Résilience (section 29) : sans aucune clé API configurée, on retombe sur
    le fournisseur simulé plutôt que planter. Mistral priorisé (préférence
    exprimée par l'utilisateur, souveraineté française/européenne) si les
    deux clés sont configurées — sinon Anthropic, sinon simulé.
    """
    from app.core.config import settings

    if settings.mistral_api_key:
        from app.providers.analysis.mistral_provider import MistralWebsiteAnalysisProvider

        return MistralWebsiteAnalysisProvider(api_key=settings.mistral_api_key)

    if settings.anthropic_api_key:
        from app.providers.analysis.anthropic_provider import AnthropicWebsiteAnalysisProvider

        return AnthropicWebsiteAnalysisProvider(api_key=settings.anthropic_api_key)

    from app.providers.analysis.mock import MockWebsiteAnalysisProvider

    return MockWebsiteAnalysisProvider()


def _is_rate_limit_error(exc: Exception) -> bool:
    """Détecte une limite de fréquence dépassée (429), quel que soit le fournisseur (Mistral, Anthropic...)."""
    status_code = getattr(exc, "status_code", None)
    if status_code == 429:
        return True
    text = str(exc).lower()
    return "429" in text or "rate limit" in text or "rate_limited" in text


def _extract_with_retry(provider, website_text: str, company_name: str, max_retries: int = 4):
    """
    Réessaie automatiquement avec un délai progressif (1s, 2s, 4s, 8s) si le
    fournisseur signale une limite de fréquence dépassée — indispensable
    pour l'analyse en lot (section prospection), où plusieurs cibles sont
    traitées en succession rapide et peuvent facilement dépasser un quota
    par seconde/minute. Relève toute autre erreur telle quelle.
    """
    import time

    delay = 1.0
    for attempt in range(max_retries + 1):
        try:
            return provider.extract_practical_info(website_text, company_name)
        except Exception as exc:
            if attempt < max_retries and _is_rate_limit_error(exc):
                logger.warning("Limite de fréquence atteinte, nouvelle tentative dans %.0fs (essai %d/%d)", delay, attempt + 1, max_retries)
                time.sleep(delay)
                delay *= 2
                continue
            raise


def _analyze_single_target(db: Session, target: ProspectingTarget) -> tuple[bool, str]:
    """
    Retourne (succès, message). Ne lève jamais d'exception — pensé pour être
    appelé en boucle sur tout un lot sans qu'une cible en échec n'interrompe
    les suivantes (section 29).
    """
    if not target.website_url:
        return False, "Aucun site web renseigné pour cette cible."

    from app.core.website_fetch import fetch_website_text, extract_email_from_text

    try:
        website_text = fetch_website_text(target.website_url)
    except Exception as exc:
        logger.warning("Échec de récupération du site %s : %s", target.website_url, exc)
        return False, f"Site injoignable ou erreur de récupération ({exc})."

    if not website_text.strip():
        return False, "Aucun contenu textuel exploitable trouvé sur le site."

    try:
        provider = _get_analysis_provider()
        extracted = _extract_with_retry(provider, website_text, target.company_name)
    except Exception as exc:
        logger.exception("Échec de l'extraction pour la cible %s", target.id)
        return False, f"Échec de l'analyse par le modèle de langage ({exc})."

    target.extracted_info = extracted
    target.status = "analyzed"

    # Bonus (section prospection) : l'export Atout France ne fournit jamais
    # d'adresse email — le contenu du site est de toute façon déjà
    # récupéré, autant y chercher une adresse visible plutôt que de laisser
    # le champ systématiquement vide.
    if not target.email:
        found_email = extract_email_from_text(website_text)
        if found_email:
            target.email = found_email

    db.commit()
    return True, "Analyse terminée."


@router.post("/{campaign_id}/targets/{target_id}/analyze")
def analyze_target(
    campaign_id: uuid.UUID,
    target_id: uuid.UUID,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_super_admin),
):
    """Déclenche (ou relance) l'analyse automatique du site web pour UNE cible précise."""
    target = db.query(ProspectingTarget).filter(
        ProspectingTarget.id == target_id, ProspectingTarget.campaign_id == campaign_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Cible introuvable pour cette campagne")

    success, message = _analyze_single_target(db, target)
    return {"success": success, "message": message}


class BulkAnalyzeResult(BaseModel):
    analyzed: int
    failed: int
    details: list[dict]


@router.post("/{campaign_id}/analyze-all", response_model=BulkAnalyzeResult)
def analyze_all_targets(campaign_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    """
    Analyse toutes les cibles de la campagne pas encore analysées — une
    cible en échec (site injoignable, pas de site renseigné...) n'interrompt
    jamais les suivantes du lot.
    """
    campaign = db.query(ProspectingCampaign).filter(ProspectingCampaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    targets = db.query(ProspectingTarget).filter(
        ProspectingTarget.campaign_id == campaign_id, ProspectingTarget.status == "imported"
    ).all()

    analyzed, failed = 0, 0
    details = []
    for i, target in enumerate(targets):
        if i > 0:
            import time

            time.sleep(1.2)  # espace les appels au modèle de langage, pour limiter les dépassements de quota
        success, message = _analyze_single_target(db, target)
        details.append({"target_id": str(target.id), "company_name": target.company_name, "success": success, "message": message})
        if success:
            analyzed += 1
        else:
            failed += 1

    return BulkAnalyzeResult(analyzed=analyzed, failed=failed, details=details)


# ---------- Étape 3/N : création automatique de l'agent de démo ----------

DEMO_ORGANIZATION_NAME = "CallBoxAI — Démonstrations prospection"


def _get_or_create_demo_organization(db: Session):
    """
    Organisation "maison" unique qui héberge tous les agents de démo, quelle
    que soit la campagne ou le secteur — jamais un client réel, jamais
    facturée, jamais visible autrement que par ce chantier interne.
    """
    from app.models.organization import Organization

    organization = db.query(Organization).filter(Organization.name == DEMO_ORGANIZATION_NAME).first()
    if not organization:
        organization = Organization(name=DEMO_ORGANIZATION_NAME, country="FR")
        db.add(organization)
        db.commit()
        db.refresh(organization)
    return organization


class DemoAgentCreate(BaseModel):
    """
    Champs du modèle d'agent choisi pour la campagne (envoyés par le
    frontend, qui détient déjà AGENT_TEMPLATES — le backend ne connaît
    aucun contenu de prompt, il ne fait que le personnaliser par cible).
    """
    name: str
    objective: str | None = None
    language: str = "fr"
    system_prompt: str
    category: str = "generique"
    source_template: str | None = None
    pms_enabled: bool = False
    kyc_enabled: bool = False
    whatsapp_enabled: bool = False
    meeting_booking_enabled: bool = False
    ticketing_enabled: bool = False


def _generate_unique_slug(db: Session, company_name: str) -> str:
    """
    Slug lisible pour l'URL de la page de démo publique (ex. "hotel-du-parc")
    — un court suffixe aléatoire est ajouté pour éviter toute collision entre
    deux établissements au nom proche, sans jamais faire échouer la création
    de l'agent pour ce motif.
    """
    import re as re_module
    import unicodedata
    import secrets

    normalized = unicodedata.normalize("NFKD", company_name).encode("ascii", "ignore").decode("ascii")
    base_slug = re_module.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")[:50] or "hotel"

    for _ in range(5):
        candidate = f"{base_slug}-{secrets.token_hex(3)}"
        exists = db.query(ProspectingTarget).filter(ProspectingTarget.demo_page_slug == candidate).first()
        if not exists:
            return candidate
    # Filet de sécurité improbable (section 29) : toujours retourner quelque chose plutôt que planter.
    return f"{base_slug}-{secrets.token_hex(6)}"


@router.post("/{campaign_id}/targets/{target_id}/create-agent", response_model=TargetOut)
def create_demo_agent(
    campaign_id: uuid.UUID,
    target_id: uuid.UUID,
    payload: DemoAgentCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_super_admin),
):
    """
    Crée l'agent de démo personnalisé pour cette cible précise — le prompt
    de base (choisi pour la campagne) est complété par les informations
    extraites de son site (analyse automatique ou saisie manuelle). AUCUN
    numéro dédié : l'agent est appelé via le mécanisme partagé de la
    landing page (POST /public-demo/demo-call), un seul numéro pour toutes
    les cibles, quelle que soit la campagne (décision validée avec
    l'utilisateur pour éviter le coût d'un numéro par cible).
    """
    target = db.query(ProspectingTarget).filter(
        ProspectingTarget.id == target_id, ProspectingTarget.campaign_id == campaign_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Cible introuvable pour cette campagne")
    if not target.extracted_info:
        raise HTTPException(status_code=400, detail="Aucune fiche disponible pour cette cible — analysez-la ou remplissez-la manuellement d'abord.")

    personalized_prompt = (
        f"{payload.system_prompt}\n\n"
        f"Informations propres à {target.company_name}, à utiliser en priorité pour répondre aux questions "
        f"(issues de l'analyse de son site web) :\n{target.extracted_info}"
    )

    from app.api.routes.agents import AgentCreate, _create_agent_for_organization

    demo_org = _get_or_create_demo_organization(db)
    agent_payload = AgentCreate(
        name=f"Démo — {target.company_name}",
        objective=payload.objective,
        language=payload.language,
        system_prompt=personalized_prompt,
        category=payload.category,
        source_template=payload.source_template,
        pms_enabled=payload.pms_enabled,
        kyc_enabled=payload.kyc_enabled,
        whatsapp_enabled=payload.whatsapp_enabled,
        meeting_booking_enabled=payload.meeting_booking_enabled,
        ticketing_enabled=payload.ticketing_enabled,
    )
    agent = _create_agent_for_organization(db, demo_org.id, agent_payload)

    target.demo_agent_id = agent.id
    target.demo_page_slug = _generate_unique_slug(db, target.company_name)
    target.status = "agent_created"
    db.commit()
    db.refresh(target)
    return target


# ---------- Étape 5/N : préparation et envoi de l'email de prospection ----------

class EmailPrepareRequest(BaseModel):
    """Objet et corps optionnels, pour laisser le Super Admin surcharger le modèle par défaut avant génération."""
    subject: str | None = None
    body: str | None = None


def _default_email_content(target: ProspectingTarget) -> tuple[str, str]:
    from app.core.config import settings

    demo_url = f"{settings.frontend_base_url.rstrip('/')}/demo/{target.demo_page_slug}"
    subject = f"🎙️ {target.company_name}, votre nouveau réceptionniste ne dort jamais"
    body = (
        f"Bonjour,\n\n"
        f"Nous avons préparé le réceptionniste IA de {target.company_name}, déjà connecté aux informations "
        f"pratiques de votre établissement.\n\n"
        f"Testez-le vous-même, comme si vous étiez un client :\n{demo_url}\n\n"
        f"Vous pouvez lui demander par exemple : \"Avez-vous une chambre pour deux personnes vendredi ?\", "
        f"\"À quelle heure commence le petit-déjeuner ?\", ou \"Acceptez-vous les chiens ?\"\n\n"
        f"Nous restons à votre disposition si vous souhaitez l'activer gratuitement sur vos vrais appels "
        f"pendant quelques jours.\n\n"
        f"Cordialement,\nL'équipe CallBoxAI"
    )
    return subject, body


@router.post("/{campaign_id}/targets/{target_id}/prepare-email", response_model=TargetOut)
def prepare_email(
    campaign_id: uuid.UUID,
    target_id: uuid.UUID,
    payload: EmailPrepareRequest,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_super_admin),
):
    """
    Génère le contenu de l'email à partir d'un modèle par défaut (jamais
    envoyé automatiquement) — le Super Admin peut le relire et le corriger
    avant d'utiliser le bouton d'envoi séparé (section prospection,
    vérification humaine à chaque étape sensible).
    """
    target = db.query(ProspectingTarget).filter(
        ProspectingTarget.id == target_id, ProspectingTarget.campaign_id == campaign_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Cible introuvable pour cette campagne")
    if not target.demo_agent_id or not target.demo_page_slug:
        raise HTTPException(status_code=400, detail="Créez d'abord l'agent de démo pour cette cible.")

    default_subject, default_body = _default_email_content(target)
    target.email_subject = payload.subject or default_subject
    target.email_body = payload.body or default_body
    target.status = "email_prepared"
    db.commit()
    db.refresh(target)
    return target


@router.post("/{campaign_id}/targets/{target_id}/send-email", response_model=TargetOut)
def send_email(
    campaign_id: uuid.UUID,
    target_id: uuid.UUID,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_super_admin),
):
    """
    Envoi RÉEL de l'email — jamais déclenché automatiquement, toujours un
    geste explicite (bouton dédié par cible, décision validée avec
    l'utilisateur). Nécessite une adresse email connue pour la cible.
    """
    target = db.query(ProspectingTarget).filter(
        ProspectingTarget.id == target_id, ProspectingTarget.campaign_id == campaign_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Cible introuvable pour cette campagne")
    if not target.email:
        raise HTTPException(status_code=400, detail="Aucune adresse email connue pour cette cible.")
    if not target.email_subject or not target.email_body:
        raise HTTPException(status_code=400, detail="Préparez d'abord le contenu de l'email pour cette cible.")

    from app.core.config import settings
    from app.providers.email.mock import MockEmailProvider
    from app.core.prospecting_email_html import build_html_email

    demo_url = f"{settings.frontend_base_url.rstrip('/')}/demo/{target.demo_page_slug}"
    pixel_url = f"{settings.public_base_url.rstrip('/')}/public/track/open/{target.id}"
    html_body = build_html_email(target.company_name, target.email_body, demo_url, pixel_url=pixel_url)

    provider = MockEmailProvider(host=settings.smtp_host, port=settings.smtp_port, from_email=settings.smtp_from_email, from_name=settings.smtp_from_name or None, username=settings.smtp_username or None, password=settings.smtp_password or None)
    try:
        provider.send(to_email=target.email, subject=target.email_subject, body=target.email_body, html_body=html_body)
    except Exception as exc:
        logger.exception("Échec de l'envoi de l'email de prospection pour la cible %s", target.id)
        raise HTTPException(status_code=502, detail=f"Échec de l'envoi — {exc}")

    target.status = "sent"
    db.commit()
    db.refresh(target)
    return target


# ---------- Nettoyage : suppression de campagne / cible ----------

@router.delete("/{campaign_id}")
def delete_campaign(campaign_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)):
    """
    Supprime une campagne et toutes ses cibles (utile pour nettoyer des
    lots de test avant un vrai lancement). Les agents de démo déjà créés
    restent en base (organisation maison dédiée) — jamais supprimés
    automatiquement, pour ne jamais risquer de casser un appel de démo en
    cours ou déjà partagé avec un prospect.
    """
    campaign = db.query(ProspectingCampaign).filter(ProspectingCampaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    targets_count = db.query(ProspectingTarget).filter(ProspectingTarget.campaign_id == campaign_id).count()
    db.query(ProspectingTarget).filter(ProspectingTarget.campaign_id == campaign_id).delete()
    db.delete(campaign)
    db.commit()
    return {"deleted": True, "targets_deleted": targets_count}


@router.delete("/{campaign_id}/targets/{target_id}")
def delete_target(
    campaign_id: uuid.UUID, target_id: uuid.UUID, db: Session = Depends(get_db), _admin: User = Depends(require_super_admin)
):
    """Supprime une seule cible (ex. un doublon d'import), sans toucher au reste de la campagne."""
    target = db.query(ProspectingTarget).filter(
        ProspectingTarget.id == target_id, ProspectingTarget.campaign_id == campaign_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Cible introuvable pour cette campagne")

    db.delete(target)
    db.commit()
    return {"deleted": True}
