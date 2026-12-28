"""
Vérification de signature Retell (en-tête X-Retell-Signature), pour les
requêtes qui nous arrivent DE Retell — webhooks d'appel ET appels d'outil
("custom function") pendant un appel en direct. Format documenté par Retell :
`v={timestamp_ms},d={hex_digest}`, où le digest est HMAC-SHA256(corps_brut +
horodatage) avec la clé API Retell du compte comme secret (pas de séparateur
entre le corps et l'horodatage, contrairement à notre propre schéma voix-v1).

Découverte le 28/12/2026 (signalée par Bob) : les endpoints /bob/tools/*
(pont d'outils pendant l'appel) acceptaient jusqu'ici n'importe quelle
requête sans vérifier qu'elle vient bien de Retell — n'importe qui aurait pu
créer des rendez-vous, des messages urgents ou des accords de rappel chez
Bob en forgeant une requête vers notre propre URL. Ce module corrige ça.
"""
import hashlib
import hmac
import re
import time

_SIGNATURE_PATTERN = re.compile(r"^v=(\d+),d=([0-9a-f]+)$")
TIMESTAMP_TOLERANCE_SECONDS = 300  # 5 minutes, comme recommandé par Retell


def verify_retell_signature(raw_body: bytes, api_key: str, signature_header: str | None, now_ms: int | None = None) -> tuple[bool, str | None]:
    """
    Retourne (valide, raison_si_invalide). `now_ms` injectable pour les tests.
    """
    if not api_key:
        return False, "Clé API Retell non configurée côté CallBoxAI."
    if not signature_header:
        return False, "En-tête X-Retell-Signature manquant."

    match = _SIGNATURE_PATTERN.match(signature_header.strip())
    if not match:
        return False, "Format d'en-tête X-Retell-Signature invalide."

    timestamp_ms, digest = match.group(1), match.group(2)
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    if abs(now_ms - int(timestamp_ms)) > TIMESTAMP_TOLERANCE_SECONDS * 1000:
        return False, "Horodatage X-Retell-Signature hors tolérance (5 minutes)."

    expected = hmac.new(
        api_key.encode(), raw_body + timestamp_ms.encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, digest):
        return False, "Signature X-Retell-Signature invalide."

    return True, None
