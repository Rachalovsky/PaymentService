import re
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool
from src.core.config import settings
from src.db.models.base import Base
from src.db.models.outbox import OutboxEvent  # noqa: F401
from src.db.models.payments import Payment  # noqa: F401

config = context.config

# Не перезаписывать URL, заданный извне (pytest, CI) через Config.set_main_option
_PLACEHOLDER_URL = "driver://user:pass@localhost/dbname"
_configured_url = config.get_main_option("sqlalchemy.url")
if not _configured_url or _configured_url == _PLACEHOLDER_URL:
    config.set_main_option("sqlalchemy.url", settings.postgres.DATABASE_URL_SYNC)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

VERSIONS_DIR = Path(__file__).resolve().parent / "versions"
REV_ID_IN_FILENAME = re.compile(r"^(\d{4})_")


def _next_revision_id() -> str:
    numbers: list[int] = []
    if VERSIONS_DIR.exists():
        for path in VERSIONS_DIR.glob("*.py"):
            if match := REV_ID_IN_FILENAME.match(path.name):
                numbers.append(int(match.group(1)))
    return f"{max(numbers, default=0) + 1:04d}"


def process_revision_directives(context, revision, directives) -> None:
    """Нумерация 0001, 0002, … только при создании ревизии (не при upgrade)."""
    if not directives:
        return
    cmd_opts = config.cmd_opts
    if cmd_opts is not None and getattr(cmd_opts, "rev_id", None):
        return
    directives[0].rev_id = _next_revision_id()


def _alembic_command_name() -> str | None:
    """Имя CLI-команды: revision, upgrade, ... (cmd в Alembic может быть tuple)."""
    cmd_opts = config.cmd_opts
    if cmd_opts is None:
        return None
    cmd = getattr(cmd_opts, "cmd", None)
    if cmd is None:
        return None
    if isinstance(cmd, tuple):
        for item in cmd:
            name = getattr(item, "__name__", None)
            if name:
                return name
        return None
    return getattr(cmd, "__name__", None)


def _is_revision_command() -> bool:
    return _alembic_command_name() == "revision"


def _configure_context(**kwargs) -> None:
    if _is_revision_command():
        kwargs["process_revision_directives"] = process_revision_directives
    context.configure(**kwargs)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    _configure_context(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {}) or {}
    section["sqlalchemy.url"] = config.get_main_option("sqlalchemy.url")
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        _configure_context(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
