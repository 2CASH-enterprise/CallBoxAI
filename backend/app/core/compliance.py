"""
Compliance Check (section 42/43 du cahier des charges) — verrou technique
appliqué AVANT de déclencher un appel sortant, selon le marché ciblé par la
campagne. Centralise les règles légales par marché à un seul endroit,
plutôt que dispersées dans les prompts (une nouvelle règle découverte
s'ajoute ici, jamais agent par agent).

Règles confirmées à ce jour (voir échanges avec l'utilisateur) :
- France : depuis le 11 août 2026 (loi n°2025-594 du 30 juin 2025, décret
  n°2026-662 du 23 juillet 2026, article L.223-1 et nouveaux articles
  R.223-1 à R.223-4 du Code de la consommation ; Bloctel a disparu) :
    - le B2C exige un consentement préalable explicite, valable 1 an ; la
      preuve en est conservée 3 ans (ConsentRecord n'est de toute façon
      jamais supprimé — voir purge_old_calls.py, qui ne purge que le
      contenu des appels, jamais les consentements) ;
    - le B2B reste sous "intérêt légitime", pas de consentement requis ;
    - démarchage autorisé du lundi au vendredi, 10h-13h ET 14h-20h (la pause
      méridienne est OBLIGATOIREMENT exclue — ce n'est plus un créneau
      continu 10h-20h comme retenu précédemment) ;
    - jamais un jour férié légal, en plus des week-ends ;
    - maximum 4 appels — tentative comprise, réussie ou non — par
      consommateur sur une fenêtre glissante de 30 jours, pour un même
      professionnel.
- Côte d'Ivoire : Loi n°2013-450, pas d'exigence de consentement préalable
  spécifique au B2C identifiée à ce jour ; aucune restriction d'horaires,
  de jours fériés ou de fréquence d'appel confirmée. Profil volontairement
  permissif tant que non précisé.
- Marché non renseigné (target_market=None) : aucune règle appliquée —
  résilience (section 29), on ne bloque jamais sur une règle qu'on n'a pas
  encore modélisée.
"""
from datetime import datetime, time, timedelta

from app.core.french_holidays import is_french_public_holiday

# Modèles considérés B2C — qualification en cascade se terminant par la
# transmission d'un lead à un commercial humain, jamais de RDV réservé par
# l'IA (contrairement au B2B). Le consentement préalable ne concerne que ces
# catégories, jamais la prospection B2B ("intérêt légitime").
B2C_STYLE_TEMPLATES = {"prospection_b2c", "reactivation", "upsell", "cross_sell"}

MARKET_COMPLIANCE_RULES = {
    "france": {
        "requires_consent_for_b2c": True,
        "consent_validity_days": 365,
        # Deux créneaux distincts : la pause méridienne (13h-14h) est
        # obligatoirement exclue depuis le décret n°2026-662 — jamais un
        # seul créneau continu 10h-20h.
        "calling_windows": [(time(10, 0), time(13, 0)), (time(14, 0), time(20, 0))],
        "calling_days": {0, 1, 2, 3, 4},  # lundi(0) à vendredi(4)
        "excludes_public_holidays": True,
        "max_calls_per_30_days": 4,
    },
    "cote_ivoire": {
        "requires_consent_for_b2c": False,
        "consent_validity_days": None,
        "calling_windows": None,
        "calling_days": None,
        "excludes_public_holidays": False,
        "max_calls_per_30_days": None,
    },
}


def check_compliance(
    db,
    organization_id,
    target_market: str | None,
    agent,
    contact_id,
    now: datetime | None = None,
    campaign_id=None,
) -> tuple[bool, str | None]:
    """
    Retourne (autorisé, motif_si_bloqué). Ne bloque QUE sur une règle
    explicitement modélisée pour le marché ciblé — jamais par défaut.
    Écrit systématiquement une ligne dans le journal d'audit (section
    42/43), autorisé ou bloqué, pour reconstruire après coup "pourquoi cet
    appel a été autorisé". Quand l'appel est autorisé ET que le marché
    impose une limite de fréquence, journalise aussi la tentative
    (CallAttemptLog) pour que cette limite compte les prochaines fois.
    """
    now = now or datetime.utcnow()

    # Liste repoussoir (section 42/43) : vérifiée EN PREMIER, indépendamment
    # du marché — une personne ayant explicitement demandé à ne plus être
    # rappelée ne doit JAMAIS être recontactée, peu importe la campagne.
    from app.models.contact import Contact

    contact = db.query(Contact).filter(Contact.id == contact_id).first()
    if contact and contact.do_not_call:
        _log_compliance_decision(
            db, organization_id, contact_id, campaign_id, "blocked",
            "Contact sur liste repoussoir (opposition explicite).", None,
        )
        return False, "Ce contact a demandé à ne plus être recontacté (liste repoussoir)."

    rules = MARKET_COMPLIANCE_RULES.get(target_market) if target_market else None
    is_b2c_style = agent.source_template in B2C_STYLE_TEMPLATES
    legal_basis = "consentement (B2C)" if is_b2c_style else "intérêt légitime (B2B)"

    if not rules:
        _log_compliance_decision(db, organization_id, contact_id, campaign_id, "allowed", "Marché non modélisé — aucune règle appliquée.", legal_basis)
        return True, None

    # Jours de démarchage autorisés (ex. lundi-vendredi)
    if rules["calling_days"] is not None and now.weekday() not in rules["calling_days"]:
        reason = f"Hors des jours de démarchage autorisés pour le marché '{target_market}'."
        _log_compliance_decision(db, organization_id, contact_id, campaign_id, "blocked", reason, legal_basis)
        return False, reason

    # Jours fériés légaux (décret n°2026-662) : interdits en plus des week-ends
    if rules["excludes_public_holidays"] and is_french_public_holiday(now.date()):
        reason = f"Jour férié légal — démarchage interdit pour le marché '{target_market}'."
        _log_compliance_decision(db, organization_id, contact_id, campaign_id, "blocked", reason, legal_basis)
        return False, reason

    # Horaires légaux de démarchage, s'ils sont définis pour ce marché —
    # autorisé si l'heure actuelle tombe dans AU MOINS UN des créneaux
    # (pause méridienne exclue pour la France : deux créneaux distincts).
    if rules["calling_windows"] is not None:
        current_time = now.time()
        within_any_window = any(start <= current_time <= end for start, end in rules["calling_windows"])
        if not within_any_window:
            reason = f"Hors des horaires de démarchage autorisés pour le marché '{target_market}'."
            _log_compliance_decision(db, organization_id, contact_id, campaign_id, "blocked", reason, legal_basis)
            return False, reason

    # Consentement préalable obligatoire, uniquement pour un agent B2C sur un
    # marché qui l'exige — et seulement s'il est encore valide (pas expiré).
    if rules["requires_consent_for_b2c"] and is_b2c_style:
        from app.api.routes.consent import has_valid_consent

        if not has_valid_consent(db, organization_id, contact_id, max_age_days=rules.get("consent_validity_days"), now=now):
            reason = f"Consentement préalable requis, absent ou expiré (marché '{target_market}', agent B2C)."
            _log_compliance_decision(db, organization_id, contact_id, campaign_id, "blocked", reason, legal_basis)
            return False, reason

    # Maximum N appels (tentative comprise, réussie ou non) par consommateur
    # sur une fenêtre glissante de 30 jours, pour ce professionnel.
    if rules["max_calls_per_30_days"] is not None:
        from app.models.call_attempt_log import CallAttemptLog

        window_start = now - timedelta(days=30)
        recent_attempts = (
            db.query(CallAttemptLog)
            .filter(
                CallAttemptLog.organization_id == organization_id,
                CallAttemptLog.contact_id == contact_id,
                CallAttemptLog.attempted_at >= window_start,
                CallAttemptLog.attempted_at <= now,
            )
            .count()
        )
        if recent_attempts >= rules["max_calls_per_30_days"]:
            reason = f"Limite de {rules['max_calls_per_30_days']} appels par 30 jours glissants déjà atteinte pour ce contact."
            _log_compliance_decision(db, organization_id, contact_id, campaign_id, "blocked", reason, legal_basis)
            return False, reason

    _log_compliance_decision(db, organization_id, contact_id, campaign_id, "allowed", "Toutes les conditions requises sont réunies.", legal_basis)

    # Journalise CETTE tentative avant l'appel réel, pour qu'elle compte dans
    # la limite ci-dessus — y compris si l'appel n'aboutit pas (no_answer /
    # failed en mode Mock), conformément au texte ("tentative comprise").
    if rules["max_calls_per_30_days"] is not None:
        _record_call_attempt(db, organization_id, contact_id, campaign_id, now)

    return True, None


def _record_call_attempt(db, organization_id, contact_id, campaign_id, when: datetime) -> None:
    """
    Résilience (section 29) : un échec d'écriture ne doit jamais empêcher
    l'appel autorisé de se dérouler — au pire, cette tentative ne compte pas
    dans la limite (sens le plus prudent pour l'appelant, pas pour nous).
    """
    from app.models.call_attempt_log import CallAttemptLog

    try:
        db.add(CallAttemptLog(
            organization_id=organization_id, contact_id=contact_id,
            campaign_id=campaign_id, attempted_at=when,
        ))
        db.commit()
    except Exception:
        db.rollback()


def _log_compliance_decision(db, organization_id, contact_id, campaign_id, decision, reason, legal_basis) -> None:
    """
    Résilience (section 29) : un échec d'écriture du journal d'audit ne doit
    JAMAIS empêcher la décision de conformité elle-même de s'appliquer.
    """
    from app.models.compliance_audit_log import ComplianceAuditLog

    try:
        db.add(ComplianceAuditLog(
            organization_id=organization_id, contact_id=contact_id, campaign_id=campaign_id,
            decision=decision, reason=reason, legal_basis=legal_basis,
        ))
        db.commit()
    except Exception:
        db.rollback()
