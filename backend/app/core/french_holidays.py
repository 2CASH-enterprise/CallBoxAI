"""
Jours fériés légaux en France métropolitaine (article L3133-1 du Code du
travail) — utilisé par le Compliance Check (section 42/43) pour exclure ces
jours du démarchage téléphonique, conformément au décret n°2026-662 du 23
juillet 2026 (nouveaux articles R.223-1 à R.223-4 du Code de la
consommation), qui interdit le démarchage les jours fériés en plus des
week-ends.
"""
from datetime import date, timedelta


def _easter_sunday(year: int) -> date:
    """Date de Pâques (calendrier grégorien) — algorithme de Gauss."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def french_public_holidays(year: int) -> set[date]:
    """Les 11 jours fériés légaux en France métropolitaine pour une année donnée."""
    easter = _easter_sunday(year)
    return {
        date(year, 1, 1),            # Jour de l'an
        easter + timedelta(days=1),  # Lundi de Pâques
        date(year, 5, 1),            # Fête du travail
        date(year, 5, 8),            # Victoire 1945
        easter + timedelta(days=39),  # Ascension
        easter + timedelta(days=50),  # Lundi de Pentecôte
        date(year, 7, 14),           # Fête nationale
        date(year, 8, 15),           # Assomption
        date(year, 11, 1),           # Toussaint
        date(year, 11, 11),          # Armistice 1918
        date(year, 12, 25),          # Noël
    }


def is_french_public_holiday(d: date) -> bool:
    return d in french_public_holidays(d.year)
