"""
RetellProvider — implémentation réelle de VoiceProvider (section 16 du
cahier des charges), contre l'API REST documentée de Retell
(https://docs.retellai.com/api-references/create-phone-call).

N'est instancié et utilisé que si VOICE_PROVIDER=retell ET que
RETELL_API_KEY/RETELL_AGENT_ID sont renseignés (voir app.core.providers).
Tant que ce n'est pas le cas, aucun appel réel — donc aucun coût — n'est
jamais déclenché.

Note d'architecture : côté Retell, un seul appel à /v2/create-phone-call
déclenche à la fois la téléphonie ET la conversation IA (Retell gère nativement
l'intégration Twilio pour les pays qu'il supporte). Notre séparation
TelephonyProvider / VoiceProvider reste utile pour les autres fournisseurs et
pour BYOC (opérateur local + Retell en mode "custom telephony", section 16),
mais avec l'intégration Retell native, start_conversation() est celle qui
déclenche réellement l'appel — make_call() de TelephonyProvider n'est alors
pas utilisé en parallèle pour éviter de déclencher l'appel deux fois.
"""
import logging

import httpx

from app.providers.voice.base import VoiceProvider

logger = logging.getLogger(__name__)

RETELL_API_BASE = "https://api.retellai.com"

# Correspondance entre les langues de la plateforme (section 8) et les codes
# de langue attendus par Retell. Le wolof n'a pas de support TTS/STT connu
# chez Retell à ce jour : on retombe sur le français plutôt que d'échouer.
# "multi" active la détection automatique de langue de Retell (confirmé sur
# leur documentation officielle : 55 langues supportées, bascule automatique
# selon ce que dit l'appelant) — la qualité perçue dépend cependant de la
# voix choisie, certaines voix étant optimisées pour une langue en particulier.
_LANGUAGE_CODES = {
    "fr": "fr-FR",
    "en": "en-US",
    "wo": "fr-FR",
    "multi": "multi",
}


def _language_code(language: str) -> str:
    return _LANGUAGE_CODES.get(language, "fr-FR")


def _build_pms_tools(organization_id: str, public_base_url: str) -> list[dict]:
    """
    Construit les outils "function calling" (section 16) que l'agent peut
    appeler EN DIRECT pendant l'appel pour consulter le PMS. organization_id
    est fixé une fois pour toutes ici (valeur "const", pas résolue par le
    LLM) : Retell ne connaît pas nos organisations, seule l'URL de l'outil
    encode celle concernée par cet agent précis.
    """
    base = public_base_url.rstrip("/")
    return [
        {
            "type": "custom",
            "name": "check_room_availability",
            "description": (
                "Vérifie la disponibilité et le tarif des chambres pour des dates données. "
                "Utilise ceci dès que le client demande une réservation ou une disponibilité."
            ),
            "url": f"{base}/pms/tools/availability?organization_id={organization_id}",
            "method": "POST",
            "speak_after_execution": True,
            "args_at_root": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "check_in": {"type": "string", "description": "Date d'arrivée au format AAAA-MM-JJ"},
                    "check_out": {"type": "string", "description": "Date de départ au format AAAA-MM-JJ"},
                    "room_type": {"type": "string", "description": "Type de chambre demandé (optionnel)"},
                },
                "required": ["check_in", "check_out"],
            },
        },
        {
            "type": "custom",
            "name": "create_room_reservation",
            "description": (
                "Crée réellement la réservation une fois que le client a confirmé les dates, "
                "le type de chambre, et donné son nom et son numéro de téléphone."
            ),
            "url": f"{base}/pms/tools/reservations?organization_id={organization_id}",
            "method": "POST",
            "speak_after_execution": True,
            "args_at_root": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "check_in": {"type": "string", "description": "Date d'arrivée au format AAAA-MM-JJ"},
                    "check_out": {"type": "string", "description": "Date de départ au format AAAA-MM-JJ"},
                    "room_type": {"type": "string", "description": "Type de chambre choisi"},
                    "guest_name": {"type": "string", "description": "Nom du client"},
                    "guest_phone": {"type": "string", "description": "Numéro de téléphone du client, format international"},
                    "guest_email": {"type": "string", "description": "Adresse email du client, pour l'envoi de la confirmation de réservation (optionnel si le client refuse de la donner)"},
                },
                "required": ["check_in", "check_out", "room_type", "guest_name", "guest_phone"],
            },
        },
        {
            "type": "custom",
            "name": "find_reservation",
            "description": (
                "Retrouve les réservations actives d'un client à partir de son numéro de téléphone, "
                "ou d'un numéro de confirmation s'il le connaît. Utilise ceci avant toute modification "
                "ou annulation — le client rappelle souvent sans avoir son numéro de confirmation en tête."
            ),
            "url": f"{base}/pms/tools/find-reservation?organization_id={organization_id}",
            "method": "POST",
            "speak_after_execution": True,
            "args_at_root": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "guest_phone": {"type": "string", "description": "Numéro de téléphone du client, format international"},
                    "confirmation_number": {"type": "string", "description": "Numéro de confirmation si le client le connaît (optionnel)"},
                },
                "required": ["guest_phone"],
            },
        },
        {
            "type": "custom",
            "name": "modify_reservation",
            "description": (
                "Modifie les dates et/ou le type de chambre d'une réservation existante. "
                "Utilise find_reservation d'abord pour obtenir le numéro de confirmation exact. "
                "Vérifie automatiquement la disponibilité des nouvelles dates avant de confirmer."
            ),
            "url": f"{base}/pms/tools/modify-reservation?organization_id={organization_id}",
            "method": "POST",
            "speak_after_execution": True,
            "args_at_root": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "confirmation_number": {"type": "string", "description": "Numéro de confirmation de la réservation à modifier"},
                    "new_check_in": {"type": "string", "description": "Nouvelle date d'arrivée au format AAAA-MM-JJ (optionnel si inchangée)"},
                    "new_check_out": {"type": "string", "description": "Nouvelle date de départ au format AAAA-MM-JJ (optionnel si inchangée)"},
                    "new_room_type": {"type": "string", "description": "Nouveau type de chambre (optionnel si inchangé)"},
                },
                "required": ["confirmation_number"],
            },
        },
        {
            "type": "custom",
            "name": "cancel_reservation",
            "description": (
                "Annule définitivement une réservation existante. Utilise find_reservation d'abord "
                "pour confirmer le bon numéro de réservation avec le client avant d'annuler."
            ),
            "url": f"{base}/pms/tools/cancel-reservation?organization_id={organization_id}",
            "method": "POST",
            "speak_after_execution": True,
            "args_at_root": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "confirmation_number": {"type": "string", "description": "Numéro de confirmation de la réservation à annuler"},
                },
                "required": ["confirmation_number"],
            },
        },
    ]


def _build_kyc_tools(organization_id: str, agent_id: str, public_base_url: str) -> list[dict]:
    """
    Construit l'outil "function calling" (section 41) que l'agent peut
    appeler EN DIRECT pendant l'appel pour envoyer le lien KYC du partenaire
    par SMS. agent_id est nécessaire ici (contrairement aux outils PMS) car
    le lien KYC est configuré PAR AGENT (chaque opérateur a le sien).
    """
    base = public_base_url.rstrip("/")
    return [
        {
            "type": "custom",
            "name": "send_kyc_link",
            "description": (
                "Envoie par SMS le lien de vérification d'identité (KYC) du partenaire au client. "
                "Utilise ceci dès que le client confirme vouloir activer son compte/service."
            ),
            "url": f"{base}/telecom/tools/send-kyc-link?organization_id={organization_id}&agent_id={agent_id}",
            "method": "POST",
            "speak_after_execution": True,
            "args_at_root": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "guest_phone": {"type": "string", "description": "Numéro de téléphone du client, format international"},
                    "guest_name": {"type": "string", "description": "Nom du client (optionnel)"},
                },
                "required": ["guest_phone"],
            },
        },
    ]


def _build_whatsapp_tool(organization_id: str, agent_id: str, public_base_url: str) -> dict:
    """
    Outil d'envoi WhatsApp (section 42) — commun à la prospection B2C et
    B2B : dès que le prospect montre de l'intérêt, l'agent envoie un
    résumé/brochure/offre par WhatsApp, en direct pendant l'appel.
    """
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": "send_whatsapp_brochure",
        "description": (
            "Envoie par WhatsApp un résumé, une brochure ou une offre au prospect. "
            "Utilise ceci dès que le prospect montre un intérêt réel pendant la conversation."
        ),
        "url": f"{base}/prospection/tools/send-whatsapp?organization_id={organization_id}&agent_id={agent_id}",
        "method": "POST",
        "speak_after_execution": True,
        "args_at_root": True,
        "parameters": {
            "type": "object",
            "properties": {
                "guest_phone": {"type": "string", "description": "Numéro de téléphone du prospect, format international"},
                "guest_name": {"type": "string", "description": "Nom du prospect (optionnel)"},
                "content_summary": {"type": "string", "description": "Résumé de ce qui doit être envoyé (offre, brochure, cas client...)"},
            },
            "required": ["guest_phone", "content_summary"],
        },
    }


def _build_meeting_tool(organization_id: str, agent_id: str, public_base_url: str) -> dict:
    """
    Outil de réservation de rendez-vous (section 42, B2B uniquement) —
    l'agent réserve lui-même un créneau dans le calendrier de l'équipe
    commerciale, contrairement au B2C où l'intérêt est simplement transmis
    à un commercial qui rappelle.
    """
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": "book_meeting",
        "description": (
            "Réserve un rendez-vous commercial dans le calendrier de l'équipe. "
            "Utilise ceci uniquement pour la prospection B2B, quand le prospect confirme un créneau."
        ),
        "url": f"{base}/prospection/tools/book-meeting?organization_id={organization_id}&agent_id={agent_id}",
        "method": "POST",
        "speak_after_execution": True,
        "args_at_root": True,
        "parameters": {
            "type": "object",
            "properties": {
                "guest_phone": {"type": "string", "description": "Numéro de téléphone du prospect, format international"},
                "guest_name": {"type": "string", "description": "Nom du prospect (optionnel)"},
                "scheduled_at": {"type": "string", "description": "Date et heure du rendez-vous, format ISO 8601 (ex. 2026-09-20T14:00:00)"},
                "duration_minutes": {"type": "integer", "description": "Durée du rendez-vous en minutes (par défaut 30)"},
                "notes": {"type": "string", "description": "Notes de qualification pour le commercial (BANT, contexte...)"},
            },
            "required": ["guest_phone", "scheduled_at"],
        },
    }


def _build_ticket_lookup_tool(organization_id: str, public_base_url: str) -> dict:
    """
    Outil de consultation de ticket (section 12) — permet à l'agent de
    répondre à un client qui rappelle pour connaître l'état d'une demande
    déjà ouverte, plutôt que de n'avoir aucune visibilité sur l'historique.
    """
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": "lookup_tickets",
        "description": (
            "Consulte les tickets/demandes déjà ouverts par ce client. Utilise ceci si le client "
            "demande où en est une demande précédente, ou mentionne avoir déjà contacté le service."
        ),
        "url": f"{base}/tickets/tools/lookup?organization_id={organization_id}",
        "method": "POST",
        "speak_after_execution": True,
        "args_at_root": True,
        "parameters": {
            "type": "object",
            "properties": {
                "guest_phone": {"type": "string", "description": "Numéro de téléphone du client, format international"},
            },
            "required": ["guest_phone"],
        },
    }


def _build_recording_consent_tool(public_base_url: str) -> dict:
    """
    Outil de retrait du consentement à l'enregistrement (section 42/43) —
    si l'interlocuteur indique ne pas vouloir être enregistré, l'agent
    utilise cet outil pour le signaler, PUIS continue l'appel normalement,
    sans jamais raccrocher. args_at_root volontairement DÉSACTIVÉ : c'est ce
    qui permet à Retell de transmettre l'objet "call" (avec call_id), le
    seul moyen fiable d'identifier PRÉCISÉMENT l'appel en cours (plus fiable
    qu'une recherche par numéro de téléphone, qui pourrait correspondre à
    plusieurs appels différents dans le temps).
    """
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": "withdraw_recording_consent",
        "description": (
            "Utilise cet outil UNIQUEMENT si l'interlocuteur indique explicitement ne pas vouloir "
            "être enregistré, mais souhaite que l'appel continue. N'interrompt jamais la conversation : "
            "après avoir utilisé cet outil, poursuis normalement l'appel."
        ),
        "url": f"{base}/webhooks/retell/tools/withdraw-recording-consent",
        "method": "POST",
        "speak_after_execution": False,
        "args_at_root": False,
        "parameters": {"type": "object", "properties": {}},
    }


def _build_do_not_call_tool(public_base_url: str) -> dict:
    """
    Outil de liste repoussoir (section 42/43, recommandation CNIL) — si le
    prospect exprime explicitement le souhait de ne plus être recontacté
    ("ne me rappelez plus"), l'agent utilise cet outil pour l'enregistrer
    IMMÉDIATEMENT, avant même la fin de l'appel. Bloque ce contact pour
    TOUTES les campagnes futures, quel que soit le marché ou la catégorie
    d'agent. Même mécanisme d'identification que le consentement à
    l'enregistrement (call.call_id, args_at_root désactivé).
    """
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": "register_do_not_call",
        "description": (
            "Utilise cet outil DÈS que l'interlocuteur exprime explicitement ne plus vouloir être "
            "recontacté (ex. \"ne me rappelez plus\", \"retirez-moi de votre liste\"). Termine ensuite "
            "l'appel poliment, sans insister."
        ),
        "url": f"{base}/webhooks/retell/tools/register-do-not-call",
        "method": "POST",
        "speak_after_execution": False,
        "args_at_root": False,
        "parameters": {"type": "object", "properties": {}},
    }


def _build_knowledge_gap_tool(public_base_url: str) -> dict:
    """
    Intelligence assistée (section 10/42) : l'agent signale EN DIRECT,
    pendant l'appel, toute question à laquelle il n'a pas su répondre faute
    d'information dans sa base de connaissances — plutôt que de deviner
    après coup en analysant la transcription (peu fiable), c'est l'agent
    lui-même, au moment où il constate son incertitude, qui le fait savoir.
    Jamais un apprentissage automatique : le client consulte ensuite ces
    questions pour enrichir sa base lui-même, à son rythme.
    """
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": "flag_knowledge_gap",
        "description": (
            "Utilise cet outil DÈS que l'interlocuteur pose une question précise à laquelle tu ne peux pas "
            "répondre car l'information ne figure pas dans ta base de connaissances. Continue ensuite "
            "normalement la conversation (propose de transférer si nécessaire, ou de le rappeler une fois "
            "l'information disponible) — n'invente jamais de réponse."
        ),
        "url": f"{base}/webhooks/retell/tools/flag-knowledge-gap",
        "method": "POST",
        "speak_after_execution": False,
        "args_at_root": False,
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "La question posée par l'interlocuteur, reformulée clairement et brièvement.",
                },
            },
            "required": ["question"],
        },
    }


class RetellProvider(VoiceProvider):
    def __init__(self, api_key: str, agent_id: str):
        self._agent_id = agent_id
        self._client = httpx.Client(
            base_url=RETELL_API_BASE,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=30.0,
        )

    def create_llm(self, general_prompt: str, model: str, tools: list[dict] | None = None, knowledge_base_id: str | None = None) -> dict:
        """Crée le "cerveau" LLM de l'agent côté Retell (prompt système, outils éventuels, base de connaissances)."""
        payload = {"model": model, "general_prompt": general_prompt}
        if tools:
            payload["general_tools"] = tools
        if knowledge_base_id:
            payload["knowledge_base_ids"] = [knowledge_base_id]
        logger.info("create-retell-llm : envoi de %d outil(s) [%s]", len(tools or []), [t.get("name") for t in (tools or [])])
        response = self._client.post("/create-retell-llm", json=payload)
        response.raise_for_status()
        result = response.json()
        logger.info(
            "create-retell-llm : réponse llm_id=%s general_tools reçus=%s",
            result.get("llm_id"), [t.get("name") for t in (result.get("general_tools") or [])],
        )
        return result

    def update_llm(self, llm_id: str, general_prompt: str, model: str, tools: list[dict] | None = None, knowledge_base_id: str | None = None) -> dict:
        """Met à jour le LLM EXISTANT (prompt, outils, base de connaissances) plutôt que d'en créer un nouveau — crée un brouillon (à publier)."""
        payload = {"model": model, "general_prompt": general_prompt}
        if tools:
            payload["general_tools"] = tools
        if knowledge_base_id:
            payload["knowledge_base_ids"] = [knowledge_base_id]
        response = self._client.patch(f"/update-retell-llm/{llm_id}", json=payload)
        response.raise_for_status()
        return response.json()

    def create_retell_agent(self, name: str, llm_id: str, voice_id: str, language: str | None = None, webhook_url: str | None = None) -> dict:
        """
        Crée l'agent vocal côté Retell, attaché au LLM créé précédemment.
        webhook_url (section 16/30) : sans lui, Retell n'a AUCUN moyen de
        nous notifier la fin d'un appel réel — le webhook /webhooks/retell
        ne recevrait jamais rien, quel que soit le code qu'on y écrit.
        """
        payload = {
            "response_engine": {"type": "retell-llm", "llm_id": llm_id},
            "voice_id": voice_id,
            "agent_name": name,
        }
        if language:
            payload["language"] = language
        if webhook_url:
            payload["webhook_url"] = webhook_url
        response = self._client.post("/create-agent", json=payload)
        response.raise_for_status()
        return response.json()

    def update_agent(
        self, agent_id: str, voice_id: str | None = None, language: str | None = None,
        webhook_url: str | None = None, llm_id: str | None = None,
    ) -> dict:
        """
        Met à jour l'agent EXISTANT (voix, langue, webhook) — crée un
        brouillon (à publier). Réémettre `llm_id` (response_engine) à
        chaque mise à jour, même inchangé, force Retell à rattacher l'agent
        à la dernière version du LLM — plusieurs retours de la communauté
        Retell rapportent que sans ça, un agent peut continuer à utiliser
        une ancienne version du prompt après une mise à jour du LLM seul.
        """
        payload = {}
        if voice_id:
            payload["voice_id"] = voice_id
        if language:
            payload["language"] = language
        if webhook_url:
            payload["webhook_url"] = webhook_url
        if llm_id:
            payload["response_engine"] = {"type": "retell-llm", "llm_id": llm_id}
        response = self._client.patch(f"/update-agent/{agent_id}", json=payload)
        response.raise_for_status()
        return response.json()

    def create_knowledge_base(
        self, name: str, texts: list[dict] | None = None, urls: list[str] | None = None
    ) -> dict:
        """
        Crée une base de connaissances Retell (section 10/42) — UNE par
        organisation, partagée par tous ses agents. `texts` : liste de
        {"title": ..., "text": ...} (nos documents collés/uploadés).
        `urls` : site web et réseaux sociaux, crawlés et resynchronisés
        automatiquement par Retell toutes les 24h.
        """
        payload: dict = {"knowledge_base_name": name}
        if texts:
            payload["knowledge_base_texts"] = texts
        if urls:
            payload["knowledge_base_urls"] = urls
        logger.info("create-knowledge-base : nom=%r %d texte(s), %d url(s)", name, len(texts or []), len(urls or []))
        response = self._client.post("/create-knowledge-base", json=payload)
        response.raise_for_status()
        return response.json()

    def add_knowledge_base_sources(
        self, knowledge_base_id: str, texts: list[dict] | None = None, urls: list[str] | None = None
    ) -> dict:
        """
        Ajoute une source à une base de connaissances EXISTANTE, sans
        recréer les précédentes. Format confirmé par une implémentation
        réelle de cet endpoint (contrairement à /create-knowledge-base, qui
        utilise directement knowledge_base_texts/knowledge_base_urls, celui-
        ci attend un tableau `sources` avec un type par élément).
        """
        sources = []
        for t in (texts or []):
            sources.append({"type": "text", "title": t.get("title", ""), "content": t.get("text", "")})
        for u in (urls or []):
            sources.append({"type": "url", "url": u})

        logger.info("add-knowledge-base-sources : kb=%s envoi de %d source(s)", knowledge_base_id, len(sources))
        response = self._client.post(f"/add-knowledge-base-sources/{knowledge_base_id}", json={"sources": sources})
        response.raise_for_status()
        return response.json()

    def publish_agent(self, agent_id: str, version: int) -> dict:
        """
        Publie la version `version` de l'agent (brouillon courant) pour la
        rendre effectivement appelable. Utilise /publish-agent-version/
        {agent_id} — l'ancien /publish-agent/{agent_id} est annoncé comme
        déprécié par Retell (notice reçue le 24/08/2026, retrait à venir),
        migré ici avant que ça ne casse en production.

        Découverte le 28/12/2026 : contrairement à l'ancien endpoint, celui-
        ci EXIGE un corps JSON avec un champ "version" (entier) — un appel
        sans corps renvoie 400 Bad Request. `version` doit être le numéro de
        version renvoyé par create-agent/update-agent juste avant (le
        brouillon qu'on vient de créer/modifier), pas un numéro arbitraire.
        """
        response = self._client.post(f"/publish-agent-version/{agent_id}", json={"version": version})
        response.raise_for_status()
        # Certaines réponses de succès de cet endpoint arrivent sans corps
        # (ou avec un corps non-JSON) — on ne bloque pas là-dessus, la
        # valeur de retour n'est de toute façon pas utilisée par provision_agent.
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {}

    def provision_agent(
        self,
        name: str,
        system_prompt: str,
        language: str,
        model: str,
        voice_id: str,
        pms_enabled: bool = False,
        ticketing_enabled: bool = False,
        kyc_enabled: bool = False,
        whatsapp_enabled: bool = False,
        meeting_booking_enabled: bool = False,
        callboxai_agent_id: str | None = None,
        organization_id: str | None = None,
        public_base_url: str | None = None,
        existing_agent_id: str | None = None,
        existing_llm_id: str | None = None,
        knowledge_base_id: str | None = None,
        extra_tools: list[dict] | None = None,
    ) -> dict:
        """
        Crée (ou MET À JOUR si existing_agent_id/existing_llm_id sont
        fournis) tout ce qu'il faut côté Retell pour qu'un agent CallBoxAI
        soit réellement appelable : le LLM (prompt, outils éventuels),
        l'agent vocal (voix), puis publie la nouvelle version. Retourne
        {"agent_id": ..., "llm_id": ...}.

        Mettre à jour plutôt que recréer (section 16) évite d'accumuler des
        agents Retell orphelins à chaque modification (voix, prompt...) —
        chaque appel à provision_agent() sans ces deux paramètres créait
        auparavant un TOUT NOUVEL agent, jamais nettoyé côté Retell.

        C'est cette méthode qui rend l'intégration Retell invisible pour le
        client final (section 1 : "AI Contact Center as a Service") — il n'a
        jamais besoin de connaître ni de manipuler le dashboard Retell.

        Si pms_enabled est vrai ET qu'une organization_id/public_base_url
        sont fournies, l'agent reçoit les outils de consultation/réservation
        PMS EN DIRECT pendant l'appel (section 16). Si kyc_enabled est vrai
        (avec callboxai_agent_id fourni), l'agent reçoit l'outil d'envoi du
        lien KYC (section 41). Si whatsapp_enabled est vrai, l'agent reçoit
        l'outil d'envoi WhatsApp (section 42). Si meeting_booking_enabled
        est vrai (avec callboxai_agent_id fourni), l'agent reçoit l'outil de
        réservation de rendez-vous (section 42, prospection B2B). Sans ces
        informations, l'agent se crée quand même, simplement sans ces
        outils — résilience (section 29), pas de blocage sur une
        configuration manquante.

        extra_tools (intégration Bob, contrat bob-callboxai-openapi-v1.yaml) :
        outils supplémentaires déjà entièrement construits par l'appelant
        (URL, schéma...), ajoutés tels quels — utilisé quand le jeu d'outils
        ne correspond à aucun des toggles ci-dessus (ex. agence immobilière
        Bob, dont les outils interrogent un système tiers, pas le nôtre).
        """
        tools: list[dict] = list(extra_tools or [])
        if pms_enabled and organization_id and public_base_url:
            tools += _build_pms_tools(organization_id, public_base_url)
        if kyc_enabled and organization_id and callboxai_agent_id and public_base_url:
            tools += _build_kyc_tools(organization_id, callboxai_agent_id, public_base_url)
        if whatsapp_enabled and organization_id and callboxai_agent_id and public_base_url:
            tools.append(_build_whatsapp_tool(organization_id, callboxai_agent_id, public_base_url))
        if meeting_booking_enabled and organization_id and callboxai_agent_id and public_base_url:
            tools.append(_build_meeting_tool(organization_id, callboxai_agent_id, public_base_url))
        if ticketing_enabled and organization_id and public_base_url:
            tools.append(_build_ticket_lookup_tool(organization_id, public_base_url))
        if public_base_url:
            # Inconditionnel (section 42/43) : concerne tout appel enregistré,
            # pas seulement certaines catégories d'agents.
            tools.append(_build_recording_consent_tool(public_base_url))
            tools.append(_build_do_not_call_tool(public_base_url))
            # Inconditionnel également (section 10/42) : utile à n'importe
            # quel agent, pas seulement ceux avec une base de connaissances
            # déjà riche — c'est justement quand elle est incomplète que ça compte.
            tools.append(_build_knowledge_gap_tool(public_base_url))
        tools = tools or None

        webhook_url = f"{public_base_url.rstrip('/')}/webhooks/retell" if public_base_url else None
        prompt = system_prompt or f"Tu es {name}, un assistant vocal utile."

        if existing_agent_id and existing_llm_id:
            self.update_llm(existing_llm_id, general_prompt=prompt, model=model, tools=tools, knowledge_base_id=knowledge_base_id)
            updated_agent = self.update_agent(
                existing_agent_id, voice_id=voice_id, language=_language_code(language),
                webhook_url=webhook_url, llm_id=existing_llm_id,
            )
            self.publish_agent(existing_agent_id, updated_agent.get("version", 0))
            return {"agent_id": existing_agent_id, "llm_id": existing_llm_id}

        llm = self.create_llm(general_prompt=prompt, model=model, tools=tools, knowledge_base_id=knowledge_base_id)
        agent = self.create_retell_agent(
            name=name, llm_id=llm["llm_id"], voice_id=voice_id, language=_language_code(language), webhook_url=webhook_url
        )
        self.publish_agent(agent["agent_id"], agent.get("version", 0))
        return {"agent_id": agent["agent_id"], "llm_id": llm["llm_id"]}

    def create_web_call(self, agent_id: str | None = None) -> dict:
        """
        Crée une session d'appel Web (WebRTC, section 16) : permet de tester
        la conversation vocale en direct depuis le navigateur, sans passer
        par un numéro de téléphone ni par Twilio. Retourne access_token,
        call_id, transport et ice_servers — le frontend (SDK 3.x,
        RetellWebClient.startCall(), transport "gateway") a besoin des
        QUATRE pour se connecter, pas seulement de l'access_token.

        Migré le 28/12/2026 : /v2/create-web-call renvoie désormais
        HTTP 400 "Deprecated API usage is no longer supported" (retiré par
        Retell le 30/09/2026, confirmé en conditions réelles) ; remplacé par
        /v3/create-web-call, même corps de requête, réponse enrichie.
        """
        response = self._client.post(
            "/v3/create-web-call",
            json={"agent_id": agent_id or self._agent_id},
        )
        response.raise_for_status()
        return response.json()

    def create_phone_call(self, to_number: str, from_number: str) -> dict:
        """
        Déclenche réellement l'appel (téléphonie + IA en un seul appel API,
        voir note d'architecture ci-dessus). À utiliser à la place de
        TelephonyProvider.make_call() quand VOICE_PROVIDER=retell.
        """
        response = self._client.post(
            "/v2/create-phone-call",
            json={
                "from_number": from_number,
                "to_number": to_number,
                "override_agent_id": self._agent_id,
            },
        )
        response.raise_for_status()
        return response.json()

    def start_conversation(self, call_id: str, system_prompt: str) -> dict:
        # La conversation démarre dès la création de l'appel côté Retell
        # (create_phone_call) — cette méthode ne fait que confirmer l'état.
        return {"call_id": call_id, "status": "started"}

    def get_transcript(self, call_id: str) -> str:
        response = self._client.get(f"/v2/get-call/{call_id}")
        response.raise_for_status()
        data = response.json()
        return data.get("transcript", "")

    def get_summary(self, call_id: str) -> str:
        response = self._client.get(f"/v2/get-call/{call_id}")
        response.raise_for_status()
        data = response.json()
        analysis = data.get("call_analysis") or {}
        return analysis.get("call_summary", "")
