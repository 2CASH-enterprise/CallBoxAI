"""
Version HTML des articles de newsletter — même esprit que
prospecting_email_html.py, avec un ajout obligatoire : le lien de
désabonnement (exigence légale pour toute communication marketing
récurrente, pas seulement une bonne pratique).
"""
import html

NAVY = "#0D1220"
SIGNAL = "#12B886"
SIGNAL_SOFT = "#E3F8EF"
MUTED = "#64687A"
LINE = "#E1E3DC"


def build_newsletter_email_html(title: str, plain_content: str, cta_text: str, cta_url: str, unsubscribe_url: str) -> str:
    escaped_title = html.escape(title)
    paragraphs = [html.escape(p).replace("\n", "<br>") for p in plain_content.split("\n\n") if p.strip()]
    content_html = "".join(f'<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:{NAVY};">{p}</p>' for p in paragraphs)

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
              <h1 style="margin:0 0 20px;font-size:22px;font-weight:700;color:{NAVY};letter-spacing:-0.01em;">
                {escaped_title}
              </h1>
              {content_html}
            </td>
          </tr>

          <tr>
            <td style="padding:8px 32px 32px;" align="center">
              <a href="{cta_url}" style="display:inline-block;background-color:{SIGNAL};color:#FFFFFF;font-size:15px;font-weight:600;text-decoration:none;padding:14px 32px;border-radius:10px;">
                {html.escape(cta_text)}
              </a>
            </td>
          </tr>

          <tr>
            <td style="padding:20px 32px;background-color:#F4F5F1;border-top:1px solid {LINE};">
              <p style="margin:0 0 8px;font-size:11.5px;color:{MUTED};text-align:center;">
                CallBoxAI — un agent vocal IA qui répond à vos appels, en continu
              </p>
              <p style="margin:0;font-size:11px;color:{MUTED};text-align:center;">
                <a href="{unsubscribe_url}" style="color:{MUTED};text-decoration:underline;">Se désabonner de cette newsletter</a>
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""
