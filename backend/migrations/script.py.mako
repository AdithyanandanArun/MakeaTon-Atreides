"""${message}

Revision: ${up_revision}
Parent: ${down_revision | comma,n}
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}
revision: str = ${repr(up_revision)}
down_revision: Union[str, Sequence[str], None] = ${repr(down_revision)}
branch_labels: Union[str, Sequence[str], None] = ${repr(branch_labels)}
depends_on: Union[str, Sequence[str], None] = ${repr(depends_on)}


def upgrade() -> None:
    """Apply this reviewed schema change."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """Reverse this schema change when safe."""
    ${downgrades if downgrades else "pass"}
