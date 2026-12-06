"""YGPUClient (§31.2) : seul composant autorisé à communiquer avec Y-GPU.

Gère l'authentification, la sérialisation, les références d'images, les délais d'attente, la classification
des erreurs, la journalisation et la corrélation. Aucune adresse n'est codée en dur (§31.1) : tout vient de
la configuration. Les routes de validation et de conversation sont configurées séparément (§31.7).

Erreurs :
- ``YGPUUnavailable`` : réseau, délai dépassé, 5xx, 429 → réessai avec backoff (VALIDATION_SERVICE_UNAVAILABLE) ;
- ``YGPURefused`` : requête refusée (4xx) → erreur technique définitive, file d'erreurs, jamais un rejet métier.
"""
import logging
import time

from flask import current_app

log = logging.getLogger("ymotors.ygpu")


class YGPUUnavailable(Exception):
    pass


class YGPURefused(Exception):
    pass


def enabled():
    cfg = current_app.config
    return bool(cfg.get("YGPU_ENABLED") and cfg.get("YGPU_BASE_URL"))


def _request(method, path, payload=None, timeout=None, request_id=""):
    cfg = current_app.config
    url = cfg["YGPU_BASE_URL"].rstrip("/") + path
    headers = {"Accept": "application/json", "X-Request-ID": request_id or "", "User-Agent": "Y-Motors/1"}
    if cfg.get("YGPU_API_KEY"):
        headers["Authorization"] = f"Bearer {cfg['YGPU_API_KEY']}"
    started = time.monotonic()
    try:
        import requests
        resp = requests.request(method, url, json=payload, headers=headers,
                                timeout=timeout or cfg.get("YGPU_VALIDATION_TIMEOUT", 30), allow_redirects=False)
    except Exception as exc:  # réseau, DNS, délai : indisponibilité technique
        log.warning("Y-GPU %s %s indisponible (%s) req=%s", method, path, type(exc).__name__, request_id)
        raise YGPUUnavailable(type(exc).__name__)
    elapsed = int((time.monotonic() - started) * 1000)
    log.info("Y-GPU %s %s → %s en %d ms req=%s", method, path, resp.status_code, elapsed, request_id)
    if resp.status_code >= 500 or resp.status_code == 429:
        raise YGPUUnavailable(f"HTTP {resp.status_code}")
    if resp.status_code >= 400:
        raise YGPURefused(f"HTTP {resp.status_code}")
    try:
        data = resp.json()
    except ValueError:
        raise YGPUUnavailable("Réponse non JSON")
    if not isinstance(data, dict):
        raise YGPUUnavailable("Réponse inattendue")
    return data


def validate_entity(payload):
    """POST du paquet complet de validation (§19.4, §31.3). Réponse synchrone (résultat) ou asynchrone."""
    cfg = current_app.config
    return _request("POST", cfg.get("YGPU_VALIDATION_PATH", "/validation/requests"), payload,
                    cfg.get("YGPU_VALIDATION_TIMEOUT", 30), payload.get("request_id", ""))


def validation_status(request_id):
    cfg = current_app.config
    return _request("GET", cfg.get("YGPU_VALIDATION_PATH", "/validation/requests").rstrip("/") + f"/{request_id}",
                    None, cfg.get("YGPU_VALIDATION_TIMEOUT", 30), request_id)


def create_conversation(conversation_id, user_ref):
    cfg = current_app.config
    return _request("POST", cfg.get("YGPU_CONVERSATION_PATH", "/conversations"),
                    {"conversation_id": conversation_id, "user": user_ref},
                    cfg.get("YGPU_CONVERSATION_TIMEOUT", 60), conversation_id)


def send_conversation_message(conversation_id, payload):
    cfg = current_app.config
    path = cfg.get("YGPU_CONVERSATION_PATH", "/conversations").rstrip("/") + f"/{conversation_id}/messages"
    return _request("POST", path, payload, cfg.get("YGPU_CONVERSATION_TIMEOUT", 60), conversation_id)
