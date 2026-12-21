import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from tests.interfaces.web.harness import WebHarness

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv

# The schema that the web app's TypeScript client is generated from.
SCHEMA = Path(__file__).parents[3] / "web" / "openapi.json"
UPDATE = "BEETS_MANAGER_UPDATE_OPENAPI"


def test_the_committed_schema_is_the_app_s(beets_env: BeetsEnv, tmp_path: Path) -> None:
    web = WebHarness(beets_env, tmp_path)
    schema = json.dumps(web.app(web.services()).openapi(), indent=2, sort_keys=True)
    text = f"{schema}\n"
    if os.environ.get(UPDATE) == "1":
        SCHEMA.parent.mkdir(exist_ok=True)
        _ = SCHEMA.write_text(text, encoding="utf-8")
    assert SCHEMA.read_text(encoding="utf-8") == text
