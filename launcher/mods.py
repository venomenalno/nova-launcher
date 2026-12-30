"""Modpack (сборки модов) catalog metadata and .mrpack helpers.

The catalog mixes two sources:
  * a curated list of well-known Modrinth modpacks with hand-written Russian
    and English descriptions, tags and RAM estimates;
  * the live Modrinth search API for everything else (the bridge does the HTTP).

Only the manifest of an .mrpack is parsed here; downloading/installing remains
in the bridge so it can report progress through the shared ProgressReporter.
"""

from __future__ import annotations

import json
import logging
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger("nova.mods")

# Fabric publishes every loader build for each Minecraft version here.
FABRIC_LOADER_META = "https://meta.fabricmc.net/v2/versions/loader/{version}"
FABRIC_LOADER_CACHE_TTL = 6 * 3600
_fabric_loader_cache: dict[str, tuple[float, str]] = {}


PACK_TAGS: dict[str, dict[str, str]] = {
    "optimization": {"ru": "Оптимизация / слабые ПК", "en": "Optimization / low-end"},
    "adventure": {"ru": "Приключения", "en": "Adventure"},
    "magic": {"ru": "Магия", "en": "Magic"},
    "technology": {"ru": "Технологии / индустрия", "en": "Technology / industry"},
    "rpg": {"ru": "RPG и фэнтези", "en": "RPG & fantasy"},
    "vanilla": {"ru": "Ванила+", "en": "Vanilla+"},
    "horror": {"ru": "Хоррор", "en": "Horror"},
}

PACK_RAM = {
    "light": {"ru": "Лёгкая · от 2 ГБ RAM", "en": "Light · 2 GB RAM+"},
    "medium": {"ru": "Средняя · 4 ГБ RAM", "en": "Medium · 4 GB RAM"},
    "heavy": {"ru": "Тяжёлая · 6+ ГБ RAM", "en": "Heavy · 6+ GB RAM"},
    "high": {"ru": "Высокая · от 4–6 ГБ RAM", "en": "High · 4–6 GB RAM"},
}

# Ordered mapping Modrinth category -> our tag.  First match wins.
_CATEGORY_TAG = (
    ("optimization", "optimization"),
    ("lightweight", "optimization"),
    ("magic", "magic"),
    ("technology", "technology"),
    ("quests", "rpg"),
    ("adventure", "adventure"),
    ("combat", "adventure"),
    ("challenging", "horror"),
    ("kitchen-sink", "vanilla"),
)

# Filter pills in the front-end share these slugs with the Modrinth facets.
PACK_CATEGORY_FACETS = {
    "optimization": ("optimization", "lightweight"),
    "adventure": ("adventure", "combat"),
    "magic": ("magic",),
    "technology": ("technology",),
    "rpg": ("quests", "magic"),
    "vanilla": ("kitchen-sink", "adventure"),
    "horror": ("challenging", "combat"),
}


@dataclass(frozen=True)
class CuratedPack:
    slug: str
    tag: str
    ram: str
    ru: str
    en: str


# Slugs verified against the Modrinth API (2026-12).  A slug that disappears
# upstream is skipped silently, the live search still fills the gallery.
CURATED_PACKS: tuple[CuratedPack, ...] = (
    CuratedPack(
        "fabulously-optimized", "optimization", "light",
        "Эталонная оптимизационная сборка на Fabric: Sodium, Iris, Lithium и LibIPN вместо OptiFine. "
        "Стабильный FPS даже на слабом ноутбуке, шейдеры включаются в настройках видео.",
        "The reference Fabric optimization pack: Sodium, Iris, Lithium and LibIPN instead of OptiFine. "
        "Stable FPS even on a weak laptop, shaders work from the in-game video settings.",
    ),
    CuratedPack(
        "sodiumplus", "optimization", "light",
        "Лёгкий набор оптимизации и небольших улучшений: Sodium, Lithium, Krypton. "
        "Почти ванильный Minecraft, но заметно быстрее и плавнее.",
        "A light bundle of optimization and small improvements: Sodium, Lithium, Krypton. "
        "Almost vanilla Minecraft, but noticeably faster and smoother.",
    ),
    CuratedPack(
        "vanilla-perfected", "vanilla", "light",
        "Ванильный Minecraft с исправленными мелочами и оптимизацией: урожай, рецепты, интерфейс. "
        "Для тех, кто хочет чистую игру без лишних модов.",
        "Vanilla Minecraft with small fixes and optimization: farming, recipes, UI. "
        "For players who want a clean game without extra mods.",
    ),
    CuratedPack(
        "better-mc-fabric-bmc2", "adventure", "medium",
        "Большая приключенческая сборка на Fabric: новые биомы, мобы, структуры и квесты "
        "при сохранённом ванильном ощущении. Хороший выбор для игры с друзьями.",
        "A large Fabric adventure pack: new biomes, mobs, structures and quests "
        "while keeping the vanilla feel. A solid pick for playing with friends.",
    ),
    CuratedPack(
        "better-mc-forge-bmc4", "adventure", "medium",
        "Версия Better MC на Forge: больше контента и совместимость с классическими Forge-модами. "
        "Приключения, подземелья и декоративные моды без перегруза.",
        "The Forge edition of Better MC: more content and compatibility with classic Forge mods. "
        "Adventure, dungeons and decoration without the bloat.",
    ),
    CuratedPack(
        "create_plus", "technology", "medium",
        "Сборка вокруг Create: механизмы, поезда, автоматизация и аккуратная оптимизация. "
        "Идеальна для индустриальных проектов с друзьями.",
        "A Create-centred pack: contraptions, trains, automation and tidy optimization. "
        "Great for industrial projects with friends.",
    ),
    CuratedPack(
        "homestead", "technology", "medium",
        "Уютная сельская сборка: Create, Farmer's Delight и обустройство базы. "
        "Стройте фермы, готовьте еду и развивайте поселение без спешки.",
        "A cozy homestead pack: Create, Farmer's Delight and base building. "
        "Build farms, cook food and grow a settlement at your own pace.",
    ),
    CuratedPack(
        "prominence-2-fabric", "rpg", "heavy",
        "Крупная RPG-сборка с сюжетом, квестами, боссами и собственной картой мира. "
        "Требует больше памяти: выделите от 6 ГБ и играйте с друзьями.",
        "A big RPG pack with a story, quests, bosses and its own world map. "
        "Needs more memory: allocate 6+ GB and bring friends.",
    ),
    CuratedPack(
        "elysium-days", "rpg", "heavy",
        "Фэнтези-приключение с магией, новыми измерениями и исследованием мира. "
        "Много контента на десятки часов, лучше играть на 6+ ГБ RAM.",
        "A fantasy adventure with magic, new dimensions and world exploration. "
        "Dozens of hours of content; 6+ GB RAM recommended.",
    ),
    CuratedPack(
        "cobblemon-fabric", "adventure", "medium",
        "Официальная сборка Cobblemon: ловите покемонов, сражайтесь и исследуйте мир. "
        "Отлично подходит для совместного прохождения компанией.",
        "The official Cobblemon pack: catch Pokémon, battle and explore. "
        "A great fit for a co-op playthrough with friends.",
    ),
    CuratedPack(
        "the-pixelmon-modpack", "adventure", "medium",
        "Pixelmon на Forge/NeoForge: классический опыт покемонов в Minecraft с оптимизацией. "
        "Стабильная сборка для серверов и одиночной игры.",
        "Pixelmon on Forge/NeoForge: the classic Pokémon experience in Minecraft, optimized. "
        "A stable pack for servers and single player.",
    ),
    CuratedPack(
        "rl-craft", "adventure", "medium", "Rising Legends: приключения, боссы и прокачка в духе RLCraft, но дружелюбнее к новичкам.",
        "Rising Legends: RLCraft-style adventure, bosses and progression that is friendlier to newcomers.",
    ),
    CuratedPack(
        "fearnightfall", "horror", "heavy",
        "Хоррор-сборка: тёмные измерения, паранойя и монстры, которых лучше не встречать ночью. "
        "Выделите 6 ГБ RAM и играйте со звуком.",
        "A horror pack: dark dimensions, paranoia and monsters you would rather not meet at night. "
        "Allocate 6 GB RAM and play with sound on.",
    ),
    CuratedPack(
        "distant-horizons-iris-shaders", "optimization", "medium",
        "Distant Horizons плюс Iris: далёкие горы на горизонте и красивые шейдеры. "
        "Требует видеокарту посерьёзнее, зато картинка как в трейлерах.",
        "Distant Horizons plus Iris: far-away mountains on the horizon and beautiful shaders. "
        "Wants a decent GPU, but looks like a trailer.",
    ),
)

CURATED_BY_SLUG = {pack.slug: pack for pack in CURATED_PACKS}

_RAM_BY_TAG = {
    "optimization": "light",
    "vanilla": "light",
    "adventure": "medium",
    "magic": "medium",
    "technology": "medium",
    "rpg": "heavy",
    "horror": "heavy",
}

LOADER_KEYS = {
    "fabric-loader": "fabric",
    "quilt-loader": "quilt",
    "forge": "forge",
    "neoforge": "neoforge",
}
SUPPORTED_PACK_LOADERS = ("fabric", "forge", "neoforge", "quilt")


def tag_for_categories(categories: list[str]) -> str:
    lowered = {str(item).lower() for item in categories or []}
    for slug, tag in _CATEGORY_TAG:
        if slug in lowered:
            return tag
    return "vanilla"


def ram_for_tag(tag: str) -> str:
    return _RAM_BY_TAG.get(tag, "medium")


def tag_label(tag: str, language: str = "ru") -> str:
    info = PACK_TAGS.get(tag) or PACK_TAGS["vanilla"]
    return info.get(language) or info["ru"]


def ram_label(level: str, language: str = "ru") -> str:
    info = PACK_RAM.get(level) or PACK_RAM["medium"]
    return info.get(language) or info["ru"]


def card_meta(project: dict[str, Any]) -> dict[str, Any]:
    """Tag/RAM/description for a live Modrinth modpack project."""
    slug = str(project.get("slug") or "")
    curated = CURATED_BY_SLUG.get(slug)
    categories = [str(item) for item in project.get("categories") or []]
    tag = curated.tag if curated else tag_for_categories(categories)
    ram = curated.ram if curated else ram_for_tag(tag)
    description = str(project.get("description") or "")
    return {
        "tag": tag,
        "tag_ru": tag_label(tag, "ru"),
        "tag_en": tag_label(tag, "en"),
        "ram": ram,
        "ram_ru": ram_label(ram, "ru"),
        "ram_en": ram_label(ram, "en"),
        "description_ru": curated.ru if curated else "",
        "description_en": curated.en if curated else "",
        "description_source": description,
        "curated": bool(curated),
    }


def read_mrpack_index(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        try:
            raw = archive.read("modrinth.index.json")
        except KeyError as exc:
            raise ValueError("В файле .mrpack нет modrinth.index.json.") from exc
    try:
        index = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise ValueError("Повреждённый modrinth.index.json в .mrpack.") from exc
    if not isinstance(index, dict) or not isinstance(index.get("dependencies"), dict):
        raise ValueError("Неизвестный формат .mrpack: нет dependencies.")
    return index


def loader_from_dependencies(dependencies: dict[str, Any]) -> tuple[str, str, str]:
    """Returns (loader, loader_version, minecraft_version)."""
    mc_version = str(dependencies.get("minecraft") or "").strip()
    for key, loader in LOADER_KEYS.items():
        value = dependencies.get(key)
        if value:
            return loader, str(value).strip(), mc_version
    return "vanilla", "", mc_version


def safe_member_path(name: str) -> str | None:
    """Normalize a zip entry / manifest path, rejecting traversal."""
    value = str(name or "").replace("\\", "/").strip("/")
    if not value or value.startswith("/") or ":" in value.split("/", 1)[0]:
        return None
    parts = [part for part in value.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return None
    return "/".join(parts) if parts else None


def pack_files(index: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for item in index.get("files") or []:
        if not isinstance(item, dict):
            continue
        path = safe_member_path(str(item.get("path") or ""))
        urls = [str(url) for url in item.get("downloads") or [] if str(url).startswith("https://")]
        if not path or not urls:
            continue
        env = item.get("env") if isinstance(item.get("env"), dict) else {}
        if str(env.get("client") or "required") == "unsupported":
            continue
        result.append({"path": path, "url": urls[0], "env": str(env.get("client") or "required")})
    return result


# --------------------------------------------------------------- fabric meta

def version_tuple(value: str) -> tuple[int, ...]:
    """Comparable version key: "0.16.14" -> (0, 16, 14)."""
    parts: list[int] = []
    for chunk in str(value or "").replace("-", ".").replace("+", ".").split("."):
        if not chunk.isdigit():
            break
        parts.append(int(chunk))
    return tuple(parts)


def latest_stable_fabric_loader(mc_version: str, force: bool = False) -> str:
    """Newest stable Fabric loader build published for a Minecraft version.

    Fabric keeps shipping loader builds after a Minecraft release, so a build
    created months ago pins an old loader that newer mods refuse.  An empty
    string means "unknown" (offline) and callers keep whatever they had.
    """
    version = str(mc_version or "").strip()
    if not version:
        return ""
    cached = _fabric_loader_cache.get(version)
    now = time.time()
    if cached and not force and now - cached[0] < FABRIC_LOADER_CACHE_TTL:
        return cached[1]
    best = ""
    try:
        response = requests.get(
            FABRIC_LOADER_META.format(version=version),
            timeout=10,
            headers={"User-Agent": "NovaLauncher"},
        )
        if response.status_code == 200:
            for entry in response.json() or []:
                loader = entry.get("loader") if isinstance(entry, dict) else None
                if not isinstance(loader, dict) or not loader.get("stable"):
                    continue
                candidate = str(loader.get("version") or "").strip()
                if candidate and (not best or version_tuple(candidate) > version_tuple(best)):
                    best = candidate
    except (requests.RequestException, ValueError) as exc:
        logger.debug("Не удалось получить список Fabric Loader для %s: %s", version, exc)
    if best:
        _fabric_loader_cache[version] = (now, best)
        return best
    return cached[1] if cached else ""


def fabric_loader_outdated(installed: str, latest: str) -> bool:
    """True when the installed loader is older than the newest stable build."""
    if not latest:
        return False
    if not installed:
        return True
    return version_tuple(latest) > version_tuple(installed)
