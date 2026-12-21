from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from beets import config, plugins
from beets.library import Item
from beets.library.models import DefaultTemplateFunctions
from beets.library.queries import parse_query_string
from beets.util.functemplate import Call, Expression, Symbol, Template
from beets.util.pathformats import PF_KEY_DEFAULT, get_path_formats

from beets_manager.core.library.backend import PathSegment

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

    from beets.library import Library

SEPARATOR = "/"


@dataclass(frozen=True, slots=True)
class TemplateSegment:
    """One segment of a path format: its source and the names it refers to.

    A segment is not analysable when one of its function calls contains a
    separator, since such a function can emit one.
    """

    source: str
    fields: frozenset[str]
    functions: frozenset[str]
    analysable: bool


@dataclass(slots=True)
class _Segment:
    source: str = ""
    fields: set[str] = field(default_factory=set[str])
    functions: set[str] = field(default_factory=set[str])
    analysable: bool = True

    def frozen(self) -> TemplateSegment:
        return TemplateSegment(
            self.source,
            frozenset(self.fields),
            frozenset(self.functions),
            self.analysable,
        )


def template_segments(template: str) -> tuple[TemplateSegment, ...]:
    """Return the segments of ``template`` as beets' template parser reads it.

    Field values cannot emit a separator: beets replaces separators in the values
    of a path.
    """
    segments: list[TemplateSegment] = []
    current = _Segment()
    for part in Template(template).expr.parts:
        if isinstance(part, str):
            first, *rest = part.split(SEPARATOR)
            current.source += first
            for text in rest:
                segments.append(current.frozen())
                current = _Segment(source=text)
            continue
        current.source += part.original
        fields, functions = _names(part)
        current.fields |= fields
        current.functions |= functions
        if isinstance(part, Call) and SEPARATOR in part.original:
            current.analysable = False
    segments.append(current.frozen())
    return tuple(segments)


def selected_template(item: Item, path_formats: Sequence[tuple[str, str]]) -> str:
    """Return the path format that beets selects for ``item``, as Item.destination.

    The first format whose query matches the item is selected, else the default.
    """
    for query_text, template in path_formats:
        if query_text == PF_KEY_DEFAULT:
            continue
        query, _ = parse_query_string(query_text, Item)
        if query.match(item):
            return template
    return dict(path_formats)[PF_KEY_DEFAULT]


def default_path_segments() -> tuple[PathSegment, ...]:
    """Return the segments of the configured default format, each one pending."""
    template = dict(get_path_formats(config["paths"]))[PF_KEY_DEFAULT]
    return tuple(_pending(segment) for segment in template_segments(template))


def rendered_segments(
    item: Item, library: Library, destination: Path
) -> tuple[PathSegment, ...]:
    """Return the segments of ``item``'s path format, paired with ``destination``.

    ``destination`` is the path that beets rendered, relative to the library
    folder. A segment is resolved when every field and function it names is known;
    when a segment cannot be analysed, or the rendered path has another number of
    parts than the format has segments, every segment is pending.
    """
    segments = template_segments(selected_template(item, library.path_formats))
    parts = destination.parts
    if len(parts) != len(segments) or not all(s.analysable for s in segments):
        return tuple(_pending(segment) for segment in segments)
    known = set(item.formatted(for_path=True))
    functions = set(DefaultTemplateFunctions(item, library).functions()) | set(
        plugins.template_funcs()
    )
    return tuple(
        _resolved(segment, text, known, functions)
        for segment, text in zip(segments, parts, strict=True)
    )


def _names(part: Symbol | Call) -> tuple[set[str], set[str]]:
    """Return the fields and the functions that ``part`` refers to, nested ones too."""
    if isinstance(part, Symbol):
        return {part.ident}, set()
    fields: set[str] = set()
    functions = {part.ident}
    for nested in _nested(part.args):
        found_fields, found_functions = _names(nested)
        fields |= found_fields
        functions |= found_functions
    return fields, functions


def _nested(arguments: Sequence[Expression]) -> Iterator[Symbol | Call]:
    for argument in arguments:
        for part in argument.parts:
            if not isinstance(part, str):
                yield part


def _resolved(
    segment: TemplateSegment, text: str, known: set[str], functions: set[str]
) -> PathSegment:
    missing = (segment.fields - known) | (segment.functions - functions)
    if missing:
        return PathSegment(
            segment.source, pending=True, waiting_on=tuple(sorted(missing))
        )
    return PathSegment(text, pending=False, waiting_on=())


def _pending(segment: TemplateSegment) -> PathSegment:
    names = (
        segment.fields | segment.functions if segment.analysable else frozenset[str]()
    )
    return PathSegment(segment.source, pending=True, waiting_on=tuple(sorted(names)))
