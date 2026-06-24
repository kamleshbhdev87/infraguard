"""
alerts/email_alert.py
SMTP email alert delivery.
"""
import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from config.settings import settings

logger = logging.getLogger(__name__)


def send_email_alert(subject: str, body: str) -> bool:
    """
    Send an email alert via SMTP.
    Supports both plain text and HTML body.
    """
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        logger.warning("SMTP credentials not configured — skipping email alert.")
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"InfraGuard <{settings.SMTP_USER}>"
        msg["To"] = settings.ALERT_EMAIL_TO

        # Plain text fallback
        plain_text = body.replace("<br>", "\n").replace("<b>", "").replace("</b>", "")
        msg.attach(MIMEText(plain_text, "plain"))

        # HTML version
        html_body = f"""
        <html><body style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
            <div style="background: #1F4E79; color: white; padding: 16px; border-radius: 4px 4px 0 0;">
                <h2 style="margin: 0;">🛡️ InfraGuard Alert</h2>
            </div>
            <div style="padding: 16px; border: 1px solid #ddd; border-radius: 0 0 4px 4px;">
                {body}
                <hr>
                <p style="color: #888; font-size: 12px;">
                    Reply via WhatsApp to acknowledge or investigate.<br>
                    InfraGuard — Predictive Unix Infrastructure Intelligence
                </p>
            </div>
        </body></html>
        """
        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.sendmail(settings.SMTP_USER, settings.ALERT_EMAIL_TO, msg.as_string())

        logger.info(f"Email alert sent to {settings.ALERT_EMAIL_TO}")
        return True

    except Exception as e:
        logger.error(f"Email send failed: {e}")
        raise
