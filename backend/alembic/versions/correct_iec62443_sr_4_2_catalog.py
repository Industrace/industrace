"""Correct IEC 62443-3-3 SR 4.2, SR 4.3, and SR 1.10 catalog rows.

Revision ID: correct_sr_4_2_catalog
Revises: add_vuln_tenant_contrib
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy.orm import Session

revision: str = "correct_sr_4_2_catalog"
down_revision: Union[str, None] = "add_vuln_tenant_contrib"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.init_data.correct_iec62443_sr_catalog import correct_iec62443_sr_catalog

    session = Session(bind=op.get_bind())
    correct_iec62443_sr_catalog(session)
    session.flush()


def downgrade() -> None:
    from app.init_data.correct_iec62443_sr_catalog import revert_iec62443_sr_catalog

    session = Session(bind=op.get_bind())
    revert_iec62443_sr_catalog(session)
    session.flush()
