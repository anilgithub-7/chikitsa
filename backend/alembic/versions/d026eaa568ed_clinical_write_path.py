"""clinical write path

Revision ID: d026eaa568ed
Revises: 2a62e1a8b7ac
Create Date: 2026-12-17 13:09:19.986715

Gives a doctor somewhere to write. Until now ``diagnoses`` and
``prescriptions`` were read-only tables whose every row came from the seed
script, so the clinical half of the product had no storage behind it.

Three of the changes here are what autogenerate produced. The fourth is not:
the partial unique index that stops two patients holding one slot tested
``status = 'scheduled'`` literally, and the new ``confirmed`` status would
have fallen straight through it -- confirming an appointment would have
released its slot for someone else to book. Alembic does not compare index
predicates, so it saw nothing to do; this swap is written by hand.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd026eaa568ed'
down_revision: Union[str, Sequence[str], None] = '2a62e1a8b7ac'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SLOT_INDEX = "one_scheduled_appointment_per_doctor_slot"
_ACTIVE = "status IN ('scheduled', 'confirmed')"
_SCHEDULED_ONLY = "status = 'scheduled'"


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("appointments", schema=None) as batch_op:
        # server_default, not just a Python default: these columns are added to
        # tables that already have rows, and a NOT NULL column with nothing to
        # put in it fails the backfill rather than the migration review.
        batch_op.add_column(
            sa.Column("visit_notes", sa.Text(), nullable=False, server_default="")
        )

    with op.batch_alter_table("diagnoses", schema=None) as batch_op:
        batch_op.add_column(sa.Column("created_by_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_diagnoses_created_by_id_users", "users",
            ["created_by_id"], ["id"], ondelete="SET NULL",
        )

    with op.batch_alter_table("prescriptions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("created_by_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_prescriptions_created_by_id_users", "users",
            ["created_by_id"], ["id"], ondelete="SET NULL",
        )

    # Widen the slot lock to cover confirmed appointments. Done outside batch
    # mode: SQLite drops and creates indexes natively, so there is no need to
    # rebuild the table for this.
    op.drop_index(_SLOT_INDEX, table_name="appointments")
    op.create_index(
        _SLOT_INDEX, "appointments", ["doctor_id", "scheduled_for"], unique=True,
        sqlite_where=sa.text(_ACTIVE), postgresql_where=sa.text(_ACTIVE),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Narrowing the predicate back can leave two confirmed appointments in one
    # slot that the old index would never have permitted. Nothing can be done
    # about that here -- it is the honest consequence of going backwards -- but
    # the index is rebuilt first so the failure, if any, surfaces immediately
    # rather than at the next booking.
    op.drop_index(_SLOT_INDEX, table_name="appointments")
    op.create_index(
        _SLOT_INDEX, "appointments", ["doctor_id", "scheduled_for"], unique=True,
        sqlite_where=sa.text(_SCHEDULED_ONLY), postgresql_where=sa.text(_SCHEDULED_ONLY),
    )

    # Dropping a column takes its foreign key with it, on Postgres directly and
    # on SQLite through the table rebuild batch mode performs. An explicit
    # drop_constraint here is what autogenerate wrote and it cannot run: the
    # constraint had no name to drop it by.
    with op.batch_alter_table("prescriptions", schema=None) as batch_op:
        batch_op.drop_column("created_by_id")

    with op.batch_alter_table("diagnoses", schema=None) as batch_op:
        batch_op.drop_column("created_by_id")

    with op.batch_alter_table("appointments", schema=None) as batch_op:
        batch_op.drop_column("visit_notes")
