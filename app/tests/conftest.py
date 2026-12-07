import os

import pytest
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from ymotors import create_app
from ymotors.db import Session
from ymotors.models import RoleAssignment, User
from ymotors.utils import utcnow

PWD = "motdepasse-test-2026"
DEMO_PWD = "demo-ymotors-2026"
PG_URL, PG_ACC_URL = os.getenv("TEST_PG_URL"), os.getenv("TEST_PG_ACC_URL")


def _reset_pg(url):
    from sqlalchemy import create_engine, text
    eng = create_engine(url)
    with eng.begin() as cx:
        cx.execute(text("DROP SCHEMA public CASCADE"))
        cx.execute(text("CREATE SCHEMA public"))
    eng.dispose()


@pytest.fixture
def app(tmp_path):
    if PG_URL:
        _reset_pg(PG_URL)
        _reset_pg(PG_ACC_URL)
    from ymotors.services import accounting_client
    accounting_client._local_ready["url"] = None
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ["SEED_DEMO_PASSWORD"] = DEMO_PWD
    app = create_app(
        TESTING=True, ENV="testing", SECRET_KEY="t" * 40, WTF_CSRF_ENABLED=False,
        DATABASE_URL=PG_URL or f"sqlite:///{tmp_path}/ops.sqlite3",
        ACCOUNTING_DATABASE_URL=PG_ACC_URL or f"sqlite:///{tmp_path}/acc.sqlite3", ACCOUNTING_URL="",
        STORAGE_PATH=str(tmp_path / "storage"), PUBLIC_BASE_URL="http://test.local",
        OWNER_EMAIL="direction@test.local", OWNER_PSEUDO="direction", OWNER_PASSWORD=PWD, OWNER_NAME="Awa Admin",
        SERVICE_TOKEN="s" * 40, WAVE_WEBHOOK_SECRET="w" * 40, REDIS_URL="", YGPU_ENABLED=False, YGPU_BASE_URL="",
        YGPU_CALLBACK_SECRET="g" * 40, KAFKA_BROKERS="",
    )
    from ymotors.web.api import ai_limiter, anon_limiter, device_limiter
    from ymotors.web.helpers import LIMITERS
    from ymotors.web.public import assistant_limiter
    with app.app_context():
        for limiter in (*LIMITERS, anon_limiter, device_limiter, ai_limiter, assistant_limiter):
            limiter.reset()
        yield app
        Session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def make_staff(email, role):
    user = User(email=email, pseudo=email.split("@")[0].replace(".", "_"), password_hash=generate_password_hash(PWD),
                state="active", email_verified_at=utcnow(), first_name="Staff", last_name=role, role="")
    Session.add(user)
    Session.flush()
    Session.add(RoleAssignment(user_id=user.id, role=role, scope_type="global"))
    Session.commit()
    return user


def login(client, identifier, pwd=None):
    pwd = pwd or (DEMO_PWD if identifier.startswith("demo_") else PWD)
    if "@" in identifier:  # la connexion se fait par pseudo uniquement : on retrouve celui du compte
        from sqlalchemy import func, select
        from ymotors.db import Session
        from ymotors.models import User
        identifier = Session.scalar(select(User.pseudo).where(func.lower(User.email) == identifier.lower())) or identifier
    r = client.post("/connexion", data={"identifier": identifier, "password": pwd})
    assert r.status_code == 302 and "/connexion" not in r.headers["Location"], r.data[:300]
    return r


@pytest.fixture
def world(app):
    from ymotors.seed import seed_demo
    seed_demo()
    Session.commit()
    return {u.pseudo: u for u in Session.scalars(select(User).where(User.pseudo.like("demo_%")))}
