import json
import httpx
from app.core.config import settings
from app.core.bob_signature import build_voix_headers

raw = b""
headers = {**build_voix_headers(settings.bob_callbox_secret, raw), "Content-Type": "application/json"}

r = httpx.post(
    "http://localhost:8000/api/bob/agences/fa6cd2cb-5477-4f4a-b580-75a493e8c2b9/essai",
    content=raw,
    headers=headers,
    timeout=30,
)
print("STATUS", r.status_code)
print("BODY", r.text)
