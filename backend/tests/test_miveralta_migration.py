import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


def _migration():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0021_miveralta_recipe_scope.py"
    spec = importlib.util.spec_from_file_location("miveralta_recipe_scope", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_upgrade_preserves_existing_recipes_as_legacy_shared():
    engine = create_engine("sqlite://")
    migration = _migration()
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE recipes (id INTEGER PRIMARY KEY, title VARCHAR(200) NOT NULL)"))
        conn.execute(text("INSERT INTO recipes VALUES (1, 'Legacy soup')"))

        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()

        row = conn.execute(text("SELECT title, family_id, owner_member_id, visibility, version FROM recipes")).one()
        assert row == ("Legacy soup", None, None, None, 1)


def test_mapping_unique_constraint_prevents_ambiguous_member_mapping():
    engine = create_engine("sqlite://")
    migration = _migration()
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE recipes (id INTEGER PRIMARY KEY, title VARCHAR(200) NOT NULL)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        conn.execute(text("INSERT INTO users VALUES (1), (2)"))
        conn.execute(text(
            "INSERT INTO miveralta_member_mappings "
            "(family_id, member_id, kitchen_user_id, created_at) VALUES "
            "('10000000-0000-0000-0000-000000000001', "
            "'20000000-0000-0000-0000-000000000001', 2, CURRENT_TIMESTAMP)"
        ))
        with pytest.raises(IntegrityError):
            conn.execute(text(
                "INSERT INTO miveralta_member_mappings "
                "(family_id, member_id, kitchen_user_id, created_at) VALUES "
                "('10000000-0000-0000-0000-000000000001', "
                "'20000000-0000-0000-0000-000000000001', 1, CURRENT_TIMESTAMP)"
            ))


def test_empty_integration_data_can_be_downgraded():
    engine = create_engine("sqlite://")
    migration = _migration()
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE recipes (id INTEGER PRIMARY KEY, title VARCHAR(200) NOT NULL)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.downgrade()

        assert "miveralta_member_mappings" not in inspect(conn).get_table_names()
        assert "miveralta_idempotency_records" not in inspect(conn).get_table_names()
        assert {column["name"] for column in inspect(conn).get_columns("recipes")} == {"id", "title"}
