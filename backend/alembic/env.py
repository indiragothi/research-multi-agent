"""Alembic setup. The database address comes from the app settings, not from alembic.ini."""

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings
from app.database.models import Base
from app.database.session import database_url


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    # LangGraph creates and updates its own checkpoint tables.
    if type_ == "table" and name.startswith("checkpoint"):
        return False
    # This link to Supabase's auth schema is written by hand in the first migration.
    return name != "fk_profiles_auth_users"


engine = create_engine(database_url(get_settings()), poolclass=pool.NullPool)
with engine.connect() as connection:
    context.configure(
        connection=connection, target_metadata=Base.metadata, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()
