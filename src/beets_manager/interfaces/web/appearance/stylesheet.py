from typing import TYPE_CHECKING

from beets_manager.interfaces.web.appearance.theme import APPEARANCES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.interfaces.web.appearance.theme import Theme, ThemeAppearance


def theme_css(theme: Theme) -> str:
    """Return ``theme`` as CSS custom properties of the root element.

    The [style] values apply in every appearance, and each appearance's colours
    where data-appearance names it; a theme of one appearance applies it in both.
    """
    rules = [
        _rule(":root", _properties(theme.style)),
        *(
            _rule(selector, {"color-scheme": appearance, **_properties(colours)})
            for selector, appearance, colours in _scopes(theme)
        ),
    ]
    return "\n\n".join(rules) + "\n"


def _scopes(theme: Theme) -> list[tuple[str, ThemeAppearance, Mapping[str, str]]]:
    """Return the selector, the appearance, and the colours of each rule of colours."""
    if len(theme.colours) == 1:
        [(appearance, colours)] = theme.colours.items()
        both = ", ".join(_selector(each) for each in APPEARANCES)
        return [(both, appearance, colours)]
    return [(_selector(a), a, colours) for a, colours in theme.colours.items()]


def _selector(appearance: ThemeAppearance) -> str:
    return f":root[data-appearance='{appearance}']"


def _properties(values: Mapping[str, str]) -> dict[str, str]:
    return {f"--{key.replace('_', '-')}": value for key, value in values.items()}


def _rule(selector: str, declarations: Mapping[str, str]) -> str:
    body = "".join(f"    {name}: {value};\n" for name, value in declarations.items())
    return f"{selector} {{\n{body}}}"
