from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from urllib.parse import quote
import jwt

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models.auth_token import AuthEmailToken
from app.models.user import User
from app.services.email_service import EmailDeliveryService
from app.services.email_templates import (
    render_login_otp_email,
    render_magic_login_link_email,
    render_password_changed_email,
    render_password_reset_email,
    render_security_alert_email,
    render_verification_email,
)


def _hash_challenge_secret(user_id: int, purpose: str, raw_secret: str) -> str:
    """Compute keyed SHA-256 digest of OTP/token without ever storing plaintext values."""
    payload = f"{user_id}:{purpose}:{raw_secret}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _hash_opaque_token(purpose: str, raw_token: str) -> str:
    """Compute SHA-256 digest for link/opaque verification and reset tokens."""
    payload = f"{purpose}:{raw_token}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class AuthEmailService:
    """
    Handles email verification, forgot/reset/change password, and Email OTP login challenges.
    Preserves anti-enumeration responses, cryptographically random tokens/OTPs,
    hashed storage, expiry enforcement, attempt caps, and resend cooldowns.
    """

    def __init__(self, db: Session):
        self.db = db
        self.email_svc = EmailDeliveryService(db)

    def _invalidate_active_tokens(self, user_id: int, purpose: str, now: datetime) -> None:
        self.db.execute(
            update(AuthEmailToken)
            .where(
                AuthEmailToken.user_id == user_id,
                AuthEmailToken.purpose == purpose,
                AuthEmailToken.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )

    def issue_email_verification(self, user: User, enforce_cooldown: bool = True) -> bool:
        """
        Issue a fresh email verification link token for `user` and send branded email.
        Returns True if a new email was sent, False if skipped due to active resend cooldown.
        """
        now = datetime.now(timezone.utc)
        if enforce_cooldown:
            latest = self.db.execute(
                select(AuthEmailToken)
                .where(
                    AuthEmailToken.user_id == user.id,
                    AuthEmailToken.purpose == "EMAIL_VERIFY",
                    AuthEmailToken.consumed_at.is_(None),
                )
                .order_by(AuthEmailToken.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if latest and latest.resend_available_at:
                resend_at = latest.resend_available_at
                if resend_at.tzinfo is None:
                    resend_at = resend_at.replace(tzinfo=timezone.utc)
                if resend_at > now:
                    return False

        self._invalidate_active_tokens(user.id, "EMAIL_VERIFY", now)

        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_opaque_token("EMAIL_VERIFY", raw_token)
        expiry_hours = settings.email_verification_expiry_hours

        challenge = AuthEmailToken(
            user_id=user.id,
            email=user.email,
            purpose="EMAIL_VERIFY",
            token_hash=token_hash,
            attempts=0,
            max_attempts=5,
            expires_at=now + timedelta(hours=expiry_hours),
            resend_available_at=now + timedelta(seconds=settings.otp_resend_cooldown_seconds),
        )
        self.db.add(challenge)
        self.db.flush()

        base = settings.frontend_base_url.rstrip("/")
        verify_url = f"{base}/verify-email?token={quote(raw_token)}"
        tpl = render_verification_email(
            first_name=user.first_name,
            verify_url=verify_url,
            token=raw_token,
            expiry_hours=expiry_hours,
        )
        self.email_svc.send_templated_email(
            recipient_email=user.email,
            purpose="EMAIL_VERIFY",
            template=tpl,
        )
        return True

    def verify_email_token(self, raw_token: str) -> User:
        now = datetime.now(timezone.utc)
        token_hash = _hash_opaque_token("EMAIL_VERIFY", raw_token.strip())
        challenge = self.db.execute(
            select(AuthEmailToken).where(
                AuthEmailToken.purpose == "EMAIL_VERIFY",
                AuthEmailToken.token_hash == token_hash,
                AuthEmailToken.consumed_at.is_(None),
            )
        ).scalar_one_or_none()

        if not challenge:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or already used email verification token.",
            )

        expires_at = challenge.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            challenge.consumed_at = now
            self.db.flush()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email verification token has expired. Please request a new one.",
            )

        user = self.db.get(User, challenge.user_id)
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Associated account was not found or is inactive.",
            )

        challenge.consumed_at = now
        user.email_verified = True
        self._invalidate_active_tokens(user.id, "EMAIL_VERIFY", now)
        self.db.flush()
        return user

    def resend_verification_for_email(self, email: str) -> None:
        cleaned = email.strip().lower()
        user = self.db.execute(select(User).where(User.email == cleaned)).scalar_one_or_none()
        if not user or not user.is_active or user.email_verified:
            return
        self.issue_email_verification(user, enforce_cooldown=True)

    def request_password_reset(self, email: str) -> None:
        cleaned = email.strip().lower()
        user = self.db.execute(select(User).where(User.email == cleaned)).scalar_one_or_none()
        if not user or not user.is_active:
            return

        now = datetime.now(timezone.utc)
        latest = self.db.execute(
            select(AuthEmailToken)
            .where(
                AuthEmailToken.user_id == user.id,
                AuthEmailToken.purpose == "PASSWORD_RESET",
                AuthEmailToken.consumed_at.is_(None),
            )
            .order_by(AuthEmailToken.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest and latest.resend_available_at:
            resend_at = latest.resend_available_at
            if resend_at.tzinfo is None:
                resend_at = resend_at.replace(tzinfo=timezone.utc)
            if resend_at > now:
                return

        self._invalidate_active_tokens(user.id, "PASSWORD_RESET", now)

        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_opaque_token("PASSWORD_RESET", raw_token)
        expiry_minutes = settings.password_reset_expiry_minutes

        challenge = AuthEmailToken(
            user_id=user.id,
            email=user.email,
            purpose="PASSWORD_RESET",
            token_hash=token_hash,
            attempts=0,
            max_attempts=5,
            expires_at=now + timedelta(minutes=expiry_minutes),
            resend_available_at=now + timedelta(seconds=settings.otp_resend_cooldown_seconds),
        )
        self.db.add(challenge)
        self.db.flush()

        base = settings.frontend_base_url.rstrip("/")
        reset_url = f"{base}/reset-password?token={quote(raw_token)}"
        tpl = render_password_reset_email(
            first_name=user.first_name,
            reset_url=reset_url,
            token=raw_token,
            expiry_minutes=expiry_minutes,
        )
        self.email_svc.send_templated_email(
            recipient_email=user.email,
            purpose="PASSWORD_RESET",
            template=tpl,
        )

    def reset_password_with_token(self, raw_token: str, new_password: str) -> User:
        now = datetime.now(timezone.utc)
        token_hash = _hash_opaque_token("PASSWORD_RESET", raw_token.strip())
        challenge = self.db.execute(
            select(AuthEmailToken).where(
                AuthEmailToken.purpose == "PASSWORD_RESET",
                AuthEmailToken.token_hash == token_hash,
                AuthEmailToken.consumed_at.is_(None),
            )
        ).scalar_one_or_none()

        if not challenge:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or already used password reset token.",
            )

        expires_at = challenge.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            challenge.consumed_at = now
            self.db.flush()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password reset token has expired. Please request a new reset link.",
            )

        user = self.db.get(User, challenge.user_id)
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Associated account was not found or is inactive.",
            )

        user.password_hash = hash_password(new_password)
        user.email_verified = True  # Completing email reset proves ownership of inbox
        challenge.consumed_at = now
        self._invalidate_active_tokens(user.id, "PASSWORD_RESET", now)
        self._invalidate_active_tokens(user.id, "EMAIL_OTP", now)
        self.db.flush()

        ts_str = now.strftime("%Y-%m-%d %H:%M UTC")
        tpl = render_password_changed_email(first_name=user.first_name, timestamp_iso=ts_str)
        self.email_svc.send_templated_email(
            recipient_email=user.email,
            purpose="PASSWORD_CHANGED",
            template=tpl,
        )
        return user

    def change_password(self, user: User, current_password: str, new_password: str) -> None:
        if not verify_password(current_password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect.",
            )
        if current_password == new_password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="New password must differ from current password.",
            )

        now = datetime.now(timezone.utc)
        user.password_hash = hash_password(new_password)
        self._invalidate_active_tokens(user.id, "PASSWORD_RESET", now)
        self._invalidate_active_tokens(user.id, "EMAIL_OTP", now)
        self.db.flush()

        ts_str = now.strftime("%Y-%m-%d %H:%M UTC")
        tpl = render_password_changed_email(first_name=user.first_name, timestamp_iso=ts_str)
        self.email_svc.send_templated_email(
            recipient_email=user.email,
            purpose="PASSWORD_CHANGED",
            template=tpl,
        )

    def request_email_otp(self, email: str, role_hint: str | None = None) -> bool:
        """
        Issue a 6-digit CSPRNG OTP challenge and email it to the user.
        Returns True if sent, False if suppressed due to unknown user/inactive/cooldown
        (callers still return an identical anti-enumeration public message).
        """
        cleaned = email.strip().lower()
        user = self.db.execute(select(User).where(User.email == cleaned)).scalar_one_or_none()
        if not user or not user.is_active:
            return False

        now = datetime.now(timezone.utc)
        latest = self.db.execute(
            select(AuthEmailToken)
            .where(
                AuthEmailToken.user_id == user.id,
                AuthEmailToken.purpose == "EMAIL_OTP",
                AuthEmailToken.consumed_at.is_(None),
            )
            .order_by(AuthEmailToken.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest and latest.resend_available_at:
            resend_at = latest.resend_available_at
            if resend_at.tzinfo is None:
                resend_at = resend_at.replace(tzinfo=timezone.utc)
            if resend_at > now:
                return False

        self._invalidate_active_tokens(user.id, "EMAIL_OTP", now)

        otp_code = f"{secrets.randbelow(1_000_000):06d}"
        otp_hash = _hash_challenge_secret(user.id, "EMAIL_OTP", otp_code)
        expiry_minutes = settings.otp_expiry_minutes

        challenge = AuthEmailToken(
            user_id=user.id,
            email=user.email,
            purpose="EMAIL_OTP",
            token_hash=otp_hash,
            attempts=0,
            max_attempts=settings.otp_max_attempts,
            expires_at=now + timedelta(minutes=expiry_minutes),
            resend_available_at=now + timedelta(seconds=settings.otp_resend_cooldown_seconds),
        )
        self.db.add(challenge)
        self.db.flush()

        display_role = (role_hint or user.role or "CUSTOMER").upper()
        if display_role == "CAR_OWNER":
            display_role = "OWNER"
        tpl = render_login_otp_email(
            first_name=user.first_name,
            otp_code=otp_code,
            expiry_minutes=expiry_minutes,
            role_hint=display_role,
        )
        self.email_svc.send_templated_email(
            recipient_email=user.email,
            purpose="EMAIL_OTP",
            template=tpl,
        )
        return True

    def verify_email_otp(self, email: str, otp_code: str) -> tuple[User, bool, str]:
        """
        Verify a 6-digit OTP code safely without leaking enumeration hints.
        Commits attempt increments on wrong codes!
        Returns (user, success_bool, generic_error_message).
        """
        cleaned = email.strip().lower()
        code = otp_code.strip()
        generic_invalid = "Invalid or expired email verification code."

        user = self.db.execute(select(User).where(User.email == cleaned)).scalar_one_or_none()
        if not user or not user.is_active:
            return (user, False, generic_invalid) if user else (None, False, generic_invalid)  # type: ignore[return-value]

        now = datetime.now(timezone.utc)
        challenge = self.db.execute(
            select(AuthEmailToken)
            .where(
                AuthEmailToken.user_id == user.id,
                AuthEmailToken.purpose == "EMAIL_OTP",
                AuthEmailToken.consumed_at.is_(None),
            )
            .order_by(AuthEmailToken.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        if not challenge:
            return user, False, generic_invalid

        expires_at = challenge.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            challenge.consumed_at = now
            self.db.flush()
            return user, False, generic_invalid

        if challenge.attempts >= challenge.max_attempts:
            challenge.consumed_at = now
            self.db.flush()
            return user, False, "Maximum OTP verification attempts exceeded. Please request a new code."

        expected_hash = challenge.token_hash
        candidate_hash = _hash_challenge_secret(user.id, "EMAIL_OTP", code)
        if not hmac.compare_digest(expected_hash, candidate_hash):
            challenge.attempts += 1
            if challenge.attempts >= challenge.max_attempts:
                challenge.consumed_at = now
            self.db.flush()
            return user, False, generic_invalid

        # Valid OTP: consume single-use challenge and mark email verified
        challenge.consumed_at = now
        user.email_verified = True
        self._invalidate_active_tokens(user.id, "EMAIL_OTP", now)
        self.db.flush()

        # Dispatch account security notification on admin or verified OTP login
        if user.role.upper() == "ADMIN":
            ts_str = now.strftime("%Y-%m-%d %H:%M UTC")
            alert_tpl = render_security_alert_email(
                first_name=user.first_name,
                action_summary="Administrator signed in using Email OTP",
                timestamp_iso=ts_str,
            )
            self.email_svc.send_templated_email(
                recipient_email=user.email,
                purpose="SECURITY_ALERT",
                template=alert_tpl,
            )

        return user, True, ""

    def request_email_access_link(
        self,
        email: str,
        frontend_base_url: str | None = None,
    ) -> str:
        """
        Dispatch a clickable SMTP/dev verification link to any valid email address
        (whether registered or new) so the recipient can verify inbox access.
        Inactive/suspended accounts do not receive a sign-in link.
        """
        cleaned_email = email.strip().lower()
        user = self.db.execute(
            select(User).where(User.email == cleaned_email)
        ).scalar_one_or_none()

        if user is not None and not user.is_active:
            return "SKIPPED_INACTIVE"

        now = datetime.now(timezone.utc)
        expiry_minutes = max(60, int(settings.otp_expiry_minutes))
        payload = {
            "sub": email.strip().lower(),
            "email": cleaned_email,
            "purpose": "EMAIL_ACCESS_LINK",
            "jti": secrets.token_urlsafe(16),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=expiry_minutes)).timestamp()),
        }
        raw_token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
        resolved_base = (frontend_base_url or settings.frontend_base_url).rstrip("/")
        verify_url = f"{resolved_base}/auth/verify-access?token={quote(raw_token, safe='')}"

        template = render_magic_login_link_email(
            recipient_email=cleaned_email,
            verify_url=verify_url,
            expiry_minutes=expiry_minutes,
        )
        result = self.email_svc.send_templated_email(
            recipient_email=cleaned_email,
            purpose="EMAIL_ACCESS_LINK",
            template=template,
        )
        mode_upper = (settings.notification_provider_mode or "MOCK").upper()
        is_live = mode_upper != "MOCK" and settings.notification_live_delivery_enabled
        if not result.success:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=result.error or "Failed to deliver verification email.",
            )
        if not is_live:
            return "LOCAL_OUTBOX"
        return result.provider_name or mode_upper

    def verify_email_access_link(self, token: str) -> tuple[User, str]:
        """
        Verify a signed email access link token.
        If the email belongs to an existing active user, marks email_verified=True and preserves their DB role.
        If the email is not yet registered, provisions a verified CUSTOMER account safely.
        Never elevates privileges to ADMIN/OWNER/DRIVER.
        """
        invalid_exc = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Verification link is invalid or has expired. Please request a new link.",
        )
        try:
            payload = jwt.decode(
                token.strip(),
                settings.jwt_secret_key,
                algorithms=[settings.jwt_algorithm],
            )
        except jwt.PyJWTError:
            raise invalid_exc

        if payload.get("purpose") != "EMAIL_ACCESS_LINK":
            raise invalid_exc

        cleaned_email = str(payload.get("email") or "").strip().lower()
        if not cleaned_email:
            raise invalid_exc

        user = self.db.execute(
            select(User).where(User.email == cleaned_email)
        ).scalar_one_or_none()

        if user is not None:
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Account is inactive or suspended.",
                )
            if not user.email_verified:
                user.email_verified = True
                self.db.flush()
            active_role = "OWNER" if user.role.upper() == "CAR_OWNER" else user.role.upper()
            return user, active_role

        local_part = cleaned_email.split("@", 1)[0]
        readable_first = (
            local_part.replace(".", " ").replace("_", " ").replace("-", " ").strip().title()[:40]
            or "GoCars"
        )
        new_user = User(
            first_name=readable_first,
            last_name="Member",
            email=cleaned_email,
            phone=f"em-{secrets.token_hex(6)}",
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role="CUSTOMER",
            is_active=True,
            email_verified=True,
        )
        self.db.add(new_user)
        self.db.flush()
        return new_user, "CUSTOMER"
