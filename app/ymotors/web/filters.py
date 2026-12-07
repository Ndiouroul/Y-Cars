from datetime import datetime
from zoneinfo import ZoneInfo

from flask import g, has_request_context, url_for
from markupsafe import Markup, escape
from sqlalchemy import func, select

from ..utils import fcfa, fmt_qty, utcnow


def register(app):
    tz = ZoneInfo(app.config.get("TIMEZONE", "Africa/Dakar"))

    @app.template_filter("fcfa")
    def _fcfa(value):
        return fcfa(value or 0)

    @app.template_filter("qty")
    def _qty(value):
        return fmt_qty(value or 0)

    @app.template_filter("dt")
    def _dt(value, fmt="%d/%m/%Y %H:%M"):
        if not value:
            return "—"
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if isinstance(value, datetime):
            zone = tz
            if has_request_context() and getattr(g, "tz", None):
                try:
                    zone = ZoneInfo(g.tz)  # fuseau préféré de l'utilisateur (readme_cons §33)
                except Exception:
                    zone = tz
            value = value.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone) if value.tzinfo is None \
                else value.astimezone(zone)
        return value.strftime(fmt)

    @app.template_filter("media")
    def _media(key):
        return url_for("public.media", key=key) if key else ""

    @app.template_filter("nl2br")
    def _nl2br(text):
        return Markup("<br>".join(escape(text or "").split("\n")))

    @app.template_filter("pct")
    def _pct(value):
        return "—" if value is None else f"{float(value) * 100:.0f} %"

    @app.template_filter("km")
    def _km(value):
        return "—" if value in (None, "") else f"{int(value):,}".replace(",", "\u202f") + " km"

    @app.template_filter("thumb")
    def _thumb(images):
        return url_for("public.media", key=images[0]) if images else ""

    @app.template_filter("initials")
    def _initials(name):
        parts = [p for p in (name or "?").replace("-", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or "?"

    from ..socle import senegal
    app.jinja_env.globals["senegal_options"] = senegal.as_options()

    @app.context_processor
    def inject():
        from ..models import Notification
        from ..services import access
        from ..db import Session
        user = getattr(g, "user", None)
        unread = 0
        if user:
            unread = Session.scalar(select(func.count()).select_from(Notification).where(
                Notification.user_id == user.id, Notification.read_at.is_(None))) or 0
        roles = access.role_names(user) if user else set()
        unread_messages = 0
        if user and user.state == "active":
            from ..services import messaging
            unread_messages = messaging.unread_total(user)
        def user_name(uid):
            from ..models import User
            u = Session.get(User, uid) if uid else None
            return u.display_name if u else "—"

        return {"user_name": user_name, "current_user": user, "unread_notifications": unread, "unread_messages": unread_messages,
                "now": utcnow(), "user_roles": roles, "is_staff": bool(roles), "ROLES": access.ROLES,
                "ACCOUNT_ROLES": access.ACCOUNT_ROLES, "has_any": lambda *names: bool(roles & set(names))}
