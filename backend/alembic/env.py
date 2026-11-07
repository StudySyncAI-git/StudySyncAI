"""Alembic 环境：元数据来自 app.models，数据库地址来自配置。"""
from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.db import make_engine
from app.models import Base

config = context.config
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=f"sqlite:///{get_settings().db_path}",
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,  # SQLite 需要 batch 模式做表结构变更
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        {"sqlalchemy.url": f"sqlite:///{get_settings().db_path}"},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    ) if False else make_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
