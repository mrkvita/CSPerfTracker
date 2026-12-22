from pathlib import Path

import pytest

from core.theme import THEMES, load_themes

GOOD = """["A"]
bg = "#000000"
sidebar = "#000001"
surface = "#000002"
surface_hover = "#000003"
panel = "#000004"
border = "#000005"
border_hover = "#000006"
muted = "#000007"
brand = "#000008"
brand_hover = "#000009"
brand_2 = "#00000a"
"""


def test_shipped_themes_load_in_file_order() -> None:
    assert list(THEMES)[:3] == ["Hot pink", "Midnight", "Ember"]
    assert {"Gruvbox", "Pastel dark", "Pastel light"} <= set(THEMES)
    assert THEMES["Pastel light"].mode == "light"
    assert THEMES["Hot pink"].mode == "dark"  # the default
    assert THEMES["Hot pink"].brand == "#ff4fa8"


def test_a_new_block_is_a_new_theme(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD + GOOD.replace('"A"', '"B"'), encoding="utf-8")
    assert list(load_themes(file)) == ["A", "B"]


def test_a_missing_color_is_an_error(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD.replace('brand_2 = "#00000a"\n', ""), encoding="utf-8")
    with pytest.raises(ValueError, match="needs"):
        load_themes(file)


def test_a_bad_color_is_an_error(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD.replace("#000008", "pink"), encoding="utf-8")
    with pytest.raises(ValueError, match="not a #rrggbb color"):
        load_themes(file)


def test_an_unknown_key_or_mode_is_an_error(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD + 'color = "#000000"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="needs"):
        load_themes(file)
    file.write_text(GOOD + 'mode = "dim"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="mode must be"):
        load_themes(file)


def test_optional_colors_default_to_the_dark_ones(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD + 'mode = "light"\ntext = "#111111"\n', encoding="utf-8")
    theme = load_themes(file)["A"]
    assert theme.mode == "light"
    assert theme.text == "#111111"
    assert theme.good == "#3ecf8e"
