import os
import httpx

r = httpx.post(
    "https://api.retellai.com/v2/create-web-call",
    headers={"Authorization": f"Bearer {os.environ['RETELL_API_KEY']}", "Content-Type": "application/json"},
    json={"agent_id": "agent_589d91f9afab751ee6bcb0ee8c"},
)
print("STATUS", r.status_code)
print("BODY", r.text)
