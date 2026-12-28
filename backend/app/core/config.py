"""
Configuration centrale de l'application.
Toutes les valeurs sont lues depuis des variables d'environnement,
avec des valeurs par défaut adaptées au développement local
sans dépendance payante (voir section 40 du cahier des charges).
"""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Base de données : SQLite par défaut en dev/tests, Postgres en docker-compose/prod
    database_url: str = "sqlite:///./dev.db"

    # Sélection des providers (abstraction, section 5 du cahier des charges)
    # "mock" = simulation sans coût. En production : "twilio", "retell", etc.
    telephony_provider: str = "mock"
    voice_provider: str = "mock"
    messaging_provider: str = "mock"
    kyc_provider: str = "manual_review"

    # Identifiants des fournisseurs réels (section 16 du cahier des charges).
    # Vides par défaut : tant qu'ils ne sont pas renseignés ET que
    # telephony_provider/voice_provider ne valent pas "twilio"/"retell",
    # AUCUN appel réel n'est déclenché — donc AUCUN coût tant que vous ne
    # changez pas explicitement ces deux réglages en connaissance de cause.
    retell_api_key: str = ""
    retell_agent_id: str = ""
    # Utilisés uniquement pour la création AUTOMATIQUE d'agents (section 16) :
    # modèle LLM et voix par défaut appliqués à chaque agent créé côté Retell.
    # "cartesia-Emma" : voix francophone validée en conditions réelles comme
    # la plus naturelle pour ce cas d'usage (Sénégal/Congo-Brazzaville).
    # Chaque agent peut définir sa propre voix (Agent.voice_id) pour
    # remplacer ce réglage par défaut.
    retell_default_llm_model: str = "gpt-4o-mini"
    retell_default_voice_id: str = "cartesia-Emma"

    # Coût réel par minute d'appel (section 40 — suivi interne de marge,
    # JAMAIS exposé au client) : ce que VOUS payez à Retell/Twilio, distinct
    # du tarif "employé IA" facturé au client. Valeur par défaut indicative,
    # à ajuster selon vos tarifs réels négociés.
    real_cost_per_minute_fcfa: float = 60.0

    # Facebook Lead Ads (section 42/43) : jeton de vérification du webhook
    # (choisi par vous, communiqué à Meta lors de l'abonnement) et secret de
    # l'app Meta (pour vérifier l'authenticité des notifications reçues).
    facebook_webhook_verify_token: str = ""
    facebook_app_secret: str = ""
    facebook_app_id: str = ""

    # Analyse automatique de site web (outil interne de prospection, jamais
    # visible des clients) : extraction des informations pratiques d'un
    # site (hôtel, cabinet médical...) via un modèle de langage.
    anthropic_api_key: str = ""
    mistral_api_key: str = ""

    # Adresse publique du FRONTEND (ex. "https://app.callbox-ai.com") — utilisée
    # pour rediriger le navigateur du client à la fin du flux OAuth Facebook,
    # distincte de public_base_url qui pointe vers le backend.
    frontend_base_url: str = ""

    # URL publique de CE backend (ex. "http://178.104.56.200:8010"), utilisée
    # pour que Retell puisse appeler nos "outils" (function calling) EN DIRECT
    # pendant un vrai appel (section 16 — intégration PMS en temps réel).
    # Vide par défaut : sans elle, les outils PMS ne sont simplement pas
    # enregistrés côté Retell (résilience, section 29), pas d'erreur bloquante.
    public_base_url: str = ""

    # Email de confirmation (section 12/16) : Mailhog (docker-compose) par
    # défaut, sans compte ni coût. À remplacer par un vrai SMTP en production.
    smtp_host: str = "mailhog"
    smtp_port: int = 1025
    smtp_from_email: str = "reservations@callboxai.local"
    smtp_from_name: str = "CallBoxAI"
    smtp_username: str = ""
    smtp_password: str = ""

    # Appel de démo public depuis la landing page (section 1) : agent_id
    # Retell de l'agent "CallBoxAI Démo" (créé et provisionné une fois via
    # le dashboard normal, comme n'importe quel autre agent), et numéro
    # Retell depuis lequel l'appel est passé. Vides par défaut : sans ces
    # deux valeurs, la démo publique est simplement désactivée plutôt que
    # de planter (résilience, section 29).
    demo_agent_retell_id: str = ""
    demo_from_number: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""

    # Intégration Bob (contrat bob-callboxai-openapi-v1.yaml, v1.0 du
    # 28/12/2026) : CallBoxAI fait la voix et la ligne, en débordement
    # d'appels entrants, pour les agences immobilières gérées par Bob.
    # bob_callbox_secret : secret partagé HMAC "voix-v1" (64 caractères
    # aléatoires) — JAMAIS dans ce dépôt, un journal ou une conversation ;
    # à renseigner manuellement sur le serveur (`read -s`), transmis par
    # Thérèse aux deux parties séparément. Vide par défaut : sans lui,
    # toute requête Bob est refusée (401) plutôt que traitée sans vérification.
    bob_callbox_secret: str = ""
    # Adresse de base de l'API Bob ("Chez Bob" du contrat — outils pendant
    # l'appel, contexte, fin d'appel) que CallBoxAI appelle.
    bob_api_base_url: str = "https://agenc-ai.com/bob/api/v1"

    environment: str = "development"

    # Clé de signature des tokens JWT (section 24 du cahier des charges).
    # IMPORTANT : valeur par défaut UNIQUEMENT pour le développement local.
    # En production, définir SECRET_KEY dans les variables d'environnement
    # avec une vraie valeur aléatoire et secrète (ex. `openssl rand -hex 32`).
    secret_key: str = "dev-secret-key-do-not-use-in-production-change-me"

    class Config:
        env_file = ".env"


settings = Settings()
