"""
Signature "voix-v1" du contrat Bob ↔ CallBoxAI (bob-callboxai-openapi-v1.yaml,
version 1.0 du 28/12/2026) — HMAC-SHA256 partagé dans les deux sens :
- Bob nous appelle (PUT/DELETE/consommation/essai) : on VÉRIFIE sa signature.
- Nous appelons Bob (voix/contexte, voix/outils/*, voix/fin-appel) : on la
  CALCULE avant d'envoyer la requête.

Principe du contrat : HMAC-SHA256(secret, "<horodatage_unix>.<corps_brut>"),
secret partagé BOB_CALLBOX_SECRET (jamais dans un dépôt, un journal ou une
conversation — ajouté manuellement sur le serveur avec `read -s`), tolérance
de 5 minutes sur l'horodatage, comparaison à temps constant (hmac.compare_digest).
Corps vide ("") pour une requête GET, jamais None.
"""
import hashlib
import hmac
import time

VOIX_VERSION = "1"
TIMESTAMP_TOLERANCE_SECONDS = 5 * 60


def compute_voix_signature(secret: str, timestamp: str, raw_body: bytes | str) -> str:
    """
    Retourne la valeur EXACTE attendue dans l'en-tête X-Voix-Signature,
    préfixe "sha256=" inclus — jamais le hex seul, pour éviter une
    comparaison qui "réussirait" par erreur de format ailleurs dans le code.
    """
    if isinstance(raw_body, str):
        raw_body = raw_body.encode("utf-8")
    message = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_voix_headers(secret: str, raw_body: bytes | str = b"") -> dict[str, str]:
    """
    En-têtes complets à envoyer sur une requête SORTANTE vers Bob (section
    "Chez Bob" du contrat) : horodatage généré ici, signature calculée dessus.
    """
    timestamp = str(int(time.time()))
    return {
        "X-Voix-Version": VOIX_VERSION,
        "X-Voix-Horodatage": timestamp,
        "X-Voix-Signature": compute_voix_signature(secret, timestamp, raw_body),
    }


def verify_voix_signature(
    secret: str,
    version_header: str | None,
    timestamp_header: str | None,
    signature_header: str | None,
    raw_body: bytes,
    now: int | None = None,
) -> tuple[bool, str | None]:
    """
    Vérifie une requête ENTRANTE (section "Chez CallBoxAI" du contrat, Bob
    nous appelle). Retourne (valide, motif_si_invalide). Ne lève jamais
    d'exception sur une en-tête manquante ou malformée — un contrat externe
    mal respecté par l'autre partie doit produire un refus propre (401),
    jamais une erreur 500 côté CallBoxAI (résilience, section 29).
    """
    if version_header != VOIX_VERSION:
        return False, "X-Voix-Version manquant ou invalide (doit être '1')."
    if not timestamp_header or not timestamp_header.isdigit():
        return False, "X-Voix-Horodatage manquant ou invalide."
    if not signature_header or not signature_header.startswith("sha256="):
        return False, "X-Voix-Signature manquante ou mal formée."

    now = now if now is not None else int(time.time())
    timestamp = int(timestamp_header)
    if abs(now - timestamp) > TIMESTAMP_TOLERANCE_SECONDS:
        return False, "X-Voix-Horodatage hors de la tolérance de 5 minutes."

    expected = compute_voix_signature(secret, timestamp_header, raw_body)
    if not hmac.compare_digest(expected, signature_header):
        return False, "Signature invalide."

    return True, None
