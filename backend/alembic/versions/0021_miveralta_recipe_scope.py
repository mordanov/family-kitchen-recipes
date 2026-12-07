"""Persist explicit Miveralta recipe scope and idempotency records.

Revision ID: 0021
Revises: 0020
"""
from alembic import op
import sqlalchemy as sa


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("recipes") as batch:
        batch.add_column(sa.Column("family_id", sa.Uuid(as_uuid=False), nullable=True))
        batch.add_column(sa.Column("owner_member_id", sa.Uuid(as_uuid=False), nullable=True))
        batch.add_column(sa.Column("visibility", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("version", sa.Integer(), server_default="1", nullable=False))
        batch.add_column(sa.Column("integration_description", sa.Text(), nullable=True))
        batch.add_column(sa.Column("integration_categories", sa.Text(), nullable=True))
        batch.add_column(sa.Column("source_url", sa.String(length=2000), nullable=True))
        batch.add_column(sa.Column("attribution", sa.Text(), nullable=True))

    op.create_table(
        "miveralta_member_mappings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("family_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("member_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("kitchen_user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["kitchen_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("family_id", "member_id", name="uq_miveralta_family_member"),
        sa.UniqueConstraint("kitchen_user_id", name="uq_miveralta_kitchen_user"),
    )
    op.create_table(
        "miveralta_idempotency_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("family_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("member_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "family_id",
            "member_id",
            "idempotency_key",
            name="uq_miveralta_idempotency",
        ),
    )


def downgrade() -> None:
    op.drop_table("miveralta_idempotency_records")
    op.drop_table("miveralta_member_mappings")
    with op.batch_alter_table("recipes") as batch:
        batch.drop_column("attribution")
        batch.drop_column("source_url")
        batch.drop_column("integration_categories")
        batch.drop_column("integration_description")
        batch.drop_column("version")
        batch.drop_column("visibility")
        batch.drop_column("owner_member_id")
        batch.drop_column("family_id")
