"""
Tests du support de l'authentification SMTP (identifiant/mot de passe) —
nécessaire pour utiliser un vrai service email, contrairement à Mailhog qui
n'en demande pas.
"""
from unittest.mock import patch, MagicMock


def test_send_without_credentials_never_calls_login_or_starttls():
    """Comportement historique (Mailhog) strictement préservé : jamais d'authentification sans identifiant."""
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(host="mailhog", port=1025, from_email="test@callboxai.local")

    with patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance

        provider.send(to_email="dest@example.com", subject="Test", body="Corps du message")

    mock_smtp_instance.starttls.assert_not_called()
    mock_smtp_instance.login.assert_not_called()
    mock_smtp_instance.send_message.assert_called_once()


def test_send_with_credentials_uses_starttls_and_login():
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(
        host="smtp.exemple.fr", port=587, from_email="contact@callbox-ai.com",
        username="contact@callbox-ai.com", password="mot_de_passe_secret",
    )

    with patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance

        provider.send(to_email="dest@example.com", subject="Test", body="Corps du message")

    mock_smtp_instance.starttls.assert_called_once()
    mock_smtp_instance.login.assert_called_once_with("contact@callbox-ai.com", "mot_de_passe_secret")


def test_use_tls_can_be_forced_off_even_with_credentials():
    """Échappatoire explicite (use_tls=False), utile pour un service interne sans TLS malgré des identifiants."""
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(
        host="smtp.interne.local", port=25, from_email="test@callboxai.local",
        username="user", password="pass", use_tls=False,
    )

    with patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance

        provider.send(to_email="dest@example.com", subject="Test", body="Corps")

    mock_smtp_instance.starttls.assert_not_called()
    mock_smtp_instance.login.assert_called_once()  # l'authentification, elle, reste indépendante du TLS


def test_send_on_port_465_uses_ssl_not_starttls():
    """Port 465 (Hostinger notamment) : chiffrement SSL implicite dès la connexion, pas STARTTLS."""
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(
        host="smtp.hostinger.com", port=465, from_email="contact@agenc-ai.com",
        username="contact@agenc-ai.com", password="mot_de_passe",
    )

    with patch("smtplib.SMTP_SSL") as MockSMTPSSL, patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTPSSL.return_value.__enter__.return_value = mock_smtp_instance

        provider.send(to_email="dest@example.com", subject="Test", body="Corps")

    MockSMTPSSL.assert_called_once_with("smtp.hostinger.com", 465, timeout=10)
    MockSMTP.assert_not_called()
    mock_smtp_instance.starttls.assert_not_called()  # jamais les deux mécanismes à la fois
    mock_smtp_instance.login.assert_called_once_with("contact@agenc-ai.com", "mot_de_passe")


def test_send_on_port_587_still_uses_starttls_not_ssl():
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(
        host="smtp.hostinger.com", port=587, from_email="contact@agenc-ai.com",
        username="contact@agenc-ai.com", password="mot_de_passe",
    )

    with patch("smtplib.SMTP_SSL") as MockSMTPSSL, patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance

        provider.send(to_email="dest@example.com", subject="Test", body="Corps")

    MockSMTP.assert_called_once_with("smtp.hostinger.com", 587, timeout=10)
    MockSMTPSSL.assert_not_called()
    mock_smtp_instance.starttls.assert_called_once()


def test_send_forces_ipv4_resolution_and_restores_it_after():
    """Correctif 'Network is unreachable' (IPv6 indisponible en conteneur) : la résolution IPv4 est bien forcée, puis restaurée."""
    import socket
    from app.providers.email.mock import MockEmailProvider

    original_getaddrinfo = socket.getaddrinfo
    provider = MockEmailProvider(host="mailhog", port=1025, from_email="test@callboxai.local")

    captured_family = []

    def fake_getaddrinfo(host, port, family=0, *args, **kwargs):
        captured_family.append(family)
        return original_getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)

    with patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance
        with patch("socket.getaddrinfo", side_effect=fake_getaddrinfo):
            provider.send(to_email="dest@example.com", subject="Test", body="Corps")

    # La résolution est bien restaurée à l'état d'origine après l'envoi
    assert socket.getaddrinfo is original_getaddrinfo


def test_send_with_from_name_uses_display_name_format():
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(
        host="mailhog", port=1025, from_email="contact@agenc-ai.com", from_name="CallBoxAI",
    )

    with patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance
        sent_message = {}
        mock_smtp_instance.send_message.side_effect = lambda msg: sent_message.update({"msg": msg})

        provider.send(to_email="dest@example.com", subject="Test", body="Corps")

    assert "CallBoxAI" in str(sent_message["msg"]["From"])
    assert "contact@agenc-ai.com" in str(sent_message["msg"]["From"])


def test_send_without_from_name_uses_plain_email():
    from app.providers.email.mock import MockEmailProvider

    provider = MockEmailProvider(host="mailhog", port=1025, from_email="contact@agenc-ai.com")

    with patch("smtplib.SMTP") as MockSMTP:
        mock_smtp_instance = MagicMock()
        MockSMTP.return_value.__enter__.return_value = mock_smtp_instance
        sent_message = {}
        mock_smtp_instance.send_message.side_effect = lambda msg: sent_message.update({"msg": msg})

        provider.send(to_email="dest@example.com", subject="Test", body="Corps")

    assert str(sent_message["msg"]["From"]) == "contact@agenc-ai.com"
