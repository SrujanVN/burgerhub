"""Optional transactional thank-you notifications for website orders."""

from email.message import EmailMessage
import base64
import logging
import re
import smtplib
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.config import settings

logger = logging.getLogger(__name__)


def _phone_e164(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if value.strip().startswith("+"):
        return f"+{digits}"
    if len(digits) == 10:
        return f"+91{digits}"
    return f"+{digits}"


def _send_email(address: str, subject: str, body: str) -> bool:
    if not all((settings.smtp_host, settings.smtp_from_email)):
        return False
    message = EmailMessage()
    message["From"] = settings.smtp_from_email
    message["To"] = address
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=12) as server:
        server.starttls()
        if settings.smtp_username and settings.smtp_password:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
    return True


def _send_sms(number: str, body: str) -> bool:
    if not all((settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_from_number)):
        return False
    sid = settings.twilio_account_sid
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    payload = urlencode({"To": _phone_e164(number), "From": settings.twilio_from_number, "Body": body}).encode()
    credentials = base64.b64encode(f"{sid}:{settings.twilio_auth_token}".encode()).decode()
    request = Request(url, data=payload, headers={
        "Authorization": f"Basic {credentials}",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urlopen(request, timeout=12) as response:
        return 200 <= response.status < 300


def send_customer_thank_you(order) -> str:
    """Send an itemized order receipt to the customer's email, or SMS as fallback."""
    lines = [
        f"Thank you for ordering from The Burger Hub, {order.customer_name}.",
        f"Order: {order.order_number}",
        f"Fulfilment: {order.fulfillment}",
        "",
        "Your order bill:",
    ]
    lines.extend(
        f"{item.quantity} × {item.item_name}"
        + (f" ({item.variant_name})" if item.variant_name else "")
        + f" @ ₹{item.unit_price} = ₹{item.unit_price * item.quantity}"
        for item in order.items
    )
    lines.extend([
        "",
        f"Subtotal: ₹{order.subtotal}",
        f"Tax: ₹{order.tax}",
        f"Total: ₹{order.total}",
        "Payment status: PENDING",
        "Payment will be arranged manually after the restaurant confirms availability.",
        "Thank you!",
    ])
    body = "\n".join(lines)
    attempted = False
    try:
        email_ready = all((settings.smtp_host, settings.smtp_from_email, settings.smtp_username, settings.smtp_password))
        sms_ready = all((settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_from_number))
        if order.customer_email and email_ready:
            attempted = True
            if _send_email(order.customer_email, f"Your Burger Hub receipt · {order.order_number}", body):
                return "email_sent"
        if order.customer_phone and sms_ready:
            attempted = True
            if _send_sms(order.customer_phone, body):
                return "sms_sent"
    except Exception as error:
        logger.warning("Order %s thank-you notification failed (%s)", order.order_number, type(error).__name__)
        return "failed"
    return "failed" if attempted else "not_configured"


def send_owner_order_email(order) -> str:
    """Email the owner order details using the configured SMTP account."""
    if not all((settings.smtp_host, settings.smtp_from_email)):
        return "not_configured"
    lines = [
        f"New website order: {order.order_number}",
        f"Customer: {order.customer_name}",
        f"Phone: {order.customer_phone}",
        f"Email: {order.customer_email or 'Not provided'}",
        f"Fulfilment: {order.fulfillment}",
        f"Payment status: PENDING ({order.payment_method})",
        "",
        "Items:",
    ]
    lines.extend(
        f"{item.quantity} × {item.item_name}"
        + (f" ({item.variant_name})" if item.variant_name else "")
        for item in order.items
    )
    lines.extend(["", f"Subtotal: ₹{order.subtotal}", f"Tax: ₹{order.tax}", f"Total: ₹{order.total}"])
    if order.address:
        lines.append(f"Address: {order.address}")
    if order.notes:
        lines.append(f"Customer notes: {order.notes}")
    try:
        if _send_email(settings.owner_order_email, f"New Burger Hub order {order.order_number}", "\n".join(lines)):
            return "sent"
    except Exception as error:
        logger.warning("Owner email order notification failed for %s (%s)", order.order_number, type(error).__name__)
        return "failed"
    return "not_configured"
