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
    assert list(THEMES) == ["Hot pink", "Midnight", "Ember"]
    assert THEMES["Hot pink"].brand == "#ff4fa8"


def test_a_new_block_is_a_new_theme(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD + GOOD.replace('"A"', '"B"'), encoding="utf-8")
    assert list(load_themes(file)) == ["A", "B"]


def test_a_missing_color_is_an_error(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD.replace('brand_2 = "#00000a"\n', ""), encoding="utf-8")
    with pytest.raises(ValueError, match="needs exactly these colors"):
        load_themes(file)


def test_a_bad_color_is_an_error(tmp_path: Path) -> None:
    file = tmp_path / "themes.toml"
    file.write_text(GOOD.replace("#000008", "pink"), encoding="utf-8")
    with pytest.raises(ValueError, match="not a #rrggbb color"):
        load_themes(file)
