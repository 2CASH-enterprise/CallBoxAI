import json
import httpx
from app.core.config import settings
from app.core.bob_signature import build_voix_headers

plages = [{"jour": j, "debut": "09:00", "fin": "12:30"} for j in range(5)] + \
         [{"jour": j, "debut": "14:00", "fin": "19:00"} for j in range(5)]

body = {
    "actif": True,
    "nom_affiche": "Agence Test AgenC'AI",
    "ville": None,
    "horaires": plages,
    "fuseau": "Europe/Paris",
    "transfert": {"numero": "+33783000334", "plages": plages},
    "plafond_minutes_mois": 300,
    "voix": "cartesia-Emma",
}

raw = json.dumps(body).encode()
headers = {**build_voix_headers(settings.bob_callbox_secret, raw), "Content-Type": "application/json"}

r = httpx.put(
    "http://localhost:8000/api/bob/agences/fa6cd2cb-5477-4f4a-b580-75a493e8c2b9",
    content=raw,
    headers=headers,
    timeout=30,
)
print("STATUS", r.status_code)
print("BODY", r.text)
