"""Point d'entrée WSGI Y-Motors (implémentation conforme au README)."""
from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, session, redirect, url_for, flash, render_template
from flask_wtf import CSRFProtect

from containers.bootstrap.config.settings import Settings
from containers.bootstrap.init_bootstrap.init import initialize
from containers.bootstrap.factory.clients import (
    create_postgres_engine,
    create_session_factory,
)

from containers.shared.domain.models import (
    User, UserProfile, RoleType, AccountStatus, Vehicle, Part, Shop, Subscription,
    Message, Conversation, Evaluation, Booking, Note, VehiclePhoto, PartPhoto,
    VehicleStatus, BookingStatus,
)

from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import or_
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def _serializer(secret_key: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key, salt="y-motors-auth")


def generate_auth_token(secret_key: str, data: dict) -> str:
    return _serializer(secret_key).dumps(data)


def read_auth_token(secret_key: str, token: str, max_age: int = 60 * 60 * 24) -> dict:
    return _serializer(secret_key).loads(token, max_age=max_age)


def _email_html(title: str, preheader: str, message: str, button_text: str, button_url: str, note: str = "") -> str:
    note_html = ""
    if note:
        note_html = (
            '<p style="margin:0;font-size:13px;line-height:1.7;color:#6b7785;'
            'background:#f7f9fc;border:1px solid #edf0f4;padding:12px 14px;border-radius:10px;">'
            + note
            + "</p>"
        )
    return f"""<!doctype html>
<html lang="fr">
  <body style="margin:0;padding:0;background:#f4f7fb;font-family:Arial,Helvetica,sans-serif;color:#3f4a56;">
    <div style="display:none;max-height:0;overflow:hidden;opacity:0;">{preheader}</div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f7fb;padding:24px 12px;">
      <tr>
        <td align="center">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:620px;background:#ffffff;border-radius:18px;overflow:hidden;border:1px solid #e6eaf0;">
            <tr>
              <td style="background:linear-gradient(120deg,#18212b 0%,#24384d 100%);padding:28px 32px;text-align:center;">
                <div style="display:inline-block;background:linear-gradient(135deg,#f59a1a,#ffc66a);color:#18212b;width:52px;height:52px;line-height:52px;border-radius:14px;font-size:24px;font-weight:700;margin-bottom:14px;">&#128663;</div>
                <div style="font-size:30px;font-weight:700;color:#ffffff;letter-spacing:-0.3px;">Y-<span style="color:#ffd38a;">Motors</span></div>
                <div style="margin-top:8px;font-size:13px;color:rgba(255,255,255,0.78);">La marketplace automobile de confiance</div>
              </td>
            </tr>
            <tr>
              <td style="padding:36px 32px 18px 32px;">
                <h1 style="margin:0 0 16px 0;font-size:24px;line-height:1.3;color:#18212b;">{title}</h1>
                <p style="margin:0 0 24px 0;font-size:15px;line-height:1.8;color:#4a5563;">{message}</p>
                <table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 24px 0;">
                  <tr>
                    <td align="center" style="background:#1a73e8;border-radius:10px;">
                      <a href="{button_url}" target="_blank" style="display:inline-block;padding:14px 28px;font-size:15px;font-weight:700;color:#ffffff;text-decoration:none;">{button_text}</a>
                    </td>
                  </tr>
                </table>
                <p style="margin:0 0 10px 0;font-size:13px;line-height:1.7;color:#6b7785;">Si le bouton ne fonctionne pas, copiez-collez ce lien dans votre navigateur :</p>
                <p style="margin:0 0 18px 0;font-size:13px;line-height:1.7;word-break:break-all;"><a href="{button_url}" style="color:#1a73e8;text-decoration:underline;">{button_url}</a></p>
                {note_html}
              </td>
            </tr>
            <tr>
              <td style="padding:20px 32px 30px 32px;border-top:1px solid #edf0f4;">
                <p style="margin:0 0 6px 0;font-size:12px;line-height:1.7;color:#7a8795;">Cet email a été envoyé automatiquement par Y-Motors. Merci de ne pas y répondre directement.</p>
                <p style="margin:0;font-size:12px;line-height:1.7;color:#7a8795;">&copy; 2026 Y-Motors &bull; Dakar, Sénégal</p>
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
  </body>
</html>"""


def send_email(to_email: str, subject: str, body: str, html_body: str | None = None) -> None:
    host = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    port = int(os.getenv("MAIL_PORT", "587"))
    username = os.getenv("MAIL_USERNAME", "")
    password = os.getenv("MAIL_PASSWORD", "")
    sender = os.getenv("MAIL_DEFAULT_SENDER", username)
    use_tls = os.getenv("MAIL_USE_TLS", "True").lower() == "true"
    use_ssl = os.getenv("MAIL_USE_SSL", "False").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    if not username or not password:
        logger.warning("Email non envoyé (configuration MAIL_* manquante). Sujet=%s Dest=%s", subject, to_email)
        logger.info("Lien email (dev): %s", body)
        raise RuntimeError("Configuration email manquante (MAIL_USERNAME/MAIL_PASSWORD)")

    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=20) as smtp:
            smtp.login(username, password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            if use_tls:
                smtp.starttls()
            smtp.login(username, password)
            smtp.send_message(msg)


def _enum_value(value, default=None):
    """Retourne la valeur (str) d'un enum Python, ou la valeur brute."""
    if value is None:
        return default
    if hasattr(value, "value") and not isinstance(value, str):
        return value.value
    return value


def create_app() -> Flask:
    settings = Settings.from_env()
    bootstrap = None
    try:
        bootstrap = initialize(settings)
    except Exception as exc:  # noqa: BLE001 - démarrage tolérant
        logger.warning("Bootstrap incomplet : %s", exc)

    base_dir = Path(__file__).resolve().parents[2]
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )
    app.config["SECRET_KEY"] = settings.secret_key or "dev-only-change-me"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SECURE"] = False  # mettre True en production (HTTPS)
    app.config["PERMANENT_SESSION_LIFETIME"] = 1800  # 30 minutes
    app.config["WTF_CSRF_CHECK_DEFAULT"] = True
    csrf = CSRFProtect(app)

    @app.before_request
    def _csrf_api_exempt():
        # Les endpoints /api/* sont consommés par JSON/fetch; on les exempte du CSRF.
        if request.path.startswith("/api/"):
            endpoint = request.endpoint
            view = app.view_functions.get(endpoint) if endpoint else None
            if view is not None and not getattr(view, "csrf_exempt", False):
                csrf.exempt(view)

    def get_db_session():
        """Crée une session SQLAlchemy liée au moteur de la bootstrap."""
        engine = bootstrap.engine if bootstrap else create_postgres_engine(settings.postgres)
        return create_session_factory(engine)()

    # ---- Helpers ----

    def current_user():
        user_id = session.get("user_id")
        if not user_id:
            return None
        db_session = get_db_session()
        try:
            return db_session.get(User, user_id)
        finally:
            db_session.close()

    # ---- Routes principales ----

    @app.get("/health")
    def health() -> tuple[dict, int]:
        return {"status": "ok", "project": settings.project, "version": "1.0"}, 200

    @app.get("/")
    def index() -> str:
        return render_template("index.html")

    @app.get("/login", endpoint="login")
    def login_page() -> str:
        if current_user() is not None:
            return redirect(url_for("index"))
        return render_template("login.html")

    @app.post("/login", endpoint="login_post")
    def login_post() -> str:
        data = request.form or request.get_json(silent=True) or {}
        identifier = str(data.get("identifier") or data.get("username") or "").strip()
        password = str(data.get("password") or "")
        if not identifier or not password:
            flash("Identifiants requis", "danger")
            return redirect(url_for("login"))

        db_session = get_db_session()
        try:
            user = (
                db_session.query(User)
                .filter((User.username == identifier) | (User.email == identifier))
                .first()
            )
            if user is None or not check_password_hash(user.password_hash, password):
                flash("Identifiants invalides", "danger")
                return redirect(url_for("login"))
            if _enum_value(user.account_status) in ("suspended", "deactivated"):
                flash("Compte suspendu ou désactivé", "danger")
                return redirect(url_for("login"))

            session.clear()
            session["user_id"] = user.id
            session["user_username"] = user.username
            session["user_role"] = _enum_value(user.role) or "dealer"
            session.permanent = True
            flash("Connexion réussie", "success")
            return redirect(url_for("index"))
        finally:
            db_session.close()

    @app.get("/logout", endpoint="logout")
    def logout() -> str:
        session.clear()
        flash("Déconnexion réussie", "success")
        return redirect(url_for("index"))

    @app.get("/register", endpoint="register")
    def register_page() -> str:
        if current_user() is not None:
            return redirect(url_for("index"))
        return render_template("register.html", step=1)

    @app.post("/register", endpoint="register_post")
    def register_post() -> str:
        """Étape 1 inscription : email + pseudo, puis envoi d'un lien de vérification."""
        data = request.form or request.get_json(silent=True) or {}
        username = str(data.get("username") or "").strip()
        email = str(data.get("email") or "").strip().lower()

        if not username or not email:
            flash("Email et pseudo requis.", "danger")
            return redirect(url_for("register"))
        if not username.isalnum():
            flash("Le nom d'utilisateur doit être alphanumérique.", "danger")
            return redirect(url_for("register"))

        db_session = get_db_session()
        try:
            existing = db_session.query(User).filter((User.email == email) | (User.username == username)).first()
            if existing is not None:
                if _enum_value(existing.account_status) == "email_pending" and not existing.email_verified_at:
                    token = generate_auth_token(app.config["SECRET_KEY"], {"uid": existing.id, "purpose": "verify_email", "email": existing.email})
                    verify_url = url_for("verify_email", token=token, _external=True)
                    try:
                        send_email(
                            existing.email,
                            "Confirmez votre inscription Y-Motors",
                            f"Bonjour {existing.username},\n\nCliquez sur ce lien pour confirmer votre email et compléter votre inscription :\n{verify_url}\n\nSi vous n'êtes pas à l'origine de cette demande, ignorez cet email.",
                            html_body=_email_html(
                                "Confirmez votre adresse email",
                                "Confirmez votre email pour continuer votre inscription sur Y-Motors.",
                                f"Bonjour <strong>{existing.username}</strong>,<br><br>Vous avez demandé à continuer votre inscription sur Y-Motors. Cliquez sur le bouton ci-dessous pour confirmer votre adresse email et accéder à l'étape de complétion de votre profil.",
                                "Confirmer mon email",
                                verify_url,
                                "Si vous n'êtes pas à l'origine de cette demande, vous pouvez ignorer cet email en toute sécurité."
                            ),
                        )
                        flash("Un nouveau lien de confirmation vous a été envoyé par email.", "success")
                    except Exception as exc:
                        logger.error("Envoi email échec: %s", exc)
                        flash("Impossible d'envoyer l'email pour le moment. Réessayez plus tard.", "danger")
                    return redirect(url_for("register"))
                flash("Email ou pseudo déjà utilisé.", "danger")
                return redirect(url_for("register"))

            temp_password = os.urandom(16).hex()
            user = User(
                email=email,
                username=username,
                password_hash=generate_password_hash(temp_password),
                role=RoleType.DEALER,
                account_status=AccountStatus.EMAIL_PENDING,
            )
            db_session.add(user)
            db_session.commit()
            db_session.add(UserProfile(user_id=user.id))
            db_session.commit()

            token = generate_auth_token(app.config["SECRET_KEY"], {"uid": user.id, "purpose": "verify_email", "email": user.email})
            verify_url = url_for("verify_email", token=token, _external=True)
            try:
                send_email(
                    user.email,
                    "Confirmez votre inscription Y-Motors",
                    f"Bonjour {user.username},\n\nBienvenue sur Y-Motors.\nCliquez sur ce lien pour confirmer votre email et compléter votre inscription :\n{verify_url}\n\nCe lien expire dans 24 heures.",
                    html_body=_email_html(
                        "Bienvenue sur Y-Motors 👋",
                        "Confirmez votre email pour finaliser votre inscription sur Y-Motors.",
                        f"Bonjour <strong>{user.username}</strong>,<br><br>Merci de vous être inscrit sur <strong>Y-Motors</strong>. Pour activer votre compte, confirmez votre adresse email puis complétez votre inscription (mot de passe et informations de profil).",
                        "Confirmer mon inscription",
                        verify_url,
                        "Ce lien expire dans 24 heures. Si vous n'êtes pas à l'origine de cette demande, ignorez cet email."
                    ),
                )
                flash("Inscription initiée. Un lien de confirmation vous a été envoyé par email. Vérifiez votre boîte de réception (et les spams).", "success")
            except Exception as exc:
                logger.error("Envoi email échec: %s", exc)
                flash("Compte créé, mais l'email de confirmation n'a pas pu être envoyé. Vérifiez la configuration mail puis réessayez.", "danger")
            return redirect(url_for("register"))
        finally:
            db_session.close()

    @app.get("/verify-email/<token>", endpoint="verify_email")
    def verify_email(token: str):
        try:
            data = read_auth_token(app.config["SECRET_KEY"], token, max_age=60 * 60 * 24)
        except SignatureExpired:
            flash("Le lien de confirmation a expiré. Recommencez l'inscription.", "danger")
            return redirect(url_for("register"))
        except BadSignature:
            flash("Lien de confirmation invalide.", "danger")
            return redirect(url_for("register"))

        if data.get("purpose") != "verify_email":
            flash("Lien invalide.", "danger")
            return redirect(url_for("register"))

        db_session = get_db_session()
        try:
            user = db_session.get(User, int(data.get("uid")))
            if not user or user.email != data.get("email"):
                flash("Compte introuvable.", "danger")
                return redirect(url_for("register"))
            if not user.email_verified_at:
                user.email_verified_at = datetime.utcnow()
            user.account_status = AccountStatus.PROFILE_INCOMPLETE
            db_session.commit()

            session.clear()
            session["user_id"] = user.id
            session["user_username"] = user.username
            session["user_role"] = str(_enum_value(user.role)) or "dealer"
            session["pending_registration"] = True
            session.permanent = True
            flash("Email confirmé. Complétez votre inscription.", "success")
            return redirect(url_for("complete_registration"))
        finally:
            db_session.close()

    @app.get("/complete-registration", endpoint="complete_registration")
    def complete_registration_page():
        user = current_user()
        if not user:
            flash("Veuillez vous connecter pour compléter votre inscription.", "danger")
            return redirect(url_for("login"))
        db_session = get_db_session()
        try:
            u = db_session.get(User, user.id)
            p = u.profile if u else None
            return render_template("complete_registration.html", user=u, profile=p)
        finally:
            db_session.close()

    @app.post("/complete-registration", endpoint="complete_registration_post")
    def complete_registration_post():
        user = current_user()
        if not user:
            flash("Veuillez vous connecter.", "danger")
            return redirect(url_for("login"))
        data = request.form or {}
        password = str(data.get("password") or "")
        confirmation = str(data.get("confirmation") or "")
        role = str(data.get("role") or "dealer")
        first_name = str(data.get("first_name") or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        phone = str(data.get("phone") or "").strip()
        city = str(data.get("city") or "").strip()
        country = str(data.get("country") or "").strip()

        if not password or not confirmation:
            flash("Le mot de passe et la confirmation sont requis.", "danger")
            return redirect(url_for("complete_registration"))
        if password != confirmation:
            flash("Les mots de passe ne correspondent pas.", "danger")
            return redirect(url_for("complete_registration"))
        if len(password) < 8:
            flash("Le mot de passe doit contenir au moins 8 caractères.", "danger")
            return redirect(url_for("complete_registration"))

        db_session = get_db_session()
        try:
            u = db_session.get(User, user.id)
            if not u:
                session.clear()
                return redirect(url_for("login"))
            u.password_hash = generate_password_hash(password)
            try:
                u.role = RoleType[role.upper()]
            except Exception:
                pass
            u.account_status = AccountStatus.ACTIVE
            profile = db_session.query(UserProfile).filter(UserProfile.user_id == u.id).first()
            if not profile:
                profile = UserProfile(user_id=u.id)
                db_session.add(profile)
            profile.first_name = first_name or None
            profile.last_name = last_name or None
            profile.phone = phone or None
            profile.city = city or None
            profile.country = country or None
            fields = [profile.first_name, profile.last_name, profile.phone, profile.city, profile.country]
            filled = sum(1 for v in fields if v)
            profile.completion_rate = int((filled / len(fields)) * 100)
            profile.profile_completion = profile.completion_rate
            db_session.commit()
            session["user_role"] = str(_enum_value(u.role)) or "dealer"
            session.pop("pending_registration", None)
            flash("Inscription complétée. Bienvenue sur Y-Motors !", "success")
            return redirect(url_for("dashboard_page"))
        finally:
            db_session.close()

    @app.get("/forgot-password", endpoint="forgot_password")
    def forgot_password_page():
        return render_template("forgot_password.html")

    @app.post("/forgot-password", endpoint="forgot_password_post")
    def forgot_password_post():
        data = request.form or {}
        email = str(data.get("email") or "").strip().lower()
        if not email:
            flash("Email requis.", "danger")
            return redirect(url_for("forgot_password"))
        db_session = get_db_session()
        try:
            user = db_session.query(User).filter(User.email == email).first()
            if user:
                token = generate_auth_token(app.config["SECRET_KEY"], {"uid": user.id, "purpose": "reset_password", "email": user.email})
                reset_url = url_for("reset_password", token=token, _external=True)
                try:
                    send_email(
                        user.email,
                        "Réinitialisation de votre mot de passe Y-Motors",
                        f"Bonjour {user.username},\n\nCliquez sur ce lien pour réinitialiser votre mot de passe :\n{reset_url}\n\nCe lien expire dans 1 heure. Si vous n'êtes pas à l'origine de cette demande, ignorez cet email.",
                        html_body=_email_html(
                            "Réinitialisation du mot de passe",
                            "Réinitialisez votre mot de passe Y-Motors.",
                            f"Bonjour <strong>{user.username}</strong>,<br><br>Nous avons reçu une demande de réinitialisation de mot de passe pour votre compte Y-Motors. Cliquez sur le bouton ci-dessous pour choisir un nouveau mot de passe.",
                            "Réinitialiser mon mot de passe",
                            reset_url,
                            "Ce lien expire dans 1 heure. Si vous n'êtes pas à l'origine de cette demande, vous pouvez ignorer cet email."
                        ),
                    )
                except Exception as exc:
                    logger.error("Envoi email reset échec: %s", exc)
            flash("Si un compte existe pour cet email, un lien de réinitialisation a été envoyé.", "success")
            return redirect(url_for("login"))
        finally:
            db_session.close()

    @app.get("/reset-password/<token>", endpoint="reset_password")
    def reset_password_page(token: str):
        try:
            data = read_auth_token(app.config["SECRET_KEY"], token, max_age=60 * 60)
        except SignatureExpired:
            flash("Le lien de réinitialisation a expiré.", "danger")
            return redirect(url_for("forgot_password"))
        except BadSignature:
            flash("Lien de réinitialisation invalide.", "danger")
            return redirect(url_for("forgot_password"))
        if data.get("purpose") != "reset_password":
            flash("Lien invalide.", "danger")
            return redirect(url_for("forgot_password"))
        return render_template("reset_password.html", token=token)

    @app.post("/reset-password/<token>", endpoint="reset_password_post")
    def reset_password_post(token: str):
        try:
            data = read_auth_token(app.config["SECRET_KEY"], token, max_age=60 * 60)
        except SignatureExpired:
            flash("Le lien de réinitialisation a expiré.", "danger")
            return redirect(url_for("forgot_password"))
        except BadSignature:
            flash("Lien de réinitialisation invalide.", "danger")
            return redirect(url_for("forgot_password"))
        if data.get("purpose") != "reset_password":
            flash("Lien invalide.", "danger")
            return redirect(url_for("forgot_password"))

        form = request.form or {}
        password = str(form.get("password") or "")
        confirmation = str(form.get("confirmation") or "")
        if not password or len(password) < 8:
            flash("Le mot de passe doit contenir au moins 8 caractères.", "danger")
            return redirect(url_for("reset_password", token=token))
        if password != confirmation:
            flash("Les mots de passe ne correspondent pas.", "danger")
            return redirect(url_for("reset_password", token=token))

        db_session = get_db_session()
        try:
            user = db_session.get(User, int(data.get("uid")))
            if not user or user.email != data.get("email"):
                flash("Compte introuvable.", "danger")
                return redirect(url_for("forgot_password"))
            user.password_hash = generate_password_hash(password)
            db_session.commit()
            flash("Mot de passe réinitialisé. Vous pouvez vous connecter.", "success")
            return redirect(url_for("login"))
        finally:
            db_session.close()

    # ---- API authentification ----

    # ---- API authentification ----

    @app.post("/api/auth/signup")
    def api_signup() -> tuple[dict, int]:
        data = request.get_json(silent=True) or {}
        email = str(data.get("email") or "").strip()
        username = str(data.get("username") or "").strip()
        password = str(data.get("password") or "")
        role = str(data.get("role") or "dealer")

        if not email or not username or not password:
            return jsonify({"error": "Tous les champs sont requis"}), 400
        if password != str(data.get("confirmation") or password):
            return jsonify({"error": "Les mots de passe ne correspondent pas"}), 400

        db_session = get_db_session()
        try:
            if db_session.query(User).filter((User.email == email) | (User.username == username)).first():
                return jsonify({"error": "Email ou pseudo déjà utilisé"}), 409
            user = User(
                email=email,
                username=username,
                password_hash=generate_password_hash(password),
                role=RoleType[role.upper()],  # DEALER / PARTS_SELLER / DRIVER / MECHANIC
                account_status=AccountStatus.EMAIL_PENDING,
            )
            db_session.add(user)
            db_session.commit()
            db_session.add(UserProfile(user_id=user.id))
            db_session.commit()
            return jsonify({
                "success": True,
                "user_id": user.id,
                "status": str(_enum_value(user.account_status)) or "email_pending",
                "message": "Compte créé. Vérifiez votre e-mail.",
            }), 201
        finally:
            db_session.close()

    @app.post("/api/auth/login")
    def api_login() -> tuple[dict, int]:
        data = request.get_json(silent=True) or {}
        identifier = str(data.get("identifier") or data.get("username") or "").strip()
        password = str(data.get("password") or "")
        db_session = get_db_session()
        try:
            user = (
                db_session.query(User)
                .filter((User.username == identifier) | (User.email == identifier))
                .first()
            )
            if user is None or not check_password_hash(user.password_hash, password):
                return jsonify({"error": "Identifiants invalides"}), 401
            if _enum_value(user.account_status) in ("suspended", "deactivated"):
                return jsonify({"error": "Compte suspendu ou désactivé"}), 403
            session.clear()
            session["user_id"] = user.id
            session["user_username"] = user.username
            session["user_role"] = str(_enum_value(user.role)) or "dealer"
            session.permanent = True
            return jsonify({
                "success": True,
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "role": str(_enum_value(user.role)) or "dealer",
                    "account_status": str(_enum_value(user.account_status)) or "created",
                },
            }), 200
        finally:
            db_session.close()

    @app.post("/api/auth/logout")
    def api_logout() -> tuple[dict, int]:
        session.clear()
        return jsonify({"success": True}), 200

    @app.get("/api/auth/me")
    def api_me() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"authenticated": False}), 401
        db_session = get_db_session()
        try:
            user = db_session.get(User, user_id)
            if not user:
                return jsonify({"authenticated": False}), 401
            profile = user.profile
            return jsonify({
                "authenticated": True,
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "role": str(_enum_value(user.role)) or "dealer",
                    "account_status": str(_enum_value(user.account_status)) or "created",
                },
                "profile": {
                    "first_name": profile.first_name if profile else None,
                    "last_name": profile.last_name if profile else None,
                    "phone": profile.phone if profile else None,
                    "city": profile.city if profile else None,
                    "country": profile.country if profile else None,
                    "completion_rate": profile.completion_rate if profile else 0,
                } if profile else None,
            }), 200
        finally:
            db_session.close()

    # ---- Gestion des véhicules (Chapitre 9) ----

    @app.post("/api/vehicles")
    def create_vehicle() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        required = ["vehicle_type", "brand", "model", "commercial_description", "sale_mode", "price"]
        for field_name in required:
            if not data.get(field_name):
                return jsonify({"error": f"Champ requis manquant: {field_name}"}), 400
        if data["sale_mode"] not in ("vente", "location"):
            return jsonify({"error": "mode de commercialisation invalide"}), 400

        db_session = get_db_session()
        try:
            vehicle = Vehicle(
                owner_id=user_id,
                vehicle_type=data["vehicle_type"],
                brand=data["brand"],
                model=data["model"],
                version_or_trim=data.get("version_or_trim"),
                year_of_manufacture=data.get("year_of_manufacture"),
                year_of_first_registration=data.get("year_of_first_registration"),
                color=data.get("color"),
                body_type=data.get("body_type"),
                number_of_doors=data.get("number_of_doors"),
                number_of_seats=data.get("number_of_seats"),
                commercial_description=data["commercial_description"],
                sale_mode=data["sale_mode"],
                price=float(data["price"]),
                motorization=data.get("motorization"),
                fuel_type=data.get("fuel_type"),
                displacement=data.get("displacement"),
                power=data.get("power"),
                transmission=data.get("transmission"),
                gearbox=data.get("gearbox"),
                traction_type=data.get("traction_type"),
                number_of_cylinders=data.get("number_of_cylinders"),
                consumption=float(data["consumption"]) if data.get("consumption") else None,
                special_features=data.get("special_features"),
                status="BOUCHON",
            )
            db_session.add(vehicle)
            db_session.commit()
            return jsonify({
                "success": True,
                "vehicle_id": vehicle.id,
                "status": str(_enum_value(vehicle.status)) or "BOUCHON",
                "message": "Véhicule en brouillon. Complétez les formulaires 2 à 4.",
            }), 201
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur création véhicule : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    @app.get("/api/vehicles")
    def list_vehicles() -> tuple[dict, int]:
        brand = request.args.get("brand")
        model = request.args.get("model")
        vehicle_type = request.args.get("type")
        status = request.args.get("status")
        min_price = request.args.get("min_price", type=float)
        max_price = request.args.get("max_price", type=float)
        fuel = request.args.get("fuel")

        db_session = get_db_session()
        try:
            query = db_session.query(Vehicle).filter(Vehicle.status != "ARCHIVED")
            if brand:
                query = query.filter(Vehicle.brand.ilike(f"%{brand}%"))
            if model:
                query = query.filter(Vehicle.model.ilike(f"%{model}%"))
            if vehicle_type:
                query = query.filter(Vehicle.vehicle_type == vehicle_type)
            if status:
                query = query.filter(Vehicle.status == status)
            if min_price is not None:
                query = query.filter(Vehicle.price >= min_price)
            if max_price is not None:
                query = query.filter(Vehicle.price <= max_price)
            if fuel:
                query = query.filter(Vehicle.fuel_type.ilike(f"%{fuel}%"))
            vehicles = query.order_by(Vehicle.created_at.desc()).all()
            results = [
                {
                    "id": v.id,
                    "brand": v.brand,
                    "model": v.model,
                    "type": v.vehicle_type,
                    "status": str(_enum_value(v.status)) or "",
                    "price": v.price,
                    "sale_mode": v.sale_mode,
                    "color": v.color,
                    "year_of_manufacture": v.year_of_manufacture,
                    "owner_username": v.owner.username if v.owner else None,
                }
                for v in vehicles
            ]
            return jsonify({"vehicles": results, "total": len(results)}), 200
        finally:
            db_session.close()

    @app.get("/api/vehicles/<int:vehicle_id>")
    def get_vehicle(vehicle_id: int) -> tuple[dict, int]:
        db_session = get_db_session()
        try:
            vehicle = db_session.get(Vehicle, vehicle_id)
            if not vehicle:
                return jsonify({"error": "Véhicule introuvable"}), 404
            photos = [
                {"id": p.id, "url": p.url, "is_primary": p.is_primary}
                for p in vehicle.photos
            ]
            return jsonify({
                "id": vehicle.id,
                "brand": vehicle.brand,
                "model": vehicle.model,
                "type": vehicle.vehicle_type,
                "status": str(_enum_value(vehicle.status)) or "",
                "price": vehicle.price,
                "sale_mode": vehicle.sale_mode,
                "description": vehicle.commercial_description,
                "year_of_manufacture": vehicle.year_of_manufacture,
                "year_of_first_registration": vehicle.year_of_first_registration,
                "color": vehicle.color,
                "motorization": vehicle.motorization,
                "fuel_type": vehicle.fuel_type,
                "displacement": vehicle.displacement,
                "power": vehicle.power,
                "transmission": vehicle.transmission,
                "gearbox": vehicle.gearbox,
                "traction_type": vehicle.traction_type,
                "number_of_cylinders": vehicle.number_of_cylinders,
                "consumption": vehicle.consumption,
                "special_features": vehicle.special_features,
                "photos": photos,
                "owner_username": vehicle.owner.username if vehicle.owner else None,
                "created_at": vehicle.created_at.isoformat() if vehicle.created_at else None,
            }), 200
        finally:
            db_session.close()

    @app.put("/api/vehicles/<int:vehicle_id>")
    def update_vehicle(vehicle_id: int) -> tuple[dict, int]:
        """Mise à jour d'un véhicule : création d'une nouvelle version logique
        et déclenchement de la validation intelligente (Y-GPU) selon le README
        (chapitres 9.5 et 19)."""
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        db_session = get_db_session()
        try:
            vehicle = db_session.get(Vehicle, vehicle_id)
            if not vehicle:
                return jsonify({"error": "Véhicule introuvable"}), 404
            if vehicle.owner_id != user_id:
                return jsonify({"error": "Accès refusé"}), 403
            # Toute modification -> nouvelle version logique et retour en validation
            vehicle.version = (vehicle.version or 0) + 1
            vehicle.updated_at = datetime.utcnow()
            if data.get("vehicle_type") is not None:
                vehicle.vehicle_type = str(data["vehicle_type"])
            if data.get("brand") is not None:
                vehicle.brand = str(data["brand"])
            if data.get("model") is not None:
                vehicle.model = str(data["model"])
            if data.get("version_or_trim") is not None:
                vehicle.version_or_trim = str(data["version_or_trim"])
            if data.get("year_of_manufacture") is not None:
                vehicle.year_of_manufacture = int(data["year_of_manufacture"])
            if data.get("year_of_first_registration") is not None:
                vehicle.year_of_first_registration = int(data["year_of_first_registration"])
            if data.get("color") is not None:
                vehicle.color = str(data["color"])
            if data.get("commercial_description") is not None:
                vehicle.commercial_description = str(data["commercial_description"])
            if data.get("sale_mode") is not None:
                vehicle.sale_mode = str(data["sale_mode"])
            if data.get("price") is not None:
                vehicle.price = float(data["price"])
            if data.get("status") is not None:
                vehicle.status = str(data["status"])
            db_session.add(vehicle)
            db_session.commit()

            # Déclenchement du workflow de validation Y-GPU (stub : notification owner)
            return jsonify({
                "success": True,
                "vehicle_id": vehicle.id,
                "version": vehicle.version,
                "status": str(_enum_value(vehicle.status)) or "",
                "message": "Nouvelles version créée. Soumission à la validation Y-GPU.",
            }), 200
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur mise à jour véhicule : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    @app.get("/api/search/vehicles")
    def search_vehicles() -> tuple[dict, int]:
        q = request.args.get("q", "")
        brand = request.args.get("brand")
        model = request.args.get("model")
        min_price = request.args.get("min_price", type=float)
        max_price = request.args.get("max_price", type=float)
        fuel = request.args.get("fuel")
        vehicle_type = request.args.get("type")

        db_session = get_db_session()
        try:
            query = db_session.query(Vehicle).filter(Vehicle.status == "PUBLISHED")
            conditions = []
            if q:
                conditions.append(Vehicle.brand.ilike(f"%{q}%"))
                conditions.append(Vehicle.model.ilike(f"%{q}%"))
                conditions.append(Vehicle.commercial_description.ilike(f"%{q}%"))
            if brand:
                conditions.append(Vehicle.brand.ilike(f"%{brand}%"))
            if model:
                conditions.append(Vehicle.model.ilike(f"%{model}%"))
            if min_price is not None:
                conditions.append(Vehicle.price >= min_price)
            if max_price is not None:
                conditions.append(Vehicle.price <= max_price)
            if fuel:
                conditions.append(Vehicle.fuel_type.ilike(f"%{fuel}%"))
            if vehicle_type:
                conditions.append(Vehicle.vehicle_type == vehicle_type)
            if conditions:
                query = query.filter(or_(*conditions))
            vehicles = query.order_by(Vehicle.created_at.desc()).all()
            results = [
                {
                    "id": v.id,
                    "brand": v.brand,
                    "model": v.model,
                    "type": v.vehicle_type,
                    "status": str(_enum_value(v.status)) or "",
                    "price": v.price,
                    "sale_mode": v.sale_mode,
                }
                for v in vehicles
            ]
            return jsonify({"vehicles": results, "total": len(results)}), 200
        finally:
            db_session.close()

    @app.post("/api/vehicles/<int:vehicle_id>/photos")
    def add_vehicle_photo(vehicle_id: int) -> tuple[dict, int]:
        """Ajout d'une photo à une annonce (Formulaire 4 du chapitre 9)."""
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        url = str(data.get("url") or "")
        if not url:
            return jsonify({"error": "url requis"}), 400
        db_session = get_db_session()
        try:
            vehicle = db_session.get(Vehicle, vehicle_id)
            if not vehicle:
                return jsonify({"error": "Véhicule introuvable"}), 404
            if vehicle.owner_id != user_id:
                return jsonify({"error": "Accès refusé"}), 403
            photo = VehiclePhoto(vehicle_id=vehicle.id, url=url, is_primary=bool(data.get("is_primary", False)))
            db_session.add(photo)
            db_session.commit()
            return jsonify({"success": True, "photo_id": photo.id, "vehicle_id": vehicle.id}), 201
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur ajout photo : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    # ---- Gestion des pièces détachées (Chapitre 10) ----

    @app.post("/api/parts")
    def create_part() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        required = ["name", "category", "condition", "price"]
        for field_name in required:
            if not data.get(field_name):
                return jsonify({"error": f"Champ requis manquant: {field_name}"}), 400

        db_session = get_db_session()
        try:
            part = Part(
                owner_id=user_id,
                name=data["name"],
                category=data["category"],
                part_type=data.get("part_type"),
                brand=data.get("brand"),
                description=data.get("description"),
                manufacturer_reference=data.get("manufacturer_reference"),
                condition=data["condition"],
                price=float(data["price"]),
                availability=data.get("availability"),
                quantity=int(data["quantity"]) if data.get("quantity") else 1,
                compatible_vehicles_json=data.get("compatible_vehicles_json"),
            )
            db_session.add(part)
            db_session.commit()
            return jsonify({
                "success": True,
                "part_id": part.id,
                "message": "Pièce créée. Associez des boutiques et ajoutez des photos.",
            }), 201
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur création pièce : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    @app.get("/api/parts")
    def list_parts() -> tuple[dict, int]:
        db_session = get_db_session()
        try:
            parts = db_session.query(Part).order_by(Part.created_at.desc()).all()
            results = [
                {
                    "id": p.id,
                    "name": p.name,
                    "category": p.category,
                    "condition": p.condition,
                    "price": p.price,
                    "brand": p.brand,
                    "owner_username": p.owner.username if p.owner else None,
                }
                for p in parts
            ]
            return jsonify({"parts": results, "total": len(results)}), 200
        finally:
            db_session.close()

    @app.post("/api/parts/<int:part_id>/photos")
    def add_part_photo(part_id: int) -> tuple[dict, int]:
        """Ajout d'une photo à une fiche pièce (max 5 selon chapitre 10.3)."""
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        url = str(data.get("url") or "")
        if not url:
            return jsonify({"error": "url requis"}), 400
        db_session = get_db_session()
        try:
            part = db_session.get(Part, part_id)
            if not part:
                return jsonify({"error": "Pièce introuvable"}), 404
            if part.owner_id != user_id:
                return jsonify({"error": "Accès refusé"}), 403
            photo = PartPhoto(part_id=part.id, url=url, is_primary=bool(data.get("is_primary", False)))
            db_session.add(photo)
            db_session.commit()
            return jsonify({"success": True, "photo_id": photo.id, "part_id": part.id}), 201
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur ajout photo pièce : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    # ---- Gestion des boutiques (Chapitre 8) ----

    @app.post("/api/shops")
    def create_shop() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        required = ["name", "description", "city", "country", "phone_contact"]
        for field_name in required:
            if not data.get(field_name):
                return jsonify({"error": f"Champ requis manquant: {field_name}"}), 400

        db_session = get_db_session()
        try:
            shop = Shop(
                owner_id=user_id,
                name=data["name"],
                description=data.get("description"),
                address=data.get("address"),
                city=data["city"],
                region=data.get("region"),
                country=data["country"],
                phone_contact=data["phone_contact"],
                coordinates=str(data["coordinates"]) if data.get("coordinates") else None,
                opening_hours=data.get("opening_hours"),
                status="active",
            )
            db_session.add(shop)
            db_session.commit()
            return jsonify({
                "success": True,
                "shop_id": shop.id,
                "message": "Boutique créée avec succès.",
            }), 201
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur création boutique : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    @app.get("/api/shops")
    def list_shops() -> tuple[dict, int]:
        db_session = get_db_session()
        try:
            shops = db_session.query(Shop).all()
            results = [
                {
                    "id": s.id,
                    "name": s.name,
                    "city": s.city,
                    "country": s.country,
                    "phone_contact": s.phone_contact,
                    "status": s.status,
                }
                for s in shops
            ]
            return jsonify({"shops": results, "total": len(results)}), 200
        finally:
            db_session.close()

    # ---- Abonnements / forfaits (Chapitre 11) ----

    @app.get("/api/subscriptions")
    def list_subscriptions() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db_session = get_db_session()
        try:
            subs = db_session.query(Subscription).filter(Subscription.user_id == user_id).all()
            results = [
                {
                    "id": s.id,
                    "package_type": s.package_type,
                    "tier": s.tier,
                    "status": s.status,
                    "quota_total": s.quota_total,
                    "quota_used": s.quota_used,
                    "quota_remaining": s.quota_remaining,
                    "shops_allowed": s.shops_allowed,
                }
                for s in subs
            ]
            return jsonify({"subscriptions": results, "total": len(results)}), 200
        finally:
            db_session.close()

    # ---- Messagerie interne (Chapitre 16) ----

    @app.get("/api/messages")
    def list_messages() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db_session = get_db_session()
        try:
            participant = (
                db_session.query(ConversationParticipant)
                .filter(
                    ConversationParticipant.user_id == user_id,
                    ConversationParticipant.conversation_id == 1,  # simplifié
                )
                .first()
            )
            messages = []
            conversations = db_session.query(Conversation).all()
            for conv in conversations:
                participant_row = (
                    db_session.query(ConversationParticipant)
                    .filter(
                        ConversationParticipant.conversation_id == conv.id,
                        ConversationParticipant.user_id == user_id,
                    )
                    .first()
                )
                if not participant_row:
                    continue
                msgs = (
                    db_session.query(Message)
                    .filter(Message.conversation_id == conv.id)
                    .order_by(Message.created_at.asc())
                    .all()
                )
                for m in msgs:
                    messages.append({
                        "id": m.id,
                        "content": m.content,
                        "created_at": m.created_at.isoformat() if m.created_at else None,
                        "sender_username": m.sender.username if m.sender else None,
                        "read_by_recipient": m.read_by_recipient,
                    })
            return jsonify({"messages": messages, "total": len(messages)}), 200
        finally:
            db_session.close()

    # ---- Évaluations (Chapitre 18) ----

    @app.get("/api/evaluations")
    def list_evaluations() -> tuple[dict, int]:
        db_session = get_db_session()
        try:
            target_profile_id = int(request.args.get("profile_id") or 0)
            evaluations = (
                db_session.query(Evaluation)
                .filter(Evaluation.target_profile_id == target_profile_id)
                .order_by(Evaluation.created_at.desc())
                .all()
            )
            results = [
                {
                    "id": e.id,
                    "rating": e.rating,
                    "title": e.title,
                    "comment": e.comment,
                    "context_type": e.context_type,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in evaluations
            ]
            return jsonify({"evaluations": results, "total": len(results)}), 200
        finally:
            db_session.close()

    # ---- Réservations / transactions (Chapitre 22) ----

    @app.post("/api/bookings")
    def create_booking() -> tuple[dict, int]:
        """Création d'une demande de réservation avec contrôle des chevauchements."""
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        vehicle_id = int(data.get("vehicle_id") or 0)
        start_date = str(data.get("start_date") or "")
        end_date = str(data.get("end_date") or "")
        if not vehicle_id or not start_date or not end_date:
            return jsonify({"error": "vehicle_id, start_date, end_date requis"}), 400

        db_session = get_db_session()
        try:
            vehicle = db_session.get(Vehicle, vehicle_id)
            if not vehicle:
                return jsonify({"error": "Véhicule introuvable"}), 404
            if vehicle.status != "PUBLISHED":
                return jsonify({"error": "Le véhicule n'est pas publié"}), 400
            concessionnaire_id = vehicle.owner_id

            try:
                start = datetime.fromisoformat(start_date)
                end = datetime.fromisoformat(end_date)
            except ValueError:
                return jsonify({"error": "Dates invalides"}), 400
            if end <= start:
                return jsonify({"error": "La date de fin doit être postérieure à la date de début"}), 400

            # Vérification des chevauchements (double réservation interdite)
            conflicts = (
                db_session.query(Booking)
                .filter(Booking.vehicle_id == vehicle_id)
                .filter(Booking.status.notin_(["CANCELLED", "EXPIRED", "REJECTED"]))
                .filter(Booking.start_date < end)
                .filter(Booking.end_date > start)
                .all()
            )
            for conflict in conflicts:
                return jsonify({"error": "Chevauchement de période détecté : double réservation"}), 409

            booking = Booking(
                vehicle_id=vehicle_id,
                client_id=user_id,
                concessionnaire_id=concessionnaire_id,
                status=BookingStatus.REQUESTED,
                start_date=start,
                end_date=end,
                price=float(vehicle.price) if vehicle.price is not None else 0.0,
            )
            db_session.add(booking)
            db_session.commit()
            return jsonify({
                "success": True,
                "booking_id": booking.id,
                "status": str(_enum_value(booking.status)) or "",
            }), 201
        except Exception as exc:  # noqa: BLE001
            db_session.rollback()
            logger.error("Erreur création réservation : %s", exc)
            return jsonify({"error": "Erreur interne"}), 500
        finally:
            db_session.close()

    @app.get("/api/bookings")
    def list_bookings() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db_session = get_db_session()
        try:
            if user_id in (0,):
                return jsonify({"error": "Identifiant utilisateur inconnu"}), 400
            # Réservations où l'utilisateur est client ou concessionnaire
            from sqlalchemy import or_
            bookings = (
                db_session.query(Booking)
                .filter(or_(Booking.client_id == user_id, Booking.concessionnaire_id == user_id))
                .order_by(Booking.created_at.desc())
                .all()
            )
            results = [
                {
                    "id": b.id,
                    "vehicle_id": b.vehicle_id,
                    "status": str(_enum_value(b.status)) or "",
                    "start_date": b.start_date.isoformat() if b.start_date else None,
                    "end_date": b.end_date.isoformat() if b.end_date else None,
                    "price": b.price,
                    "client_id": b.client_id,
                    "concessionnaire_id": b.concessionnaire_id,
                }
                for b in bookings
            ]
            return jsonify({"bookings": results, "total": len(results)}), 200
        finally:
            db_session.close()

    # ---- Tableau de bord professionnel (Chapitre 26) ----

    # ---- Administration (Chapitre 27) ----
    @app.get("/api/admin/statistics")
    def admin_statistics() -> tuple[dict, int]:
        user_id = session.get("user_id")
        role = str(_enum_value(session.get("user_role")) or "")
        if not user_id or role != "admin":
            return jsonify({"error": "Accès administrateur requis"}), 403
        db = get_db_session()
        try:
            from sqlalchemy import func
            stats = {
                "users": db.query(func.count(User.id)).scalar() or 0,
                "vehicles": db.query(func.count(Vehicle.id)).scalar() or 0,
                "parts": db.query(func.count(Part.id)).scalar() or 0,
                "shops": db.query(func.count(Shop.id)).scalar() or 0,
                "bookings": db.query(func.count(Booking.id)).scalar() or 0,
            }
            return jsonify({"statistics": stats}), 200
        finally:
            db.close()

    @app.get("/api/admin/users")
    def admin_users() -> tuple[dict, int]:
        user_id = session.get("user_id")
        role = str(_enum_value(session.get("user_role")) or "")
        if not user_id or role != "admin":
            return jsonify({"error": "Accès administrateur requis"}), 403
        db = get_db_session()
        try:
            users = db.query(User).order_by(User.created_at.desc()).limit(200).all()
            return jsonify({"users": [{
                "id": u.id, "username": u.username, "email": u.email,
                "role": str(_enum_value(u.role)), "status": str(_enum_value(u.account_status)),
            } for u in users]}), 200
        finally:
            db.close()

    @app.get("/api/dashboard/<role>")
    def dashboard(role: str) -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db_session = get_db_session()
        try:
            from sqlalchemy import func
            profile = db_session.query(UserProfile).filter(UserProfile.user_id == user_id).first()
            profile_id = profile.id if profile else None

            if role == "dealer":
                vehicles = (
                    db_session.query(func.count(Vehicle.id))
                    .filter(Vehicle.owner_id == user_id)
                    .scalar()
                    or 0
                )
                results = {
                    "vehicles": vehicles,
                    "shops": (
                        db_session.query(func.count(Shop.id)).filter(Shop.owner_id == user_id).scalar() or 0
                    ),
                }
            elif role in ("parts_seller", "parts"):
                parts = (
                    db_session.query(func.count(Part.id))
                    .filter(Part.owner_id == user_id)
                    .scalar()
                    or 0
                )
                results = {"parts": parts}
            elif role in ("driver", "chauffeur"):
                consultations = 0
                evaluations = 0
                if profile_id:
                    evaluations = (
                        db_session.query(func.count(Evaluation.id))
                        .filter(Evaluation.target_profile_id == profile_id)
                        .scalar()
                        or 0
                    )
                results = {
                    "profile_consultations": consultations,
                    "evaluations_received": evaluations,
                }
            elif role in ("mechanic", "mecanicien"):
                evaluations = 0
                if profile_id:
                    evaluations = (
                        db_session.query(func.count(Evaluation.id))
                        .filter(Evaluation.target_profile_id == profile_id)
                        .scalar()
                        or 0
                    )
                results = {"evaluations_received": evaluations}
            else:
                return jsonify({"error": "Rôle inconnu"}), 400
            return jsonify({"dashboard": results}), 200
        finally:
            db_session.close()


    # ---- Notifications (Chapitre 21) ----
    @app.get("/api/notifications")
    def list_notifications() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db = get_db_session()
        try:
            from containers.shared.domain.models import Notification
            rows = db.query(Notification).filter(Notification.user_id == user_id).order_by(Notification.created_at.desc()).all()
            return jsonify({"notifications": [{
                "id": n.id, "type": n.type, "title": n.title, "content": n.content,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            } for n in rows], "total": len(rows)}), 200
        finally:
            db.close()

    @app.post("/api/notifications/<int:notif_id>/read")
    def read_notification(notif_id: int) -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db = get_db_session()
        try:
            from containers.shared.domain.models import Notification
            n = db.get(Notification, notif_id)
            if not n or n.user_id != user_id:
                return jsonify({"error": "Introuvable"}), 404
            n.read_at = datetime.utcnow()
            db.commit()
            return jsonify({"success": True}), 200
        finally:
            db.close()

    @app.post("/api/notifications/read-all")
    def read_all_notifications() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        db = get_db_session()
        try:
            from containers.shared.domain.models import Notification
            db.query(Notification).filter(Notification.user_id == user_id, Notification.read_at.is_(None)).update({"read_at": datetime.utcnow()})
            db.commit()
            return jsonify({"success": True}), 200
        finally:
            db.close()

    # ---- Demandes de service (Chapitre 15) ----
    @app.post("/api/service-requests")
    def create_service_request() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        if not data.get("service_type") or not data.get("description"):
            return jsonify({"error": "service_type et description requis"}), 400
        db = get_db_session()
        try:
            from containers.shared.domain.models import ServiceRequest
            sr = ServiceRequest(
                customer_id=user_id,
                service_type=str(data["service_type"]),
                description=str(data["description"]),
                location=data.get("location"),
                status="CREATED",
            )
            db.add(sr); db.commit()
            return jsonify({"success": True, "request_id": sr.id}), 201
        finally:
            db.close()

    @app.get("/api/service-requests")
    def list_service_requests() -> tuple[dict, int]:
        db = get_db_session()
        try:
            from containers.shared.domain.models import ServiceRequest
            rows = db.query(ServiceRequest).order_by(ServiceRequest.created_at.desc()).all()
            return jsonify({"requests": [{
                "id": r.id, "service_type": r.service_type, "description": r.description,
                "status": r.status, "location": r.location,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            } for r in rows], "total": len(rows)}), 200
        finally:
            db.close()

    # ---- Disponibilités (Chapitre 14) ----
    @app.post("/api/availability")
    def create_availability() -> tuple[dict, int]:
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Non authentifié"}), 401
        data = request.get_json(silent=True) or {}
        db = get_db_session()
        try:
            from containers.shared.domain.models import AvailabilitySlot
            slot = AvailabilitySlot(
                owner_user_id=user_id,
                resource_type=str(data.get("resource_type") or "profile"),
                resource_id=data.get("resource_id"),
                start_at=datetime.fromisoformat(str(data["start_at"])),
                end_at=datetime.fromisoformat(str(data["end_at"])),
                availability_status=str(data.get("availability_status") or "available"),
            )
            db.add(slot); db.commit()
            return jsonify({"success": True, "slot_id": slot.id}), 201
        finally:
            db.close()

    @app.get("/api/availability")
    def list_availability() -> tuple[dict, int]:
        user_id = request.args.get("user_id", type=int)
        db = get_db_session()
        try:
            from containers.shared.domain.models import AvailabilitySlot
            q = db.query(AvailabilitySlot)
            if user_id:
                q = q.filter(AvailabilitySlot.owner_user_id == user_id)
            rows = q.order_by(AvailabilitySlot.start_at.desc()).all()
            return jsonify({"slots": [{
                "id": s.id, "resource_type": s.resource_type, "resource_id": s.resource_id,
                "start_at": s.start_at.isoformat() if s.start_at else None,
                "end_at": s.end_at.isoformat() if s.end_at else None,
                "availability_status": s.availability_status,
            } for s in rows], "total": len(rows)}), 200
        finally:
            db.close()

    # ---- AI Conversations (Chapitre 20 - stub Y-GPU) ----
    @app.post("/api/ai/conversations")
    def create_ai_conversation() -> tuple[dict, int]:
        user_id = session.get("user_id")
        db = get_db_session()
        try:
            from containers.shared.domain.models import AIConversation
            conv = AIConversation(user_id=user_id, session_reference=f"ses-{datetime.utcnow().timestamp()}")
            db.add(conv); db.commit()
            return jsonify({"conversation_id": conv.id}), 201
        finally:
            db.close()

    @app.post("/api/ai/conversations/<int:conv_id>/messages")
    def ai_conversation_message(conv_id: int) -> tuple[dict, int]:
        data = request.get_json(silent=True) or {}
        content = str(data.get("content") or "").strip()
        if not content:
            return jsonify({"error": "content requis"}), 400
        db = get_db_session()
        try:
            from containers.shared.domain.models import AIConversation, AIMessage
            conv = db.get(AIConversation, conv_id)
            if not conv:
                return jsonify({"error": "Conversation introuvable"}), 404
            db.add(AIMessage(conversation_id=conv_id, role="user", content=content))
            # Stub: Y-GPU indisponible -> réponse contrôlée par Y-Motors
            reply = "Assistant Y-Motors: votre demande a été reçue. Le service Y-GPU n'est pas configuré dans cet environnement."
            db.add(AIMessage(conversation_id=conv_id, role="assistant", content=reply))
            db.commit()
            return jsonify({"reply": reply}), 200
        finally:
            db.close()
    # ---- Routes complémentaires (modules README) ----
    try:
        from containers.interface.extra_routes import register_extra_routes
        register_extra_routes(app, get_db_session)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Routes complémentaires non chargées: %s", exc)

    # ---- Alias /api/v1 (compatibilité README) ----
    # Les routes principales sont déclarées sous /api/... ; on expose aussi /api/v1/...
    for rule in list(app.url_map.iter_rules()):
        if rule.rule.startswith("/api/") and not rule.rule.startswith("/api/v1/"):
            new_rule = "/api/v1" + rule.rule[len("/api"):]
            # évite les doublons
            if not any(r.rule == new_rule for r in app.url_map.iter_rules()):
                app.add_url_rule(
                    new_rule,
                    endpoint=f"v1_{rule.endpoint}_{rule.rule.replace('/','_').strip('_')}",
                    view_func=app.view_functions[rule.endpoint],
                    methods=rule.methods - {"HEAD", "OPTIONS"},
                )

    return app


app = create_app()
