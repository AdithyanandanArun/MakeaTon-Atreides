"""Join FirstGear V2 domain migrations

Revision: v2_release
Parent: v2_comms, v2_family, v2_fleet, v2_learning, v2_security, v2_special
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'v2_release'
down_revision: Union[str, Sequence[str], None] = ('v2_comms', 'v2_family', 'v2_fleet', 'v2_learning', 'v2_security', 'v2_special')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply this reviewed schema change."""
    pass


def downgrade() -> None:
    """Reverse this schema change when safe."""
    pass
