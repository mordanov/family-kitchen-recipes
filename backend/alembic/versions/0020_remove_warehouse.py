"""Remove warehouse data and unused PostgreSQL search index.

Revision ID: 0020
Revises: 0019
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM app_settings WHERE key IN "
        "('warehouse_product_synonyms', 'warehouse_phrase_synonyms', 'warehouse_unresolved_synonyms')"
    )
    op.drop_table("receipt_drafts")
    op.drop_table("prepared_dishes")
    op.drop_table("stock_items")
    op.drop_index("ix_recipes_search_vector", table_name="recipes")
    op.drop_column("recipes", "search_vector")


def downgrade() -> None:
    op.add_column(
        "recipes",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('russian', coalesce(title, '') || ' ' || "
                "coalesce(ingredients, '') || ' ' || coalesce(recipe, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.create_index("ix_recipes_search_vector", "recipes", ["search_vector"], postgresql_using="gin")
    op.create_table(
        "stock_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("quantity", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
        sa.Column("added_on", sa.Date(), nullable=False),
    )
    op.create_table(
        "prepared_dishes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipe_id", sa.Integer(), sa.ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("servings", sa.Float(), nullable=False),
        sa.Column("note", sa.String(500)),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
        sa.Column("added_on", sa.Date(), nullable=False),
    )
    op.create_table(
        "receipt_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ocr_text", sa.Text()),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime()),
    )
