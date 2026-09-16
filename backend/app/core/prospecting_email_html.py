"""
Version HTML de l'email de prospection (section prospection, outil interne)
— le texte brut reste la version éditable/relue par le Super Admin ; cette
fonction l'enrobe dans une mise en page soignée au moment de l'envoi,
jamais stockée séparément (pas de nouvelle colonne, la cohérence entre
texte et HTML est garantie par construction).

Mise en page pensée pour les clients mail (tableaux, styles en ligne
uniquement — la plupart des clients ignorent <style> et le CSS externe).
"""
import html

NAVY = "#0D1220"
SIGNAL = "#12B886"
SIGNAL_SOFT = "#E3F8EF"
MUTED = "#64687A"
LINE = "#E1E3DC"


def build_html_email(company_name: str, plain_body: str, demo_url: str, pixel_url: str | None = None) -> str:
    """
    `plain_body` est converti tel quel en paragraphes HTML (un <p> par
    saut de ligne double) — reflète fidèlement ce que le Super Admin a
    relu/édité, pas un contenu généré séparément qui pourrait diverger.
    `pixel_url`, si fourni, intègre le pixel de suivi d'ouverture (section
    suivi) juste avant la fermeture du corps — invisible, sans incidence
    sur la mise en page.
    """
    escaped_company = html.escape(company_name)
    paragraphs = [html.escape(p).replace("\n", "<br>") for p in plain_body.split("\n\n") if p.strip()]
    body_html = "".join(f'<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:{NAVY};">{p}</p>' for p in paragraphs)
    pixel_html = f'<img src="{pixel_url}" width="1" height="1" alt="" style="display:none;">' if pixel_url else ""

    return f"""\
<!DOCTYPE html>
<html lang="fr">
<body style="margin:0;padding:0;background-color:#F4F5F1;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:#F4F5F1;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background-color:#FFFFFF;border-radius:16px;overflow:hidden;border:1px solid {LINE};">

          <tr>
            <td style="background-color:{NAVY};padding:28px 32px;">
              <span style="font-size:13px;letter-spacing:0.05em;text-transform:uppercase;color:{SIGNAL};font-weight:600;">CallBoxAI</span>
            </td>
          </tr>

          <tr>
            <td style="padding:32px 32px 8px;">
              <div style="display:inline-block;background-color:{SIGNAL_SOFT};color:{SIGNAL};font-size:11px;font-weight:600;letter-spacing:0.04em;text-transform:uppercase;padding:4px 12px;border-radius:20px;margin-bottom:16px;">
                Démo personnalisée
              </div>
              <h1 style="margin:0 0 20px;font-size:24px;font-weight:700;color:{NAVY};letter-spacing:-0.01em;">
                Votre réceptionniste IA est prêt 🎙️
              </h1>
              {body_html}
            </td>
          </tr>

          <tr>
            <td style="padding:8px 32px 32px;" align="center">
              <a href="{demo_url}" style="display:inline-block;background-color:{SIGNAL};color:#FFFFFF;font-size:15px;font-weight:600;text-decoration:none;padding:14px 32px;border-radius:10px;">
                📞 Tester la réception IA de {escaped_company}
              </a>
            </td>
          </tr>

          <tr>
            <td style="padding:0 32px 32px;">
              <p style="margin:0;font-size:12.5px;color:{MUTED};text-align:center;">
                Ou copiez ce lien dans votre navigateur :<br>
                <a href="{demo_url}" style="color:{SIGNAL};">{demo_url}</a>
              </p>
            </td>
          </tr>

          <tr>
            <td style="padding:20px 32px;background-color:#F4F5F1;border-top:1px solid {LINE};">
              <p style="margin:0;font-size:11.5px;color:{MUTED};text-align:center;">
                CallBoxAI — un agent vocal IA qui répond à vos appels, en continu
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
  {pixel_html}
</body>
</html>"""
