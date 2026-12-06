import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_migration_removes_warehouse_data_but_keeps_recipe_and_other_settings():
    migration_path = Path(__file__).resolve().parents[1] / "alembic/versions/0020_remove_warehouse.py"
    assert migration_path.exists()
    spec = importlib.util.spec_from_file_location("remove_warehouse_migration", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        for table in ("stock_items", "prepared_dishes", "receipt_drafts"):
            conn.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
            conn.execute(text(f"INSERT INTO {table} VALUES (1)"))
        conn.execute(text("CREATE TABLE app_settings (key TEXT, value TEXT)"))
        conn.execute(text(
            "INSERT INTO app_settings VALUES "
            "('warehouse_product_synonyms', 'old'), ('warehouse_phrase_synonyms', 'old'), "
            "('warehouse_unresolved_synonyms', 'old'), ('other', 'keep')"
        ))
        conn.execute(text("CREATE TABLE recipes (id INTEGER PRIMARY KEY, shopping_list TEXT, search_vector TEXT)"))
        conn.execute(text("CREATE INDEX ix_recipes_search_vector ON recipes (search_vector)"))
        conn.execute(text("INSERT INTO recipes VALUES (1, 'flour', 'flour')"))

        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()

        assert not {"stock_items", "prepared_dishes", "receipt_drafts"} & set(inspect(conn).get_table_names())
        assert conn.execute(text("SELECT key, value FROM app_settings")).all() == [("other", "keep")]
        assert conn.execute(text("SELECT shopping_list FROM recipes")).scalar_one() == "flour"
        assert "search_vector" not in {column["name"] for column in inspect(conn).get_columns("recipes")}
