import re
from pathlib import Path

import pytest

from beets_manager import actions, runtime

APPLICATION_NAME = re.compile(r"beets[-_]manager", re.IGNORECASE)
SHARED_SOURCES = (
    *sorted(Path(runtime.__file__).parent.glob("*.py")),
    Path(actions.__file__),
)


@pytest.mark.parametrize(
    "source", SHARED_SOURCES, ids=[source.name for source in SHARED_SOURCES]
)
def test_shared_modules_do_not_name_the_application(source: Path) -> None:
    assert APPLICATION_NAME.search(source.read_text()) is None
