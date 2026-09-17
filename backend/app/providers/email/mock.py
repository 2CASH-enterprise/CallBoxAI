"""
MockEmailProvider — envoie de VRAIS emails SMTP. Vers Mailhog (capteur
d'email de test déjà présent dans docker-compose.yml, section 40.3) par
défaut, sans compte ni coût, consultable sur http://<serveur>:8025 ; ou
vers un vrai service SMTP (adresse professionnelle, SendGrid...) dès que
SMTP_USERNAME/SMTP_PASSWORD sont configurés — la quasi-totalité des
services réels l'exigent, contrairement à Mailhog.
"""
import smtplib
from email.message import EmailMessage

from app.providers.email.base import EmailProvider

# Ports SMTP standards utilisant le chiffrement SSL implicite dès la
# connexion (smtplib.SMTP_SSL), par opposition à STARTTLS (connexion en
# clair d'abord, puis mise à niveau) — deux mécanismes différents, pas
# interchangeables. Beaucoup de services pro (Hostinger notamment)
# recommandent le port 465 en priorité.
_SSL_PORTS = {465}


class MockEmailProvider(EmailProvider):
    def __init__(
        self,
        host: str = "mailhog",
        port: int = 1025,
        from_email: str = "reservations@callboxai.local",
        username: str | None = None,
        password: str | None = None,
        use_tls: bool | None = None,
    ):
        self._host = host
        self._port = port
        self._from_email = from_email
        self._username = username
        self._password = password
        # Par défaut : chiffré dès qu'un identifiant est fourni (tout vrai
        # service l'exige), jamais chiffré sans identifiant (Mailhog, en
        # local, ne le supporte de toute façon pas).
        self._use_tls = use_tls if use_tls is not None else bool(username)

    def send(self, to_email: str, subject: str, body: str, html_body: str | None = None) -> None:
        message = EmailMessage()
        message["From"] = self._from_email
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content(body)
        if html_body:
            message.add_alternative(html_body, subtype="html")

        smtp_class = smtplib.SMTP_SSL if (self._use_tls and self._port in _SSL_PORTS) else smtplib.SMTP
        with smtp_class(self._host, self._port, timeout=10) as smtp:
            if self._use_tls and self._port not in _SSL_PORTS:
                smtp.starttls()
            if self._username and self._password:
                smtp.login(self._username, self._password)
            smtp.send_message(message)
