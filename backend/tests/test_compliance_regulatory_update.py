"""
Tests du correctif réglementaire France (décret n°2026-662 du 23/07/2026,
loi n°2025-594) : pause méridienne obligatoire, jours fériés, validité du
consentement limitée à 1 an, maximum 4 appels (tentative comprise) par
consommateur sur 30 jours glissants.
"""
from datetime import datetime, timedelta

from app.core.compliance import check_compliance
from app.core.french_holidays import french_public_holidays, is_french_public_holiday
from tests.conftest import auth_headers, register_user


def setup_org(client):
    token, org_id = register_user(client)
    return {**auth_headers(token), "x-organization-id": org_id}


class FakeAgent:
    def __init__(self, source_template):
        self.source_template = source_template


# ---------- Jours fériés ----------

def test_known_french_holidays_2026():
    holidays = french_public_holidays(2026)
    from datetime import date
    assert date(2026, 1, 1) in holidays  # Jour de l'an
    assert date(2026, 5, 1) in holidays  # Fête du travail
    assert date(2026, 7, 14) in holidays  # Fête nationale
    assert date(2026, 12, 25) in holidays  # Noël
    assert date(2026, 4, 6) in holidays  # Lundi de Pâques 2026 (Pâques le 5 avril 2026)


def test_is_french_public_holiday_true_on_christmas():
    from datetime import date
    assert is_french_public_holiday(date(2026, 12, 25)) is True


def test_is_french_public_holiday_false_on_ordinary_day():
    from datetime import date
    assert is_french_public_holiday(date(2026, 9, 8)) is False  # mardi ordinaire


def test_france_blocks_on_public_holiday_even_on_a_weekday(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960001"}, headers=headers).json()

    # 25 décembre 2026 tombe un vendredi, dans les horaires légaux, mais jour férié
    now = datetime(2026, 12, 25, 14, 0)
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2b"), uuid_module.UUID(contact["id"]), now
    )
    assert allowed is False
    assert "férié" in reason.lower()


# ---------- Pause méridienne obligatoire ----------

def test_france_blocks_during_lunch_break(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960002"}, headers=headers).json()

    # Mardi 13h30 — dans l'ancien créneau continu 10h-20h, mais dans la pause méridienne désormais exclue
    now = datetime(2026, 9, 8, 13, 30)
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2b"), uuid_module.UUID(contact["id"]), now
    )
    assert allowed is False
    assert "horaires" in reason.lower()


def test_france_allows_just_before_lunch_break(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960003"}, headers=headers).json()

    now = datetime(2026, 9, 8, 12, 59)  # mardi, juste avant la pause
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2b"), uuid_module.UUID(contact["id"]), now
    )
    assert allowed is True


def test_france_allows_just_after_lunch_break(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960004"}, headers=headers).json()

    now = datetime(2026, 9, 8, 14, 0)  # mardi, juste après la pause
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2b"), uuid_module.UUID(contact["id"]), now
    )
    assert allowed is True


# ---------- Validité du consentement limitée à 1 an ----------

def test_france_b2c_consent_older_than_one_year_is_expired(client, db_session):
    import uuid as uuid_module
    from app.models.consent_record import ConsentRecord

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960005"}, headers=headers).json()
    contact_id = uuid_module.UUID(contact["id"])

    db_session.add(ConsentRecord(
        organization_id=org_id, contact_id=contact_id, source="formulaire_web",
        consent_text="Test", consented_at=datetime(2025, 1, 1),
    ))
    db_session.commit()

    now = datetime(2026, 9, 8, 14, 0)  # plus d'un an après le consentement
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2c"), contact_id, now
    )
    assert allowed is False
    assert "consentement" in reason.lower()


def test_france_b2c_consent_within_one_year_is_valid(client, db_session):
    import uuid as uuid_module
    from app.models.consent_record import ConsentRecord

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960006"}, headers=headers).json()
    contact_id = uuid_module.UUID(contact["id"])

    db_session.add(ConsentRecord(
        organization_id=org_id, contact_id=contact_id, source="formulaire_web",
        consent_text="Test", consented_at=datetime(2026, 6, 1),
    ))
    db_session.commit()

    now = datetime(2026, 9, 8, 14, 0)  # moins d'un an après le consentement
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2c"), contact_id, now
    )
    assert allowed is True


# ---------- Maximum 4 appels (tentative comprise) par 30 jours glissants ----------

def test_france_blocks_after_four_attempts_within_30_days(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960007"}, headers=headers).json()
    contact_id = uuid_module.UUID(contact["id"])

    base = datetime(2026, 9, 1, 14, 0)  # mardi, dans les horaires
    results = []
    for day_offset in range(5):
        now = base + timedelta(days=day_offset)
        allowed, reason = check_compliance(
            db_session, org_id, "france", FakeAgent("prospection_b2b"), contact_id, now
        )
        results.append(allowed)

    assert results[:4] == [True, True, True, True]
    assert results[4] is False


def test_france_attempts_older_than_30_days_do_not_count(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+33612960008"}, headers=headers).json()
    contact_id = uuid_module.UUID(contact["id"])

    old_base = datetime(2026, 1, 1, 14, 0)  # jeudi
    for day_offset in range(4):
        check_compliance(db_session, org_id, "france", FakeAgent("prospection_b2b"), contact_id, old_base + timedelta(days=day_offset * 7))

    # Plus de 30 jours après le 4e appel ci-dessus : la fenêtre glissante est repartie à zéro
    now = datetime(2026, 9, 8, 14, 0)
    allowed, reason = check_compliance(
        db_session, org_id, "france", FakeAgent("prospection_b2b"), contact_id, now
    )
    assert allowed is True


def test_cote_ivoire_has_no_attempt_cap(client, db_session):
    import uuid as uuid_module

    headers = setup_org(client)
    org_id = uuid_module.UUID(headers["x-organization-id"])
    contact = client.post("/contacts", json={"phone": "+2250700000099"}, headers=headers).json()
    contact_id = uuid_module.UUID(contact["id"])

    for _ in range(10):
        allowed, reason = check_compliance(db_session, org_id, "cote_ivoire", FakeAgent("prospection_b2b"), contact_id)
        assert allowed is True
