"""Compte : inscription par rôle (§6.2), vérification d'email, connexion, profil, sécurité, notifications,
données personnelles, vérifications, jetons d'API et rémunération GPU."""
from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, session,
                   url_for)

from ..services import access, identity, profiles, referentials
from ..utils import DomainError
from .helpers import (auth_limiter, base_url, client_ip, login_account_limiter, login_ip_limiter, login_required,
                      safe_next)

bp = Blueprint("auth", __name__)


def login_session(user):
    session.clear()
    session.permanent = True
    s = identity.open_session(user, client_ip(), request.headers.get("User-Agent"))
    session["uid"], session["sid"], session["pwd"] = user.id, s.id, user.password_hash[-16:]


def home_for(user):
    if user.state == "profile_incomplete":
        return url_for("auth.profile")
    if access.is_staff(user) and not user.is_pro:
        return url_for("admin.home")
    if user.is_pro:
        return url_for("pro.dashboard")
    return url_for("public.home")


@bp.route("/connexion", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_for(g.user))
    if request.method == "POST":
        ip = client_ip()
        account_key = f"{ip}:{(request.form.get('identifier') or '').strip().lower()[:120]}"
        if login_ip_limiter.blocked(ip) or login_account_limiter.blocked(account_key):
            abort(429)
        try:
            user = identity.authenticate(request.form.get("identifier"), request.form.get("password"))
        except DomainError:
            login_ip_limiter.hit(ip)
            login_account_limiter.hit(account_key)
            raise
        login_account_limiter.reset(account_key)
        login_session(user)
        flash(f"Bienvenue, {user.first_name or user.pseudo} !", "success")
        return redirect(safe_next(request.form.get("next")) or home_for(user))
    return render_template("auth/login.html", next=request.args.get("next", ""))


@bp.route("/deconnexion", methods=["POST"])
def logout():
    if g.user and session.get("sid"):
        try:
            identity.revoke_session(g.user, session["sid"])
        except DomainError:
            pass
    session.clear()
    flash("Vous êtes déconnecté.", "info")
    return redirect(url_for("public.home"))


@bp.route("/inscription", methods=["GET", "POST"])
def signup():
    """Étape 1 (§6.2) : type de compte, email, nom d'utilisateur, mot de passe → lien de vérification."""
    if g.user:
        return redirect(home_for(g.user))
    if request.method == "POST":
        auth_limiter.check(f"signup:{client_ip()}")
        if request.form.get("terms") != "1":
            raise DomainError("Acceptez les conditions d'utilisation.")
        identity.register(request.form.get("email"), request.form.get("username"), request.form.get("password"),
                          request.form.get("password2"), request.form.get("role"), base_url())
        return render_template("auth/check_email.html", signup=True)
    return render_template("auth/signup.html", roles=access.ACCOUNT_ROLES, role=request.args.get("role", ""))


@bp.route("/verification/<token>")
def verify(token):
    auth_limiter.check(f"verify:{client_ip()}")
    try:
        user = identity.verify_email(token)
    except DomainError as exc:
        return render_template("auth/link_invalid.html", message=str(exc), resend=True), 400
    login_session(user)
    flash("Adresse email vérifiée. Complétez maintenant votre profil.", "success")
    return redirect(url_for("auth.profile"))


@bp.route("/verification/renvoyer", methods=["GET", "POST"])
def resend():
    if request.method == "POST":
        auth_limiter.check(f"resend:{client_ip()}")
        identity.resend_verification(request.form.get("identifier"), base_url())
        return render_template("auth/check_email.html", signup=True)
    return render_template("auth/forgot.html", resend=True)


@bp.route("/activation/<token>", methods=["GET", "POST"])
def activate(token):
    """Comptes d'exploitation invités (administration, modération, comptabilité, support)."""
    try:
        _, user = identity.get_activation(token)
    except DomainError as exc:
        return render_template("auth/link_invalid.html", message=str(exc)), 400
    if request.method == "POST":
        auth_limiter.check(f"activate:{client_ip()}")
        user = identity.activate(token, request.form.get("pseudo"), request.form.get("password"),
                                 request.form.get("password2"), request.form.get("phone"))
        login_session(user)
        flash("Compte activé.", "success")
        return redirect(home_for(user))
    return render_template("auth/activate.html", email=user.email)


@bp.route("/mot-de-passe/oublie", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        auth_limiter.check(f"reset:{client_ip()}")
        identity.request_password_reset(request.form.get("identifier"), base_url())
        return render_template("auth/check_email.html")
    return render_template("auth/forgot.html")


@bp.route("/mot-de-passe/reinitialiser/<token>", methods=["GET", "POST"])
def reset(token):
    if request.method == "POST":
        auth_limiter.check(f"reset-do:{client_ip()}")
        try:
            identity.reset_password(token, request.form.get("password"), request.form.get("password2"))
        except DomainError as exc:
            if "lien" in str(exc):
                return render_template("auth/link_invalid.html", message=str(exc)), 400
            raise
        session.clear()
        flash("Mot de passe modifié. Vous pouvez vous connecter.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset.html")


# ------------------------------------------------------------------ profil (§6.4, §7)
@bp.route("/compte/profil", methods=["GET", "POST"])
@login_required
def profile():
    user = g.user
    if request.method == "POST":
        was_incomplete = user.state == "profile_incomplete"
        profiles.update(user, request.form, request.files)
        if was_incomplete and user.state == "active":
            flash("Profil complété : votre compte est actif.", "success")
            return redirect(home_for(user))
        missing = profiles.missing(user)
        flash("Profil enregistré." + (f" Il manque : {', '.join(missing)}." if missing else ""),
              "success" if not missing else "info")
        return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html", profile=profiles.get(user), missing=profiles.missing(user),
                           completion=profiles.completion(user), visibility=profiles.VISIBILITY,
                           availability=profiles.AVAILABILITY, specializations=referentials.entries("specialization"),
                           licenses=referentials.entries("license"),
                           vehicle_categories=referentials.entries("vehicle_category"))


@bp.route("/compte/cv", methods=["GET", "POST"])
@login_required
def cv():
    """Expériences et formations (§7.1, §7.2) : alimentent le CV dynamique public après validation."""
    user = g.user
    access.require_perm(user, "cv.manage")
    if request.method == "POST":
        action = request.form.get("action")
        if action == "experience":
            profiles.save_experience(user, request.form, request.form.get("id") or None)
            flash("Expérience enregistrée.", "success")
        elif action == "delete_experience":
            profiles.delete_experience(user, request.form.get("id"))
            flash("Expérience supprimée.", "success")
        elif action == "training":
            profiles.save_training(user, request.form, request.form.get("id") or None)
            flash("Formation enregistrée.", "success")
        elif action == "delete_training":
            profiles.delete_training(user, request.form.get("id"))
            flash("Formation supprimée.", "success")
        return redirect(url_for("auth.cv"))
    edit_exp = request.args.get("exp")
    edit_trn = request.args.get("trn")
    exps, trns = profiles.experiences(user.id), profiles.trainings(user.id)
    return render_template("auth/cv.html", experiences=exps, trainings=trns,
                           edit_exp=next((e for e in exps if e.id == edit_exp), None),
                           edit_trn=next((t for t in trns if t.id == edit_trn), None),
                           levels=referentials.entries("training_level"))


@bp.route("/compte/securite", methods=["GET", "POST"])
@login_required
def security():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "password":
            identity.change_password(g.user, request.form.get("current"), request.form.get("password"),
                                     request.form.get("password2"))
            flash("Mot de passe modifié.", "success")
        elif action == "revoke":
            identity.revoke_session(g.user, request.form.get("session_id"))
            flash("Appareil déconnecté.", "success")
        elif action == "regional":
            identity.set_regional(g.user, request.form.get("language"), request.form.get("timezone"),
                                  current_app.config.get("LANGUAGES"))
            flash("Préférences enregistrées.", "success")
        elif action == "token":
            _, raw = identity.issue_api_token(g.user, request.form.get("name"))
            # Affiché une seule fois dans la réponse (jamais dans un flash : il transiterait par le cookie).
            from ..db import Session
            Session.commit()
            return render_template("auth/security.html", sessions=identity.sessions(g.user),
                                   current_sid=session.get("sid"), tokens=identity.api_tokens(g.user), new_token=raw)
        elif action == "revoke_token":
            identity.revoke_api_token(g.user, request.form.get("token_id"))
            flash("Jeton révoqué.", "success")
        elif action == "delete":
            profiles.delete_account(g.user, request.form.get("password"))
            from ..db import Session
            Session.commit()
            session.clear()
            flash("Votre compte a été supprimé et vos données personnelles anonymisées.", "success")
            return redirect(url_for("public.home"))
        return redirect(url_for("auth.security"))
    return render_template("auth/security.html", sessions=identity.sessions(g.user), current_sid=session.get("sid"),
                           tokens=identity.api_tokens(g.user))


@bp.route("/compte/donnees.json")
@login_required
def export():
    data = profiles.export_data(g.user)
    return Response(data, mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=mes-donnees-ymotors.json"})


@bp.route("/compte/verifications", methods=["GET", "POST"])
@login_required
def verifications():
    from sqlalchemy import select
    from ..db import Session
    from ..models import VerificationRecord
    from ..services import shops, trust
    if request.method == "POST":
        trust.request_verification(g.user, request.form.get("type"), request.files, request.form.get("note"),
                                   request.form.get("shop_id") or None)
        flash("Demande de vérification envoyée à l'équipe Y-Motors.", "success")
        return redirect(url_for("auth.verifications"))
    rows = Session.scalars(select(VerificationRecord).where(VerificationRecord.user_id == g.user.id)
                           .order_by(VerificationRecord.created_at.desc())).all()
    return render_template("auth/verifications.html", rows=rows, types=trust.VERIFICATIONS,
                           shops=shops.mine(g.user) if g.user.role in ("dealer", "parts_seller") else [],
                           badges=trust.badges(g.user))


@bp.route("/compte/notifications", methods=["GET", "POST"])
@login_required
def notifications():
    from sqlalchemy import select, update
    from ..db import Session
    from ..models import Notification
    from ..utils import utcnow
    if request.method == "POST":
        Session.execute(update(Notification).where(Notification.user_id == g.user.id, Notification.read_at.is_(None))
                        .values(read_at=utcnow()))
        return redirect(url_for("auth.notifications"))
    rows = Session.scalars(select(Notification).where(Notification.user_id == g.user.id)
                           .order_by(Notification.created_at.desc()).limit(100)).all()
    return render_template("auth/notifications.html", rows=rows)


@bp.route("/compte/gpu", methods=["GET", "POST"])
@login_required
def gpu():
    """Allocation de GPU au Workshop Cloud et rémunération (portefeuille distinct, retraits)."""
    from ..services import gpu as gpu_svc
    if request.method == "POST":
        action = request.form.get("action")
        if action == "register":
            alloc = gpu_svc.register(g.user, request.form)
            flash(f"GPU enregistré. Identifiant à renseigner dans l'agent Workshop : {alloc.id}", "success")
        elif action in ("pause", "resume", "revoke"):
            gpu_svc.set_allocation_status(g.user, request.form.get("allocation_id"),
                                          {"pause": "paused", "resume": "active", "revoke": "revoked"}[action])
            flash("Allocation mise à jour.", "success")
        elif action == "withdraw":
            gpu_svc.request_withdrawal(g.user, request.form.get("amount"), request.form.get("method"),
                                       request.form.get("phone"))
            flash("Demande de retrait enregistrée.", "success")
        return redirect(url_for("auth.gpu"))
    return render_template("auth/gpu.html", balance=gpu_svc.balance(g.user.id), allocations=gpu_svc.allocations(g.user),
                           entries=gpu_svc.entries(g.user.id), withdrawals=gpu_svc.withdrawals(g.user),
                           kinds=gpu_svc.KINDS)


@bp.context_processor
def _regional_choices():
    """Langues et fuseaux proposés sur la page Sécurité (readme_cons §33)."""
    from ..socle import regional
    return {"languages": {c: regional.LANGUAGE_NAMES.get(c, c) for c in
                          regional.available(current_app.config.get("LANGUAGES"))},
            "timezones": identity.TIMEZONES}
