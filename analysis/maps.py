"""Map names and icons for the pages (FACEIT gives `de_dust2`).

The icons are Valve's own map images, taken from the community repo MurkyYT/cs2-map-icons and loaded
by the browser from there (not stored in this project: they are Valve's property). A map the repo
has no icon for simply shows no icon.
"""

from __future__ import annotations

ICON_BASE_URL = "https://raw.githubusercontent.com/MurkyYT/cs2-map-icons/main/images"
KNOWN_ICONS = frozenset(
    {
        "cs_agency", "cs_alpine", "cs_italy", "cs_office", "cs_shelter",
        "de_ancient", "de_anubis", "de_assembly", "de_basalt", "de_boulder", "de_brewery",
        "de_cache", "de_canals", "de_cbble", "de_debris", "de_dogtown", "de_dust", "de_dust2",
        "de_edin", "de_eldorado", "de_fachwerk", "de_golden", "de_grail", "de_inferno", "de_jura",
        "de_lake", "de_memento", "de_mills", "de_mirage", "de_nuke", "de_overpass", "de_palacio",
        "de_palais", "de_poseidon", "de_rooftop", "de_sanctum", "de_stronghold", "de_sugarcane",
        "de_thera", "de_train", "de_transit", "de_vertigo", "de_warden", "de_whistle",
    }
)  # fmt: skip


def map_name(raw: str) -> str:
    """ "de_dust2" -> "Dust2"."""
    return raw.removeprefix("de_").removeprefix("cs_").replace("_", " ").title()


def map_icon_url(raw: str) -> str | None:
    """Address of the map's icon, None for a map without one."""
    return f"{ICON_BASE_URL}/{raw}.png" if raw in KNOWN_ICONS else None
