"""Tâches planifiées (worker Y-Motors).

À chaque tick : file de validation Y-GPU (réessais, backoff, dead letter), file d'emails, expiration des
réservations et demandes sans réponse, relais de l'outbox vers Redpanda (si configuré), comptabilisation.
Une fois par jour (verrou JobRun) : échéances des forfaits, frais impayés, paiements mobiles abandonnés,
alertes de revue humaine en retard, purge des conversations IA et des journaux techniques.
"""
import logging
from datetime import timedelta

from sqlalchemy import delete

from ..db import Session
from ..models import ApiRequestLog
from ..utils import utcnow
from . import assistant, bookings, mailer, payments, requests, subscriptions, validation
from .common import claim_job, finish_job, notify_many

log = logging.getLogger("ymotors.jobs")


def _step(report, name, fn):
    try:
        report[name] = fn()
        Session.commit()
    except Exception:
        Session.rollback()
        log.exception("Tâche %s en échec", name)
        report[name] = "error"


def alert_overdue_reviews():
    late = validation.overdue_reviews()
    if late:
        from .trust import moderators
        notify_many(moderators(), "moderation", f"{len(late)} validation(s) en attente au-delà du délai",
                    link="/admin/validations", dedup_key=f"late-reviews:{utcnow():%Y%m%d}")
    return len(late)


def tick():
    report = {}
    _step(report, "validations", validation.process_queue)
    _step(report, "mails", mailer.process_queue)
    _step(report, "bookings_expired", bookings.expire_stale)
    _step(report, "requests_expired", requests.expire_stale)
    try:
        from . import relay
        _step(report, "relay", relay.publish_pending)
    except ImportError:
        pass
    from . import platform
    _step(report, "backups", platform.scheduled)
    from . import graph
    _step(report, "graph", graph.sync)
    day = utcnow().date()
    run = claim_job("daily", f"daily:{day.isoformat()}")
    Session.commit()
    if run:
        daily = {}
        _step(daily, "subscriptions", subscriptions.process_due)
        _step(daily, "charges_overdue", subscriptions.process_overdue)
        _step(daily, "payments_cleaned", payments.cleanup_stale)
        _step(daily, "reviews_late", alert_overdue_reviews)
        _step(daily, "assistant_purged", assistant.purge)
        _step(daily, "api_logs_purged", lambda: Session.execute(delete(ApiRequestLog).where(
            ApiRequestLog.created_at < utcnow() - timedelta(days=30))).rowcount)
        _step(daily, "accounting_backups", platform.check_accounting_backups)
        finish_job(run, **{k: str(v) for k, v in daily.items()})
        Session.commit()
        report["daily"] = daily
    try:
        from . import accounting_client
        report["accounting"] = accounting_client.sync()
    except Exception:
        Session.rollback()
        log.exception("Comptabilisation locale en échec")
    return report
