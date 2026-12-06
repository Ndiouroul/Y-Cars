"""Configuration technique de Y-Motors (variables d'environnement).

Les règles commerciales et opérationnelles (seuils de validation IA, quotas et frais des forfaits,
délais de réservation, retrait GPU minimal…) ne sont PAS ici : elles vivent dans une configuration versionnée en base (services/settings.py),
et les forfaits / catégories / marques dans des référentiels administrables (services/referentials.py).
"""
import os


def _bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _dsn(value):
    if value and value.startswith(("postgres://", "postgresql://", "postgresql+psycopg2://")):
        return "postgresql+psycopg://" + value.split("://", 1)[1]
    return value


class Config:
    def __init__(self, **overrides):
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.ENV = os.getenv("APP_ENV", "development")
        self.SECRET_KEY = os.getenv("SECRET_KEY") or "dev-only-change-me"
        self.STORAGE_PATH = os.getenv("STORAGE_PATH") or os.path.join(base_dir, "storage")
        dsn = _dsn(os.getenv("POSTGRES_DSN") or os.getenv("DATABASE_URL"))
        self.DATABASE_URL = dsn or "sqlite:///" + os.path.join(self.STORAGE_PATH, "ymotors.sqlite3")
        self.ACCOUNTING_DATABASE_URL = _dsn(os.getenv("ACCOUNTING_DATABASE_URL")) or self.DATABASE_URL
        self.ACCOUNTING_URL = (os.getenv("ACCOUNTING_URL") or "").rstrip("/")
        self.ACCOUNTING_API_TOKEN = os.getenv("ACCOUNTING_API_TOKEN", "")
        self.ACCOUNTING_SIGNING_KEY = os.getenv("ACCOUNTING_SIGNING_KEY", "")
        self.DB_ECHO = _bool("POSTGRES_ECHO")
        self.AUTO_MIGRATE = _bool("AUTO_MIGRATE", True)

        self.PUBLIC_BASE_URL = (os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")
        self.TIMEZONE = os.getenv("APP_TIMEZONE", "Africa/Dakar")
        self.REDIS_URL = os.getenv("REDIS_URL", "")
        # readme_cons §24 : versions minimales des clients ; §33 : langues proposées.
        self.MIN_CLIENT_VERSIONS = os.getenv("MIN_CLIENT_VERSIONS", "")
        self.LANGUAGES = os.getenv("LANGUAGES", "fr,en")

        self.MAIL_SERVER = os.getenv("MAIL_SERVER", "")
        self.MAIL_PORT = int(os.getenv("MAIL_PORT", "587") or 587)
        self.MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
        self.MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
        self.MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "") or self.MAIL_USERNAME
        self.MAIL_USE_TLS = _bool("MAIL_USE_TLS", True)
        self.MAIL_USE_SSL = _bool("MAIL_USE_SSL", False)
        self.SMS_GATEWAY_URL = os.getenv("SMS_GATEWAY_URL", "")
        self.SMS_GATEWAY_TOKEN = os.getenv("SMS_GATEWAY_TOKEN", "")

        # Paiements mobiles : confirmation serveur à serveur signée (HMAC) ; sinon vérification manuelle
        # par une personne habilitée différente de celle qui a saisi le paiement.
        self.WAVE_WEBHOOK_SECRET = os.getenv("WAVE_WEBHOOK_SECRET", "")
        self.ORANGE_MONEY_WEBHOOK_SECRET = os.getenv("ORANGE_MONEY_WEBHOOK_SECRET", "")

        # Jeton de service (contributions GPU poussées par Workshop Cloud / GPUServeur, métriques internes).
        self.SERVICE_TOKEN = os.getenv("YMOTORS_SERVICE_TOKEN", "")
        # Y-GPU (§31) : validation intelligente et assistant conversationnel. Aucune adresse codée en dur.
        self.YGPU_ENABLED = _bool("YGPU_ENABLED", False)
        self.YGPU_BASE_URL = (os.getenv("YGPU_BASE_URL") or "").rstrip("/")
        self.YGPU_API_KEY = os.getenv("YGPU_API_KEY", "")
        self.YGPU_VALIDATION_PATH = os.getenv("YGPU_VALIDATION_PATH", "/validation/requests")
        self.YGPU_CONVERSATION_PATH = os.getenv("YGPU_CONVERSATION_PATH", "/conversations")
        self.YGPU_VALIDATION_TIMEOUT = float(os.getenv("YGPU_VALIDATION_TIMEOUT", "30") or 30)
        self.YGPU_CONVERSATION_TIMEOUT = float(os.getenv("YGPU_CONVERSATION_TIMEOUT", "60") or 60)
        # Secret partagé pour les rappels asynchrones de Y-GPU (HMAC du corps).
        self.YGPU_CALLBACK_SECRET = os.getenv("YGPU_CALLBACK_SECRET", "")
        # Sessions (§6.6).
        self.SESSION_MAX_DAYS = int(os.getenv("SESSION_MAX_DAYS", "30") or 30)
        self.SESSION_IDLE_DAYS = int(os.getenv("SESSION_IDLE_DAYS", "7") or 7)
        # Cartographie (§17.3) : lien externe paramétrable ({lat}, {lng}, {q}) ; aucune clé côté navigateur.
        self.MAP_LINK_TEMPLATE = os.getenv("MAP_LINK_TEMPLATE",
                                           "https://www.openstreetmap.org/?mlat={lat}&mlon={lng}#map=16/{lat}/{lng}")
        self.MAP_SEARCH_TEMPLATE = os.getenv("MAP_SEARCH_TEMPLATE",
                                             "https://www.openstreetmap.org/search?query={q}")
        # Bus d'événements (Redpanda / Kafka) : relais facultatif de l'outbox.
        self.KAFKA_BROKERS = os.getenv("KAFKA_BROKERS", "")
        self.KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "ymotors.events")
        self.YGPU_ALLOW_HTTP = _bool("YGPU_ALLOW_HTTP", False)
        self.ACTIVATION_TTL_HOURS = int(os.getenv("ACTIVATION_TTL_HOURS", "72"))
        self.TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0") or 0)

        # Compte d'administration initial (DASH_* ou, pour compatibilité avec l'ancien .env, ADMIN_*).
        self.OWNER_EMAIL = os.getenv("DASH_EMAIL") or os.getenv("ADMIN_EMAIL", "")
        self.OWNER_PSEUDO = os.getenv("DASH_USER") or os.getenv("ADMIN_USERNAME", "")
        self.OWNER_PASSWORD = os.getenv("DASH_PWD") or os.getenv("ADMIN_PASSWORD", "")
        self.OWNER_NAME = os.getenv("DASH_NOM") or " ".join(
            x for x in (os.getenv("ADMIN_PRENOM", ""), os.getenv("ADMIN_NOM", "")) if x)
        self.OWNER_PHONE = os.getenv("DASH_PHONE") or os.getenv("ADMIN_PHONE", "")

        self.SEED_DEMO = _bool("SEED_DEMO", False)
        self.TESTING = False
        self.MAX_CONTENT_LENGTH = 12 * 1024 * 1024
        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SAMESITE = "Lax"
        self.SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", self.ENV == "production")
        self.WTF_CSRF_TIME_LIMIT = None

        for key, value in overrides.items():
            setattr(self, key, value)

    def as_dict(self):
        return {k: v for k, v in self.__dict__.items() if k.isupper()}


def check_production(config):
    """Refuse de démarrer en production avec une configuration dangereuse."""
    if config.get("ENV") != "production":
        return
    problems = []
    key = config.get("SECRET_KEY") or ""
    if key == "dev-only-change-me" or len(key) < 32:
        problems.append("SECRET_KEY doit contenir au moins 32 caractères aléatoires")
    if config.get("SEED_DEMO"):
        problems.append("SEED_DEMO doit être désactivé")
    if config.get("OWNER_PASSWORD") and len(config["OWNER_PASSWORD"]) < 12:
        problems.append("DASH_PWD doit contenir au moins 12 caractères")
    if not config.get("ACCOUNTING_URL"):
        problems.append("ACCOUNTING_URL est obligatoire (service comptable indépendant)")
    elif len(config.get("ACCOUNTING_API_TOKEN") or "") < 32:
        problems.append("ACCOUNTING_API_TOKEN doit contenir au moins 32 caractères")
    for name in ("WAVE_WEBHOOK_SECRET", "ORANGE_MONEY_WEBHOOK_SECRET", "SERVICE_TOKEN", "YGPU_CALLBACK_SECRET"):
        if config.get(name) and len(config[name]) < 32:
            problems.append(f"{name} doit contenir au moins 32 caractères")
    if config.get("YGPU_ENABLED") and not config.get("YGPU_BASE_URL", "").startswith("https://") and \
            not config.get("YGPU_ALLOW_HTTP"):
        problems.append("YGPU_BASE_URL doit être en HTTPS (ou YGPU_ALLOW_HTTP pour un réseau interne)")
    if config.get("DATABASE_URL", "").startswith("sqlite"):
        problems.append("PostgreSQL est obligatoire en production")
    if problems:
        raise RuntimeError("Configuration de production refusée : " + " ; ".join(problems) + ".")
