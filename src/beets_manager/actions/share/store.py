from typing import TYPE_CHECKING

import tomlkit
from music_manager_runtime.config import describe_invalid
from music_manager_runtime.fs import atomic_write
from pydantic import TypeAdapter, ValidationError
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT

from beets_manager.actions.share.rules import RulesFile, ShareRule
from beets_manager.common.errors import RuleError, RulesMissingError

if TYPE_CHECKING:
    from pathlib import Path

    from tomlkit import TOMLDocument

RULES_KEY = "rule"
HEADER = (
    "Albums to share. Each [[rule]] selects albums; a rule with exclude = true"
    " removes the albums it selects."
)
_RULE = TypeAdapter[ShareRule](ShareRule)


class RuleStore:
    """The rules file: TOML that a person may edit, so edits keep its comments."""

    def __init__(self, path: Path) -> None:
        self.path: Path = path

    def load(self) -> tuple[ShareRule, ...]:
        return self._read()[1].rule

    def add(self, rule: ShareRule) -> None:
        document = self._read()[0] if self.path.exists() else _new_document()
        rules = self._rules(document)
        rules.insert(len(rules), rule.model_dump(mode="json", exclude_none=True))
        self._save(document)

    def remove(self, rule: ShareRule) -> int:
        """Remove every rule equal to ``rule`` and return how many there were."""
        document = self._read()[0]
        rules = self._rules(document)
        matching = [
            index
            for index, table in enumerate(rules.body)
            if _RULE.validate_python(table.unwrap()) == rule
        ]
        for index in reversed(matching):
            del rules[index]
        if matching:
            self._save(document)
        return len(matching)

    def _read(self) -> tuple[TOMLDocument, RulesFile]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            message = (
                f"no share rules at {self.path}; add one with"
                f" beets-manager share add {self.path.stem}"
            )
            raise RulesMissingError(message) from None
        try:
            document = tomlkit.parse(text)
        except TOMLKitError as error:
            message = f"{self.path}: {error}"
            raise RuleError(message) from None
        return document, self._validate(document)

    def _validate(self, document: TOMLDocument) -> RulesFile:
        try:
            return RulesFile.model_validate(document.unwrap())
        except ValidationError as error:
            message = describe_invalid(str(self.path), error)
            raise RuleError(message) from None

    def _rules(self, document: TOMLDocument) -> AoT:
        if RULES_KEY not in document:
            _ = document.append(RULES_KEY, tomlkit.aot())
        rules = document.item(RULES_KEY)
        if not isinstance(rules, AoT):
            message = f"{self.path}: {RULES_KEY} must be an array of tables"
            raise RuleError(message)
        return rules

    def _save(self, document: TOMLDocument) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, tomlkit.dumps(document).encode())


def _new_document() -> TOMLDocument:
    document = tomlkit.document()
    _ = document.add(tomlkit.comment(HEADER))
    return document
