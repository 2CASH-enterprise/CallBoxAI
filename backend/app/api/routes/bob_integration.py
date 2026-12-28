"""
Intégration Bob (contrat bob-callboxai-openapi-v1.yaml, v1.1 du 28/12/2026) :
CallBoxAI fait la VOIX et la LIGNE, en débordement d'appels entrants
seulement, pour les agences immobilières gérées par Bob. Bob garde les
DONNÉES (biens, agenda, fiches projet, accords) et l'ESPACE AGENCE — aucun
second CRM ni second agenda créé ici.

Deux familles d'endpoints, selon le tag du contrat :
- "Chez CallBoxAI" (`router`) : Bob nous appelle quand une agence active,
  modifie ou coupe l'agent téléphonique. Vérifiés par signature voix-v1
  ENTRANTE (Bob nous prouve son identité).
- "Chez Bob" n'est PAS exposé ici : ce sont des requêtes que NOUS envoyons
  (voir _call_bob ci-dessous), utilisées par le pont d'outils pendant
  l'appel (`/bob/tools/{outil}`, appelé par Retell) et par l'envoi du
  résumé de fin d'appel (voir app.api.routes.webhooks pour le crochet).

État d'avancement, pour que ce soit explicite plutôt que de faire croire à
une intégration terminée :
- Fonctionnel et testé : signature, cycle de vie de l'agence (activation/
  coupure/consommation), pont d'outils, envoi de fin-appel.
- Provisionné avec le fournisseur ACTUEL (Retell), pas encore Mistral
  Voxtral/OVH SIP (contrat volontairement indépendant du fournisseur —
  "ce contrat ne dépend pas du fournisseur de voix") : le numéro OVH et
  l'essai réel Mistral+OVH restent à faire une fois les accès disponibles.
- `numero_renvoi` : attribution MANUELLE pour l'instant (statut
  EN_PREPARATION tant qu'aucun numéro n'est renseigné) — l'attribution
  automatique par l'API OVH n'est pas construite (accès OVH non disponibles
  à ce jour).
"""
import logging
import uuid
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.bob_agent_prompt import build_bob_system_prompt, build_bob_tools
from app.core.bob_signature import build_voix_headers, verify_voix_signature
from app.core.config import settings
from app.core.database import get_db
from app.core.retell_signature import verify_retell_signature
from app.models.agent import Agent
from app.models.bob_agency import BobAgency
from app.models.bob_call_event import BobCallEvent
from app.models.call import Call
from app.models.organization import Organization

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/bob", tags=["bob"])

# Durées du contrat (section "Délais") : < 1,5 s objectif/3 s abandon pour
# les outils pendant l'appel, 10 s pour le reste.
BOB_TOOL_TIMEOUT_SECONDS = 3.0
BOB_DEFAULT_TIMEOUT_SECONDS = 10.0

_TIMEOUT_TOOL_RESPONSE = {
    "ok": False,
    "a_dire": "Je n'arrive pas à le vérifier pour l'instant, je transmets votre demande à l'agence.",
    "donnees": {},
    "erreur": "Délai de réponse dépassé côté Bob.",
}


def _require_bob_secret() -> str:
    if not settings.bob_callbox_secret:
        # Résilience délibérément INVERSE ici (section 29 habituelle) : sans
        # secret configuré, on refuse TOUT plutôt que d'accepter par défaut —
        # un contrat de sécurité absent doit fermer la porte, pas l'ouvrir.
        raise HTTPException(status_code=503, detail="Intégration Bob non configurée (BOB_CALLBOX_SECRET manquant).")
    return settings.bob_callbox_secret


async def verify_bob_request(request: Request) -> bytes:
    """Dépendance FastAPI : vérifie la signature voix-v1 d'une requête ENTRANTE de Bob."""
    secret = _require_bob_secret()
    raw_body = await request.body()
    valid, reason = verify_voix_signature(
        secret,
        request.headers.get("X-Voix-Version"),
        request.headers.get("X-Voix-Horodatage"),
        request.headers.get("X-Voix-Signature"),
        raw_body,
    )
    if not valid:
        logger.warning("Requête Bob refusée : %s", reason)
        raise HTTPException(status_code=401, detail=reason)
    return raw_body


async def verify_retell_tool_request(request: Request) -> bytes:
    """
    Dépendance FastAPI : vérifie que l'appel d'outil vient bien de Retell
    (en-tête X-Retell-Signature, voir app.core.retell_signature). Ajoutée le
    28/12/2026 (signalé par Bob) : /bob/tools/* relayait auparavant N'IMPORTE
    QUELLE requête, signée ou non, vers Bob — n'importe qui aurait pu
    forger un rendez-vous, un message urgent ou un accord de rappel.
    """
    raw_body = await request.body()
    valid, reason = verify_retell_signature(
        raw_body, settings.retell_api_key, request.headers.get("X-Retell-Signature")
    )
    if not valid:
        logger.warning("Appel d'outil Bob refusé (signature Retell invalide) : %s", reason)
        raise HTTPException(status_code=401, detail=reason)
    return raw_body


def _call_bob(path: str, body: dict | None, timeout: float = BOB_DEFAULT_TIMEOUT_SECONDS) -> dict:
    """
    Appelle un endpoint "Chez Bob" (voix/contexte, voix/outils/*, voix/fin-
    appel), en signant la requête. Lève une exception sur tout échec — à
    chaque appelant de décider comment réagir (résilience spécifique au
    contexte : un timeout d'outil a une réponse de repli différente d'un
    échec d'envoi de fin-appel).
    """
    secret = _require_bob_secret()
    raw_body = __import__("json").dumps(body or {}, separators=(",", ":")).encode("utf-8")
    headers = {**build_voix_headers(secret, raw_body), "Content-Type": "application/json"}
    url = f"{settings.bob_api_base_url.rstrip('/')}{path}"
    response = httpx.post(url, content=raw_body, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.json()


# ---------------------------------------------------------------- Schémas

class Plage(BaseModel):
    jour: int
    debut: str
    fin: str


class Transfert(BaseModel):
    numero: str | None = None
    plages: list[Plage] = []


class Activation(BaseModel):
    actif: bool
    nom_affiche: str
    ville: str | None = None
    horaires: list[Plage] = []
    fuseau: str = "Europe/Paris"
    transfert: Transfert | None = None
    url_bob: str | None = None
    plafond_minutes_mois: int = 300
    voix: str = "cartesia-Emma"


class ActivationReponse(BaseModel):
    statut: str
    numero_renvoi: str | None = None
    numero_renvoi_texte: str | None = None
    message: str | None = None


class Consommation(BaseModel):
    mois: str
    appels: int
    minutes: float
    plafond_minutes_mois: int


# ---------------------------------------------------------------- Chez CallBoxAI

@router.get("/sante")
async def get_sante(_raw_body: bytes = Depends(verify_bob_request)):
    """
    Contrat v1.1 (28/12/2026) : endpoint de test de liaison pour le bouton
    « Tester la liaison » du Super Admin de Bob. Signature voix-v1 vérifiée
    comme les autres adresses "Chez CallBoxAI" (corps vide) — 401 via
    verify_bob_request si la signature est refusée. Ne renvoie et ne touche
    aucune donnée d'agence.
    """
    return {"ok": True, "version": "1.1"}


@router.put("/agences/{agence_id}", response_model=ActivationReponse)
def put_agence(
    agence_id: str,
    payload: Activation,
    db: Session = Depends(get_db),
    _raw_body: bytes = Depends(verify_bob_request),
):
    """
    Idempotent : crée l'agence au premier appel, ou met à jour (horaires,
    transfert, nom...) aux suivants. Crée une Organization/Agent CallBoxAI
    dédiés à cette agence (jamais partagés entre agences Bob) pour
    réutiliser tel quel le provisionnement Retell existant.
    """
    bob_agency = db.query(BobAgency).filter(BobAgency.agence_id == agence_id).first()

    if not bob_agency:
        organization = Organization(name=f"Bob — {payload.nom_affiche}", country="France")
        db.add(organization)
        db.flush()
        bob_agency = BobAgency(agence_id=agence_id, organization_id=organization.id)
        db.add(bob_agency)

    bob_agency.nom_affiche = payload.nom_affiche
    bob_agency.ville = payload.ville
    bob_agency.horaires = [h.model_dump() for h in payload.horaires]
    bob_agency.transfert_numero = payload.transfert.numero if payload.transfert else None
    bob_agency.transfert_plages = [p.model_dump() for p in payload.transfert.plages] if payload.transfert else None
    bob_agency.plafond_minutes_mois = payload.plafond_minutes_mois
    bob_agency.voix = payload.voix
    bob_agency.actif = payload.actif
    bob_agency.coupe_le = None
    db.flush()

    _provision_bob_agent(db, bob_agency)

    if not bob_agency.actif:
        bob_agency.statut = "COUPE"
    elif not bob_agency.numero_renvoi:
        bob_agency.statut = "EN_PREPARATION"
    else:
        bob_agency.statut = "ACTIF"
    db.commit()
    db.refresh(bob_agency)

    message = None
    if bob_agency.statut == "EN_PREPARATION":
        message = "Numéro en cours d'attribution — l'agence sera notifiée dès qu'il sera actif."

    return ActivationReponse(
        statut=bob_agency.statut,
        numero_renvoi=bob_agency.numero_renvoi,
        numero_renvoi_texte=_format_phone_display(bob_agency.numero_renvoi),
        message=message,
    )


@router.delete("/agences/{agence_id}")
def delete_agence(
    agence_id: str,
    db: Session = Depends(get_db),
    _raw_body: bytes = Depends(verify_bob_request),
):
    """Coupe définitivement : l'agent ne décroche plus. Numéro/transcriptions purgés après 30 jours (tâche séparée, non encore planifiée)."""
    bob_agency = db.query(BobAgency).filter(BobAgency.agence_id == agence_id).first()
    if not bob_agency:
        raise HTTPException(status_code=404, detail="Agence inconnue")

    bob_agency.actif = False
    bob_agency.statut = "COUPE"
    bob_agency.coupe_le = datetime.utcnow()
    db.commit()
    return {"statut": "COUPE"}


@router.get("/agences/{agence_id}/consommation", response_model=Consommation)
def get_consommation(
    agence_id: str,
    mois: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _raw_body: bytes = Depends(verify_bob_request),
):
    bob_agency = db.query(BobAgency).filter(BobAgency.agence_id == agence_id).first()
    if not bob_agency:
        raise HTTPException(status_code=404, detail="Agence inconnue")

    year, month = (int(p) for p in mois.split("-"))
    calls_query = db.query(Call).filter(Call.organization_id == bob_agency.organization_id)
    calls = [
        c for c in calls_query.all()
        if c.started_at and c.started_at.year == year and c.started_at.month == month
    ]
    total_seconds = sum(c.duration_seconds or 0 for c in calls)
    # Arrondi à la seconde supérieure, /60 (précision du contrat)
    import math

    minutes = math.ceil(total_seconds) / 60 if total_seconds else 0.0

    return Consommation(mois=mois, appels=len(calls), minutes=round(minutes, 2), plafond_minutes_mois=bob_agency.plafond_minutes_mois)


@router.post("/agences/{agence_id}/essai")
def post_essai(
    agence_id: str,
    db: Session = Depends(get_db),
    _raw_body: bytes = Depends(verify_bob_request),
):
    """
    Lien d'essai navigateur (WebRTC, via l'agent vocal actuellement
    provisionné — Retell tant que Mistral Voxtral n'a pas remplacé la voix).
    Page frontend : /bob-essai/{access_token} (construite le 28/12/2026).

    L'URL porte aussi call_id/transport/ice_servers en requête (en plus de
    access_token dans le chemin) : le SDK 3.x (RetellWebClient, transport
    "gateway", suite à la migration /v3/create-web-call) en a besoin TOUS
    pour se connecter, pas seulement de l'access_token.
    """
    bob_agency = db.query(BobAgency).filter(BobAgency.agence_id == agence_id).first()
    if not bob_agency:
        raise HTTPException(status_code=404, detail="Agence inconnue")
    agent = db.query(Agent).filter(Agent.id == bob_agency.agent_id).first() if bob_agency.agent_id else None
    if not agent or not agent.retell_agent_id or not settings.retell_api_key:
        raise HTTPException(status_code=503, detail="Agent vocal non encore provisionné pour cette agence.")

    from app.providers.voice.retell_provider import RetellProvider

    provider = RetellProvider(api_key=settings.retell_api_key, agent_id=agent.retell_agent_id)
    web_call = provider.create_web_call(agent_id=agent.retell_agent_id)

    import json as _json
    from urllib.parse import urlencode

    query = urlencode({
        "call_id": web_call.get("call_id", ""),
        "transport": web_call.get("transport", ""),
        "ice_servers": _json.dumps(web_call.get("ice_servers") or []),
    })

    base = (settings.frontend_base_url or "").rstrip("/")
    expire_le = datetime.utcnow().isoformat() + "Z"
    return {
        "url": f"{base}/bob-essai/{web_call.get('access_token', '')}?{query}",
        "expire_le": expire_le,
    }


def _format_phone_display(e164: str | None) -> str | None:
    if not e164 or not e164.startswith("+33"):
        return e164
    digits = "0" + e164[3:]
    return " ".join(digits[i:i + 2] for i in range(0, len(digits), 2))


def _provision_bob_agent(db: Session, bob_agency: BobAgency) -> None:
    """
    Crée/met à jour l'agent vocal de l'agence (section 42, même principe que
    _provision_retell_agent_if_configured dans agents.py) — résilience
    identique : un échec ici ne bloque jamais l'activation côté Bob.
    """
    if settings.voice_provider != "retell" or not settings.retell_api_key or not settings.public_base_url:
        return

    agent = db.query(Agent).filter(Agent.id == bob_agency.agent_id).first() if bob_agency.agent_id else None
    if not agent:
        agent = Agent(
            organization_id=bob_agency.organization_id,
            name=f"Bob — {bob_agency.nom_affiche}",
            objective="Agent téléphonique en débordement pour une agence immobilière (intégration Bob)",
            language="fr",
        )
        db.add(agent)
        db.flush()
        bob_agency.agent_id = agent.id

    agent.system_prompt = build_bob_system_prompt(bob_agency.nom_affiche)
    agent.voice_id = bob_agency.voix or agent.voice_id
    if bob_agency.transfert_numero:
        agent.transfer_enabled = True
        agent.transfer_number = bob_agency.transfert_numero

    tools = build_bob_tools(bob_agency.agence_id, settings.public_base_url)

    try:
        from app.providers.voice.retell_provider import RetellProvider

        provider = RetellProvider(api_key=settings.retell_api_key, agent_id="")
        result = provider.provision_agent(
            name=agent.name,
            system_prompt=agent.system_prompt,
            language=agent.language,
            model=settings.retell_default_llm_model,
            voice_id=agent.voice_id or settings.retell_default_voice_id,
            existing_agent_id=agent.retell_agent_id,
            existing_llm_id=agent.retell_llm_id,
            public_base_url=settings.public_base_url,
            extra_tools=tools,
        )
        agent.retell_agent_id = result["agent_id"]
        agent.retell_llm_id = result["llm_id"]
    except Exception:
        logger.exception("Échec du provisionnement de l'agent Bob pour l'agence %s", bob_agency.agence_id)
        from app.core.error_log import log_error

        log_error(db, source="bob_agent_provisioning", message=f"Échec du provisionnement de l'agent Bob pour l'agence {bob_agency.agence_id}", organization_id=bob_agency.organization_id)


# ---------------------------------------------------------------- Pont d'outils (appelé par Retell pendant l'appel)

tools_router = APIRouter(prefix="/bob/tools", tags=["bob"])

_CONTEXTE_PATH = "/voix/contexte"
_OUTIL_PATHS = {
    "rechercher_biens": "/voix/outils/rechercher_biens",
    "fiche_bien": "/voix/outils/fiche_bien",
    "creneaux": "/voix/outils/creneaux",
    "prendre_rdv": "/voix/outils/prendre_rdv",
    "fiche_projet": "/voix/outils/fiche_projet",
    "accord_rappel": "/voix/outils/accord_rappel",
    "message_agence": "/voix/outils/message_agence",
}


@tools_router.post("/contexte_appel")
async def tool_contexte_appel(
    agence_id: str, request: Request, db: Session = Depends(get_db),
    _raw_body: bytes = Depends(verify_retell_tool_request),
):
    """
    Appelé par l'agent EN TOUT PREMIER (voir app.core.bob_agent_prompt) :
    relaie POST /voix/contexte chez Bob. Volontairement permissif en cas
    d'échec (résilience, section 29) : un message de secours générique est
    renvoyé plutôt que de faire planter le début de l'appel.

    "numero_appelant_connu" (ajouté le 28/12/2026, signalé par Bob — règle 7) :
    calculé ICI, localement, à partir de ce que Retell nous transmet
    réellement (call.from_number) — jamais déduit par l'agent lui-même, qui
    n'a aucun moyen fiable de savoir si le numéro est masqué ou absent (cas
    d'un appel d'essai web, notamment, où il n'y a aucun numéro du tout).
    """
    payload = await request.json()
    call_obj = payload.get("call", {}) or {}
    numero_appelant_connu = bool(call_obj.get("from_number"))
    body = {
        "agence_id": agence_id,
        "appel_id": call_obj.get("call_id", ""),
        "appelant": call_obj.get("from_number"),
    }
    try:
        reponse = _call_bob(_CONTEXTE_PATH, body, timeout=BOB_TOOL_TIMEOUT_SECONDS)
    except Exception:
        logger.exception("Échec de l'appel à voix/contexte chez Bob pour l'agence %s", agence_id)
        reponse = {
            "accueil": "Bonjour, je rencontre une difficulté technique pour l'instant. Je transmets votre appel à l'agence.",
            "ouvert_maintenant": False,
            "plafond_atteint": True,
            "message_secours": "Nous rencontrons une difficulté technique. Merci de rappeler ultérieurement ou de contacter l'agence directement.",
            "question_rappel": "Souhaitez-vous qu'un conseiller vous rappelle ?",
            "pieces_location": [],
        }
    reponse["numero_appelant_connu"] = numero_appelant_connu
    return reponse


@tools_router.post("/{outil_name}")
async def tool_proxy(
    outil_name: str, agence_id: str, request: Request, db: Session = Depends(get_db),
    _raw_body: bytes = Depends(verify_retell_tool_request),
):
    """
    Relaie un outil du contrat Bob (section "Chez Bob") pendant l'appel.
    Timeout à 3 s (section "Délais" du contrat) : au-delà, réponse de repli
    neutre plutôt qu'une erreur — c'est au prompt système de l'agent de
    réagir (message_agence), pas à ce pont de le déclencher à sa place.
    """
    path = _OUTIL_PATHS.get(outil_name)
    if not path:
        raise HTTPException(status_code=404, detail=f"Outil Bob inconnu : {outil_name}")

    payload = await request.json()
    call_obj = payload.get("call", {}) or {}
    args = payload.get("args", payload) if "args" in payload else {k: v for k, v in payload.items() if k != "call"}

    # Trace l'outil réellement appelé par l'agent (section "Fin d'appel" du
    # contrat, champs "outils"/"projet") — AVANT l'appel à Bob, puisque c'est
    # ce que l'agent a fait qui compte ici, que Bob réponde ou non ensuite.
    appel_id = call_obj.get("call_id", "")
    if appel_id:
        db.add(BobCallEvent(provider_call_id=appel_id, outil=outil_name, arguments=args))
        db.commit()

    body = {
        "agence_id": agence_id,
        "appel_id": appel_id,
        "appelant": call_obj.get("from_number"),
        "arguments": args,
    }
    try:
        return _call_bob(path, body, timeout=BOB_TOOL_TIMEOUT_SECONDS)
    except Exception:
        logger.exception("Échec de l'appel à l'outil Bob '%s' pour l'agence %s", outil_name, agence_id)
        return _TIMEOUT_TOOL_RESPONSE


# ---------------------------------------------------------------- Fin d'appel (envoyé par CallBoxAI à Bob)

def _map_call_outcome_to_bob_issue(call: Call) -> str:
    """
    Fait correspondre le résultat de notre pipeline d'analytics générique
    (qualification/action_taken, section 19) à l'énumération `issue` exigée
    par le contrat Bob (RDV_PRIS, RDV_DEMANDE, RAPPEL_DEMANDE, MESSAGE,
    RENSEIGNE, TRANSFERE, TRANSFERT_ECHOUE, RACCROCHE, HORS_SUJET, PLAFOND,
    ERREUR). Approximatif par nature (notre pipeline n'a pas été conçu pour
    cette énumération précise) — à affiner une fois des appels réels
    observés ; RACCROCHE par défaut plutôt que de bloquer l'envoi.
    """
    if call.transferred_at:
        return "TRANSFERE"
    action = (call.action_taken or "").lower()
    if "rendez-vous" in action or "rdv" in action:
        return "RDV_PRIS"
    if "rappel" in action:
        return "RAPPEL_DEMANDE"
    if "message" in action:
        return "MESSAGE"
    if "information" in action:
        return "RENSEIGNE"
    return "RACCROCHE"


_ROLE_MAP = {"agent": "agent", "user": "appelant"}


def _build_transcription(raw_call_data: dict | None) -> list[dict]:
    """
    Construit la liste {role, texte, t} exigée par FinAppel. Priorité à
    `transcript_object` de Retell (liste structurée agent/user, avec les
    horodatages mot-à-mot) ; à défaut, découpe grossière du `transcript`
    plat ("Agent: ...\\nUser: ...") sans horodatage (t=0) — mieux qu'aucune
    transcription du tout. Plafonné à 400 entrées / 2000 caractères chacune
    (limites du schéma FinAppel).
    """
    raw_call_data = raw_call_data or {}
    entries: list[dict] = []

    structured = raw_call_data.get("transcript_object")
    if isinstance(structured, list) and structured:
        for item in structured:
            role = _ROLE_MAP.get((item.get("role") or "").lower(), "appelant")
            texte = (item.get("content") or "").strip()
            if not texte:
                continue
            words = item.get("words") or []
            t = words[0].get("start", 0) if words else 0
            entries.append({"role": role, "texte": texte[:2000], "t": t})
    else:
        flat = raw_call_data.get("transcript") or ""
        for line in flat.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.lower().startswith("agent:"):
                role, texte = "agent", line[len("agent:"):].strip()
            elif line.lower().startswith("user:"):
                role, texte = "appelant", line[len("user:"):].strip()
            else:
                continue
            if texte:
                entries.append({"role": role, "texte": texte[:2000], "t": 0})

    return entries[:400]


def send_fin_appel(db: Session, call: Call, bob_agency: BobAgency, issue: str, raw_call_data: dict | None = None) -> None:
    """
    Envoie POST /voix/fin-appel chez Bob (section "Chez Bob" du contrat),
    appelé depuis le webhook Retell (call_analyzed) pour un appel rattaché
    à une agence Bob. Best-effort délibéré (section 29) : un échec d'envoi
    ne doit jamais faire échouer le traitement du webhook Retell lui-même
    — le contrat prévoit d'ailleurs 3 nouvelles tentatives CÔTÉ BOB en cas
    de non-200, donc un échec ponctuel ici n'est pas nécessairement définitif.

    `transcription`, `projet`, `outils` (ajoutés le 28/12/2026, demandés par
    Bob — point 3) : `raw_call_data` est le payload brut du webhook Retell
    (pour la transcription structurée) ; `projet`/`outils` viennent de
    BobCallEvent, alimenté par tool_proxy pendant l'appel (voir plus haut).
    """
    appelant = None
    if call.contact_id:
        from app.models.contact import Contact

        contact = db.query(Contact).filter(Contact.id == call.contact_id).first()
        appelant = contact.phone if contact else None

    events = []
    if call.provider_call_id:
        events = (
            db.query(BobCallEvent)
            .filter(BobCallEvent.provider_call_id == call.provider_call_id)
            .order_by(BobCallEvent.id.asc())
            .all()
        )
    outils = [e.outil for e in events]
    projet = None
    for e in events:
        if e.outil == "fiche_projet" and isinstance(e.arguments, dict) and e.arguments.get("projet"):
            projet = e.arguments["projet"]

    body = {
        "agence_id": bob_agency.agence_id,
        "appel_id": call.provider_call_id or str(call.id),
        "appelant": appelant,
        "debut": (call.started_at or datetime.utcnow()).isoformat(),
        "duree_s": call.duration_seconds or 0,
        "issue": issue,
        "resume": (call.summary or "")[:600],
        "minutes_comptees": round((call.duration_seconds or 0) / 60, 2),
        "projet": projet,
        "transcription": _build_transcription(raw_call_data),
        "outils": outils,
    }
    try:
        _call_bob("/voix/fin-appel", body, timeout=BOB_DEFAULT_TIMEOUT_SECONDS)
    except Exception:
        logger.exception("Échec de l'envoi de fin-appel à Bob pour l'agence %s / appel %s", bob_agency.agence_id, call.id)
