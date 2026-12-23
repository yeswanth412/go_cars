from dataclasses import dataclass
from html import escape


@dataclass(frozen=True)
class RenderedEmailTemplate:
    subject: str
    text_body: str
    html_body: str


def _wrap_html_layout(title: str, preheader: str, body_html: str) -> str:
    safe_title = escape(title)
    safe_preheader = escape(preheader)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
</head>
<body style="margin:0;padding:0;background-color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#0f172a;">
  <span style="display:none!important;visibility:hidden;opacity:0;color:transparent;height:0;width:0;">{safe_preheader}</span>
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#f8fafc;padding:24px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background-color:#ffffff;border:1px solid #e2e8f0;border-radius:14px;overflow:hidden;">
          <tr>
            <td style="background:linear-gradient(135deg,#0f172a 0%,#1e293b 100%);padding:22px 24px;">
              <div style="font-size:20px;font-weight:800;letter-spacing:-0.02em;color:#ffffff;">
                Go<span style="color:#f43f5e;">Cars</span>
              </div>
              <div style="font-size:12px;color:#cbd5e1;margin-top:4px;">Verified Fleet &amp; Executive Mobility</div>
            </td>
          </tr>
          <tr>
            <td style="padding:24px;">
              {body_html}
            </td>
          </tr>
          <tr>
            <td style="background-color:#f8fafc;border-top:1px solid #e2e8f0;padding:16px 24px;font-size:12px;color:#64748b;line-height:1.5;">
              This security message was sent by GoCars. Never share your verification codes or reset links with anyone.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def render_verification_email(
    first_name: str,
    verify_url: str,
    token: str,
    expiry_hours: int,
) -> RenderedEmailTemplate:
    safe_name = escape(first_name or "Customer")
    safe_url = escape(verify_url)
    safe_token = escape(token)
    subject = "Verify your GoCars email address"
    text_body = (
        f"Hello {first_name or 'Customer'},\n\n"
        f"Welcome to GoCars! Please verify your email address by visiting the link below within {expiry_hours} hours:\n"
        f"{verify_url}\n\n"
        f"Verification token: {token}\n\n"
        "If you did not create a GoCars account, you can safely ignore this message.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:800;color:#0f172a;">Verify your email address</h1>
      <p style="margin:0 0 16px;font-size:14px;line-height:1.6;color:#334155;">
        Hello {safe_name}, thank you for registering with GoCars. Confirm your email address below to unlock full account security.
      </p>
      <div style="margin:20px 0;">
        <a href="{safe_url}" style="display:inline-block;background-color:#e11d48;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;padding:12px 22px;border-radius:8px;">
          Verify Email Address
        </a>
      </div>
      <p style="margin:0 0 8px;font-size:12px;color:#64748b;">Or paste this verification token in the app (valid for {expiry_hours} hours):</p>
      <div style="background-color:#f1f5f9;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;font-family:monospace;font-size:12px;word-break:break-all;color:#0f172a;">
        {safe_token}
      </div>
    """
    return RenderedEmailTemplate(
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_layout(subject, "Verify your GoCars account email", body_html),
    )


def render_login_otp_email(
    first_name: str,
    otp_code: str,
    expiry_minutes: int,
    role_hint: str,
) -> RenderedEmailTemplate:
    safe_name = escape(first_name or "User")
    safe_otp = escape(otp_code)
    safe_role = escape(role_hint or "Account")
    subject = f"Your GoCars {otp_code} One-Time Sign-In Code"
    text_body = (
        f"Hello {first_name or 'User'},\n\n"
        f"Use this one-time verification code to sign in to your GoCars {role_hint} account:\n\n"
        f"    {otp_code}\n\n"
        f"This code expires in {expiry_minutes} minutes and can only be used once.\n"
        "If you did not request this sign-in code, please change your password immediately.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:800;color:#0f172a;">One-Time Sign-In Code</h1>
      <p style="margin:0 0 14px;font-size:14px;line-height:1.6;color:#334155;">
        Hello {safe_name}, enter the 6-digit code below to complete your {safe_role} sign-in:
      </p>
      <div style="margin:18px 0;padding:16px;text-align:center;background-color:#f8fafc;border:2px solid #e2e8f0;border-radius:10px;">
        <span style="font-family:monospace;font-size:32px;font-weight:800;letter-spacing:0.22em;color:#e11d48;">{safe_otp}</span>
      </div>
      <p style="margin:0;font-size:13px;color:#475569;line-height:1.5;">
        This code expires in <strong>{expiry_minutes} minutes</strong> and works once. If you did not request this login attempt, secure your account immediately.
      </p>
    """
    return RenderedEmailTemplate(
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_layout(subject, f"Your GoCars OTP is {otp_code}", body_html),
    )


def render_password_reset_email(
    first_name: str,
    reset_url: str,
    token: str,
    expiry_minutes: int,
) -> RenderedEmailTemplate:
    safe_name = escape(first_name or "User")
    safe_url = escape(reset_url)
    safe_token = escape(token)
    subject = "Reset your GoCars password"
    text_body = (
        f"Hello {first_name or 'User'},\n\n"
        f"We received a request to reset your GoCars password. Open the link below within {expiry_minutes} minutes:\n"
        f"{reset_url}\n\n"
        f"Reset token: {token}\n\n"
        "If you did not request a password reset, you can safely ignore this message.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:800;color:#0f172a;">Password Reset Request</h1>
      <p style="margin:0 0 16px;font-size:14px;line-height:1.6;color:#334155;">
        Hello {safe_name}, click below to choose a new password for your GoCars account. This link expires in {expiry_minutes} minutes.
      </p>
      <div style="margin:20px 0;">
        <a href="{safe_url}" style="display:inline-block;background-color:#0f172a;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;padding:12px 22px;border-radius:8px;">
          Reset Password
        </a>
      </div>
      <p style="margin:0 0 8px;font-size:12px;color:#64748b;">Manual reset token:</p>
      <div style="background-color:#f1f5f9;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;font-family:monospace;font-size:12px;word-break:break-all;color:#0f172a;">
        {safe_token}
      </div>
    """
    return RenderedEmailTemplate(
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_layout(subject, "Reset your GoCars password", body_html),
    )


def render_password_changed_email(first_name: str, timestamp_iso: str) -> RenderedEmailTemplate:
    safe_name = escape(first_name or "User")
    safe_ts = escape(timestamp_iso)
    subject = "GoCars Security: Your password was changed"
    text_body = (
        f"Hello {first_name or 'User'},\n\n"
        f"This confirms your GoCars account password was changed on {timestamp_iso}.\n"
        "If you did not authorize this change, contact GoCars Support immediately.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:800;color:#0f172a;">Password Changed Confirmation</h1>
      <p style="margin:0 0 12px;font-size:14px;line-height:1.6;color:#334155;">
        Hello {safe_name}, your GoCars password was updated on <strong>{safe_ts}</strong>.
      </p>
      <p style="margin:0;font-size:13px;color:#b91c1c;">
        If you did not perform this action, please reset your password immediately or contact support.
      </p>
    """
    return RenderedEmailTemplate(
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_layout(subject, "GoCars password updated", body_html),
    )


def render_security_alert_email(first_name: str, action_summary: str, timestamp_iso: str) -> RenderedEmailTemplate:
    safe_name = escape(first_name or "User")
    safe_action = escape(action_summary)
    safe_ts = escape(timestamp_iso)
    subject = "GoCars Account Security Notification"
    text_body = (
        f"Hello {first_name or 'User'},\n\n"
        f"Security notice: {action_summary} at {timestamp_iso}.\n"
        "If this was you, no action is needed.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:800;color:#0f172a;">Account Security Notice</h1>
      <p style="margin:0 0 12px;font-size:14px;line-height:1.6;color:#334155;">
        Hello {safe_name}, we recorded the following security event on your GoCars account:
      </p>
      <div style="background-color:#fff1f2;border:1px solid #fecdd3;border-radius:8px;padding:12px 14px;font-size:13px;color:#881337;margin-bottom:12px;">
        <strong>{safe_action}</strong><br />
        <span>Timestamp: {safe_ts}</span>
      </div>
      <p style="margin:0;font-size:13px;color:#64748b;">
        If this was you, you may safely ignore this notification.
      </p>
    """
    return RenderedEmailTemplate(
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_layout(subject, "GoCars security activity alert", body_html),
    )


def render_magic_login_link_email(
    recipient_email: str,
    verify_url: str,
    expiry_minutes: int,
) -> RenderedEmailTemplate:
    safe_email = escape(recipient_email)
    safe_url = escape(verify_url)
    subject = "Verify your email to enter GoCars"
    text_body = (
        f"Hello,\n\n"
        f"We received a request to access GoCars using {recipient_email}.\n\n"
        f"Click the verification link below to verify your email and choose your GoCars service:\n"
        f"{verify_url}\n\n"
        f"This link expires in {expiry_minutes} minutes.\n"
        "If you did not request this verification link, you can safely ignore this email.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:800;color:#0f172a;">Verify your GoCars access</h1>
      <p style="margin:0 0 14px;font-size:14px;line-height:1.6;color:#334155;">
        Click the button below to verify <strong>{safe_email}</strong> and continue to your GoCars service selector:
      </p>
      <div style="margin:22px 0;">
        <a href="{safe_url}" style="display:inline-block;background-color:#e11d48;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;padding:12px 24px;border-radius:8px;">
          Verify Email &amp; Continue
        </a>
      </div>
      <p style="margin:0 0 8px;font-size:12px;color:#64748b;">Or open this verification link directly:</p>
      <div style="background-color:#f1f5f9;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;font-family:monospace;font-size:12px;word-break:break-all;color:#0f172a;">
        {safe_url}
      </div>
      <p style="margin:14px 0 0;font-size:12px;color:#64748b;">
        This verification link expires in {expiry_minutes} minutes.
      </p>
    """
    return RenderedEmailTemplate(
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_layout(subject, "Click to verify your email and enter GoCars", body_html),
    )
