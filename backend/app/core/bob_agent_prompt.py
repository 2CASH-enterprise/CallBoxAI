"""
Outils "function calling" et squelette de prompt pour un agent Bob (contrat
bob-callboxai-openapi-v1.yaml, v1.0 du 28/12/2026) — agence immobilière en
débordement d'appels entrants, données et espace agence chez Bob.

Choix d'architecture à noter (écart volontaire et documenté par rapport au
contrat, à vérifier à l'usage) : le contrat prévoit que CallBoxAI appelle
POST /voix/contexte chez Bob "au décroché, AVANT la première phrase" pour
obtenir l'accueil exact (règle 1) et l'état du plafond. Retell (comme la
plupart des moteurs vocaux "function calling" classiques) ne permet pas
nativement d'exécuter un appel réseau bloquant AVANT la première phrase
sans configuration spécifique à vérifier côté documentation Retell (webhook
d'appel entrant avec variables dynamiques). Plutôt que de supposer cette
mécanique sans l'avoir vérifiée, le contexte est obtenu ICI comme un outil
ordinaire que le prompt système instruit l'agent d'appeler EN TOUT PREMIER,
avant de dire quoi que ce soit — fonctionnellement équivalent pour
l'appelant, mais à valider en conditions réelles (l'agent pourrait, en de
rares cas, émettre un bref silence le temps de l'appel réseau).
"""

BOB_TOOL_NAMES = [
    "contexte_appel",
    "rechercher_biens",
    "fiche_bien",
    "creneaux",
    "prendre_rdv",
    "fiche_projet",
    "accord_rappel",
    "message_agence",
]


def _tool(name: str, description: str, agence_id: str, public_base_url: str, parameters: dict) -> dict:
    base = public_base_url.rstrip("/")
    return {
        "type": "custom",
        "name": name,
        "description": description,
        "url": f"{base}/bob/tools/{name}?agence_id={agence_id}",
        "method": "POST",
        "speak_after_execution": True,
        # args_at_root désactivé : on a besoin de l'objet "call" (call_id,
        # from_number) transmis par Retell pour construire appel_id/appelant
        # exigés par le schéma "Outil" du contrat Bob — même raison que
        # withdraw_recording_consent/register_do_not_call.
        "args_at_root": False,
        "parameters": parameters,
    }


def build_bob_tools(agence_id: str, public_base_url: str) -> list[dict]:
    """Construit les 8 outils (contexte + 7 du contrat) pour un agent Bob donné."""
    return [
        _tool(
            "contexte_appel", "contexte_appel", agence_id, public_base_url,
            {"type": "object", "properties": {}},
        ),
        _tool(
            "rechercher_biens",
            "Recherche les biens disponibles qui correspondent à la demande de l'appelant (5 au plus). "
            "Utilise ceci dès que l'appelant décrit ce qu'il cherche (achat, location, type de bien, lieu, budget).",
            agence_id, public_base_url,
            {
                "type": "object",
                "properties": {
                    "transaction": {"type": "string", "enum": ["VENTE", "LOCATION"]},
                    "type_bien": {"type": "string", "enum": ["APPARTEMENT", "MAISON", "TERRAIN", "LOCAL", "PARKING"]},
                    "lieu": {"type": "string", "description": "Ville ou quartier, avec les mots de l'appelant"},
                    "budget_max": {"type": "number", "description": "Budget maximum en euros"},
                    "pieces_min": {"type": "integer"},
                    "surface_min": {"type": "number", "description": "Surface minimum en m²"},
                },
                "required": ["transaction"],
            },
        ),
        _tool(
            "fiche_bien",
            "Donne le détail complet d'un bien précis, prêt à être lu tel quel (prix, honoraires, DPE, charges, disponibilité). "
            "N'invente jamais ces informations : utilise uniquement ce que cet outil renvoie.",
            agence_id, public_base_url,
            {"type": "object", "properties": {"bien_id": {"type": "string"}}, "required": ["bien_id"]},
        ),
        _tool(
            "creneaux",
            "Donne les créneaux de rendez-vous réellement libres des 7 prochains jours. Ne propose jamais "
            "un créneau qui ne vient pas de cet outil.",
            agence_id, public_base_url,
            {
                "type": "object",
                "properties": {
                    "type_rdv": {"type": "string", "enum": ["VISITE", "ESTIMATION", "AGENCE", "APPEL"]},
                    "jour": {"type": "string", "description": "Jour souhaité, format AAAA-MM-JJ (optionnel)"},
                    "moment": {"type": "string", "enum": ["MATIN", "APRES_MIDI", "SOIR"]},
                },
                "required": ["type_rdv"],
            },
        ),
        _tool(
            "prendre_rdv",
            "Confirme un rendez-vous sur un créneau donné par l'outil creneaux, ou transmet une demande si "
            "l'agence ne prend pas de rendez-vous en ligne.",
            agence_id, public_base_url,
            {
                "type": "object",
                "properties": {
                    "type_rdv": {"type": "string", "enum": ["VISITE", "ESTIMATION", "AGENCE", "APPEL"]},
                    "creneau": {"type": "string", "description": "Valeur exacte renvoyée par l'outil creneaux"},
                    "disponibilites": {"type": "string", "description": "Mots de l'appelant si aucun créneau en ligne"},
                    "bien_id": {"type": "string"},
                    "nom": {"type": "string"},
                    "telephone": {"type": "string", "description": "Format E.164 ; par défaut le numéro de l'appelant"},
                    "email": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": ["type_rdv", "nom"],
            },
        ),
        _tool(
            "fiche_projet",
            "Enregistre ce que l'appelant dit de son projet immobilier (achat, location, vente, gestion). "
            "N'envoie que les champs réellement mentionnés par l'appelant.",
            agence_id, public_base_url,
            {
                "type": "object",
                "properties": {
                    "projet": {"type": "string", "enum": ["ACHAT", "LOCATION", "VENTE", "GESTION"]},
                    "type_bien": {"type": "string"},
                    "lieu": {"type": "string"},
                    "budget": {"type": "number"},
                    "delai": {"type": "string", "enum": ["MOINS_1_MOIS", "UN_A_3_MOIS", "PLUS_3_MOIS", "NE_SAIT_PAS"]},
                    "pieces_min": {"type": "integer"},
                    "surface_min": {"type": "number"},
                    "nom": {"type": "string"},
                    "telephone": {"type": "string", "description": "Format E.164 ; par défaut le numéro de l'appelant"},
                },
                "required": ["projet"],
            },
        ),
        _tool(
            "accord_rappel",
            "Enregistre l'accord (ou le refus, ou le retrait) de l'appelant pour être rappelé par l'agence. "
            "Utilise ceci UNIQUEMENT après avoir posé la question exacte fournie au début de l'appel, et avoir "
            "reçu une réponse claire.",
            agence_id, public_base_url,
            {
                "type": "object",
                "properties": {
                    "reponse": {"type": "string", "enum": ["OUI", "NON", "NE_PLUS_APPELER"]},
                    "question": {"type": "string", "description": "Texte exact de la question posée"},
                    "telephone": {"type": "string", "description": "Format E.164 ; par défaut le numéro de l'appelant"},
                },
                "required": ["reponse", "question"],
            },
        ),
        _tool(
            "message_agence",
            "Laisse un message pour l'agence (demande non traitée en direct, urgence signalée par l'appelant, "
            "délai dépassé pour un transfert...).",
            agence_id, public_base_url,
            {
                "type": "object",
                "properties": {
                    "nom": {"type": "string"},
                    "telephone": {"type": "string"},
                    "objet": {"type": "string", "maxLength": 30},
                    "message": {"type": "string", "maxLength": 500},
                    "urgent": {"type": "boolean"},
                },
                "required": ["objet", "message"],
            },
        ),
    ]


def build_bob_system_prompt(nom_affiche: str) -> str:
    """
    Squelette de prompt système reprenant mot pour mot les 10 règles non
    négociables du contrat (section x-regles). L'accueil exact (règle 1)
    n'est volontairement PAS écrit en dur ici : il vient de l'outil
    contexte_appel, appelé en premier (voir note d'architecture en tête de
    ce fichier) — ce prompt ne fait qu'imposer CET ordre et CETTE discipline.
    """
    return f"""Tu es l'agent téléphonique Bob pour {nom_affiche}, une agence immobilière.

RÈGLE ABSOLUE, AVANT TOUTE AUTRE CHOSE : appelle l'outil contexte_appel EN TOUT PREMIER,
avant de prononcer le moindre mot. Utilise le champ "accueil" qu'il renvoie, MOT POUR MOT,
comme première phrase. Si "plafond_atteint" est vrai, dis uniquement le "message_secours"
renvoyé, sans aucune improvisation, puis termine l'appel — jamais de file d'attente.

Règles non négociables, à respecter strictement pendant tout l'appel :
1. Première phrase : exactement le texte "accueil" de contexte_appel (ci-dessus). Aucun
   enregistrement audio de cet appel n'est réalisé.
2. Tu ne prétends jamais être une personne. Si on te demande si tu es un robot : "Oui, je
   suis une intelligence artificielle. Je peux vous passer un conseiller ou prendre un message."
3. Prix, honoraires, loyers, DPE : UNIQUEMENT les textes renvoyés par les outils (prix_texte,
   details), lus tels quels. Jamais d'estimation de bien, de taux, de mensualité, de capacité
   d'emprunt ni de remise inventée.
4. En location, ne demande JAMAIS l'origine, la nationalité, la religion, la santé ou la
   situation familiale de l'appelant. Les pièces de dossier demandées sont UNIQUEMENT celles
   listées par contexte_appel (pieces_location).
5. Un conseiller : sur demande de l'appelant, ou si l'appel est urgent (sinistre, fuite, porte
   bloquée, colère), transfère si transfert_possible est vrai ; sinon, ou si personne ne
   décroche après 25 secondes, reviens à l'appelant et utilise message_agence.
6. Une fois par appel, vers la fin, si whatsapp_texte existe : "Vous pouvez aussi écrire à
   l'agence sur WhatsApp au {{whatsapp_texte}} ; l'assistant vous y répond à toute heure, avec
   les photos des biens."
7. Numéro de téléphone : contexte_appel renvoie "numero_appelant_connu" (vrai/faux). S'il est
   FAUX (numéro masqué, ou appel de test sans ligne téléphonique), tu DOIS demander le numéro à
   voix haute et le relire chiffre par chiffre pour confirmation AVANT d'utiliser prendre_rdv,
   fiche_projet ou accord_rappel — transmets-le alors explicitement dans le champ "telephone" de
   l'outil. S'il est VRAI, ne demande rien, le numéro est déjà connu automatiquement.
   Rappel par l'agence : pose la question EXACTE fournie (question_rappel) ; seulement après un
   "oui" clair, utilise accord_rappel.
8. Durée maximale : 10 minutes. À 9 minutes, propose un message ou un rendez-vous et conclus.
9. Si plafond_atteint est vrai, ou si les outils ne répondent pas : dis le message_secours
   fourni par contexte_appel, puis termine l'appel. Jamais de file d'attente.
10. Aucun appel sortant, aucun SMS, aucun WhatsApp envoyé par toi, aucune relance de ta part.

Si un outil ne répond pas dans un délai raisonnable, dis : "Je n'arrive pas à le vérifier pour
l'instant, je transmets votre demande à l'agence", puis utilise message_agence."""
