from analysis.maps import map_icon_url, map_name


def test_map_name_drops_the_prefix() -> None:
    assert map_name("de_dust2") == "Dust2"
    assert map_name("cs_office") == "Office"
    assert map_name("de_some_map") == "Some Map"


def test_icon_url_only_for_maps_that_have_one() -> None:
    assert map_icon_url("de_mirage") == (
        "https://raw.githubusercontent.com/MurkyYT/cs2-map-icons/main/images/de_mirage.png"
    )
    assert map_icon_url("de_unknown") is None
