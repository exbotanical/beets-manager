from beets_manager.interfaces.web.appearance.stylesheet import theme_css
from beets_manager.interfaces.web.appearance.theme import Theme

STYLE = {"font_sans": "'Inter', sans-serif", "radius_1": "7px"}
ROOT = """:root {
    --font-sans: 'Inter', sans-serif;
    --radius-1: 7px;
}"""


def test_each_appearance_gets_its_colours_and_the_style_applies_in_both() -> None:
    theme = Theme(
        "dracula",
        "Dracula",
        {"light": {"bg": "#f8f8f2"}, "dark": {"bg": "#282a36", "surface_2": "#44475a"}},
        STYLE,
    )
    assert theme_css(theme) == (
        f"""{ROOT}

:root[data-appearance='light'] {{
    color-scheme: light;
    --bg: #f8f8f2;
}}

:root[data-appearance='dark'] {{
    color-scheme: dark;
    --bg: #282a36;
    --surface-2: #44475a;
}}
"""
    )


def test_the_one_appearance_of_a_theme_applies_in_both() -> None:
    theme = Theme("dracula", "Dracula", {"dark": {"bg": "#282a36"}}, STYLE)
    assert theme_css(theme) == (
        f"""{ROOT}

:root[data-appearance='light'], :root[data-appearance='dark'] {{
    color-scheme: dark;
    --bg: #282a36;
}}
"""
    )
