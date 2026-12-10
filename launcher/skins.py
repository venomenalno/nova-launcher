from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import shutil
import threading
import time
import urllib.request
import urllib.error
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests
from PIL import Image

from .config import APP_VERSION, EXE_DIR, Config, offline_uuid, resource_path, validate_nickname
from .rsa_keys import RsaKey, load_or_create_key


logger = logging.getLogger("nova.skins")

SKINS_CACHE_DIR = EXE_DIR / "skins_cache"
SKINS_LOCAL_FILE = EXE_DIR / "skins_local.json"
YGGDRASIL_KEY_FILE = EXE_DIR / "tools" / "yggdrasil_key.pem"
AUTHLIB_VERSION = "1.2.5"
_AUTHLIB_RELEASE = (
    "https://github.com/yushijinhun/authlib-injector/releases/download/"
    f"v{AUTHLIB_VERSION}/authlib-injector-{AUTHLIB_VERSION}.jar"
)
AUTHLIB_URLS = (
    _AUTHLIB_RELEASE,
    "https://ghfast.top/" + _AUTHLIB_RELEASE,
    "https://gh-proxy.com/" + _AUTHLIB_RELEASE,
)
AUTHLIB_JAR = EXE_DIR / "tools" / "authlib-injector.jar"
USER_AGENT = "NOVA-Launcher/1.0 (Minecraft skins)"


@dataclass
class Skin:
    id: str
    name: str
    nickname: str = ""
    model: str = "classic"
    png: bytes = b""
    source: str = "catalog"
    tags: tuple[str, ...] = ()
    legacy: bool = False

    @property
    def base64(self) -> str:
        return base64.b64encode(self.png).decode("ascii")

    def image(self) -> Image.Image:
        return Image.open(io.BytesIO(self.png)).convert("RGBA")


@dataclass(frozen=True)
class CatalogEntry:
    nickname: str
    tags: tuple[str, ...]


def _entry(nickname: str, *tags: str) -> CatalogEntry:
    return CatalogEntry(nickname=nickname, tags=tuple(dict.fromkeys(tags)))


# ---------------------------------------------------------------------------
# Curated catalog of real Minecraft skins.
#
# Only nicknames are stored here.  Textures are downloaded on demand (24 cards
# per page) and cached in skins_cache, so opening the page never downloads the
# whole catalog at once.  A skin may belong to several categories.
# ---------------------------------------------------------------------------

CATALOG: tuple[CatalogEntry, ...] = (
    # The first page is a deliberate mix of iconic skins from every category.
    _entry("Technoblade", "popular", "knight", "male", "3d"),
    _entry("CaptainSparklez", "popular", "knight", "male", "3d"),
    _entry("Notch", "popular", "classic", "male"),
    _entry("jeb_", "popular", "classic", "male"),
    _entry("Grian", "popular", "male", "3d"),
    _entry("MumboJumbo", "popular", "male", "3d"),
    _entry("Aphmau", "popular", "female", "3d"),
    _entry("LaurenzSide", "popular", "female", "3d"),
    _entry("MrBeast", "popular", "male", "3d"),
    _entry("PewDiePie", "popular", "male", "3d"),
    _entry("Ninja", "popular", "male", "3d"),
    _entry("TommyInnit", "popular", "male", "3d"),
    _entry("Ranboo", "popular", "assassin", "male", "3d"),
    _entry("Philza", "popular", "knight", "male", "3d"),
    _entry("Quackity", "popular", "assassin", "male", "3d"),
    _entry("GeorgeNotFound", "popular", "assassin", "male", "3d"),
    _entry("Sapnap", "popular", "assassin", "male", "3d"),
    _entry("WilburSoot", "popular", "dark", "male", "3d"),
    _entry("Jschlatt", "popular", "dark", "male", "3d"),
    _entry("Skeppy", "popular", "dark", "male", "3d"),
    _entry("BadBoyHalo", "popular", "dark", "male", "3d"),
    _entry("Nihachu", "popular", "female", "3d"),
    _entry("Fundy", "popular", "assassin", "dark", "male", "3d"),
    _entry("LDShadowLady", "popular", "female", "3d"),
    _entry("DanTDM", "popular", "male", "3d"),
    _entry("SkyDoesMinecraft", "popular", "classic", "male"),
    _entry("Stampylonghead", "popular", "classic", "male"),
    _entry("iHasCupquake", "popular", "female", "3d"),
    _entry("Vikkstar123", "popular", "male", "3d"),
    _entry("LazarBeam", "popular", "male", "3d"),
    _entry("SSundee", "popular", "male", "3d"),
    _entry("Unspeakable", "popular", "male", "3d"),
    _entry("PrestonPlayz", "popular", "male", "3d"),
    _entry("Loserfruit", "popular", "female", "3d"),
    _entry("AliA", "popular", "male", "3d"),
    _entry("KSI", "popular", "dark", "male", "3d"),
    _entry("Punz", "popular", "assassin", "male", "3d"),
    _entry("Purpled", "popular", "assassin", "male", "3d"),
    _entry("KarlJacobs", "popular", "male", "3d"),
    _entry("Tubbo", "popular", "male", "3d"),
    _entry("Eret", "popular", "dark", "assassin", "male", "3d"),
    _entry("HBomb94", "assassin", "male", "3d"),
    _entry("TheOrionSound", "dark", "assassin", "male", "3d"),
    _entry("5up", "assassin", "male", "3d"),
    _entry("a6d", "dark", "assassin", "male", "3d"),
    _entry("Wisp", "dark", "assassin", "male", "3d"),
    _entry("Slimecicle", "dark", "male", "3d"),
    _entry("Antfrost", "dark", "male", "3d"),
    _entry("Awesamdude", "male", "3d"),
    _entry("Ponk", "male", "3d"),
    _entry("FoolishGamers", "male", "3d"),
    _entry("JackManifoldTV", "male", "3d"),
    _entry("Hannahxxrose", "female", "3d"),
    _entry("CaptainPuffy", "female", "3d"),
    _entry("Minx", "female", "dark", "3d"),
    _entry("Smajor1995", "male", "3d"),
    _entry("Shubble", "female", "3d"),
    _entry("Seapeekay", "male", "3d"),
    _entry("SolidarityGaming", "male", "3d"),
    _entry("Smallishbeans", "male", "3d"),
    _entry("fWhip", "male", "3d"),
    _entry("MythicalSausage", "male", "3d"),
    _entry("Yammy", "female", "3d"),
    _entry("StacyPlays", "female", "3d"),
    _entry("JoeyGraceffa", "male", "3d"),
    _entry("OMGChad", "male", "3d"),
    _entry("Mogswamp", "male", "3d"),
    _entry("Wattles", "male", "3d"),
    _entry("Pixlriffs", "male", "3d"),
    _entry("W2S", "male", "3d"),
    _entry("TapL", "male", "3d"),
    _entry("Muselk", "male", "3d"),
    _entry("Crainer", "male", "3d"),
    _entry("JeromeASF", "male", "3d"),
    _entry("HuskyMudkipz", "male", "3d"),
    _entry("BajanCanadian", "male", "3d"),
    _entry("Woofless", "male", "3d"),
    _entry("Nooch", "male", "3d"),
    _entry("Dfield", "male", "3d"),
    # Hermitcraft / Mindcrack / classic YouTube.
    _entry("Keralis", "male", "3d"),
    _entry("Xisuma", "knight", "male", "3d"),
    _entry("Iskall85", "male", "3d"),
    _entry("Rendog", "knight", "male", "3d"),
    _entry("TangoTek", "male", "3d"),
    _entry("ImpulseSV", "male", "3d"),
    _entry("ZombieCleo", "female", "dark", "3d"),
    _entry("JoeHills", "male", "3d"),
    _entry("StressMonster101", "female", "3d"),
    _entry("FalseSymmetry", "female", "3d"),
    _entry("GeminiTay", "female", "3d"),
    _entry("PearlescentMoon", "female", "3d"),
    _entry("Cubfan135", "male", "3d"),
    _entry("Welsknight", "knight", "dark", "male", "3d"),
    _entry("xBCrafted", "male", "3d"),
    _entry("iJevin", "male", "3d"),
    _entry("Zedaph", "male", "3d"),
    _entry("GoodTimeWithScar", "male", "3d"),
    _entry("TFC", "classic", "male"),
    _entry("BdoubleO100", "classic", "male"),
    _entry("Etho", "classic", "male"),
    _entry("VintageBeef", "knight", "classic", "male"),
    _entry("Docm77", "knight", "classic", "male"),
    _entry("GenerikB", "knight", "classic", "male"),
    _entry("SethBling", "knight", "classic", "male"),
    _entry("Guude", "classic", "male"),
    _entry("PauseUnpause", "knight", "classic", "male"),
    _entry("Zisteau", "knight", "classic", "male"),
    _entry("KurtJMac", "classic", "male"),
    _entry("Millbee", "classic", "male"),
    _entry("Pyropuncher", "classic", "male"),
    _entry("Avidya", "classic", "male"),
    _entry("Arkas", "classic", "male"),
    _entry("PaulSoaresJr", "classic", "male"),
    _entry("Yogscast", "classic", "male"),
    _entry("Lewis", "classic", "male"),
    _entry("Sips", "classic", "male"),
    _entry("Martyn", "classic", "male"),
    _entry("Hannah", "classic", "female"),
    _entry("Netty", "classic", "female"),
    _entry("Zoey", "classic", "female"),
    _entry("Rythian", "classic", "male"),
    _entry("Nilesy", "classic", "male"),
    _entry("Lomadia", "classic", "female"),
    _entry("Dinnerbone", "popular", "classic", "male"),
    _entry("Grumm", "classic", "male"),
    _entry("Marc_IRL", "classic", "male"),
    _entry("Searge", "classic", "male"),
    _entry("MinecraftChick", "classic", "female"),
)

# 64x32 sources confirmed while building the catalog.  Tags are corrected for
# every entry so "Классика / 2D" only shows real legacy textures, while all
# modern 64x64 skins land in "3D-слои".
LEGACY_CATALOG_NICKS = frozenset({
    "notch", "jeb_", "mrbeast", "jschlatt", "badboyhalo", "vikkstar123",
    "prestonplayz", "alia", "theorionsound", "antfrost", "awesamdude",
    "jackmanifoldtv", "w2s", "muselk", "huskymudkipz", "keralis", "tangotek",
    "tfc", "sethbling", "pyropuncher", "yogscast", "sips", "rythian",
    "nilesy", "lomadia", "marc_irl", "minecraftchick",
})


def kind_tags(tags: tuple[str, ...], legacy: bool, nickname: str = "") -> tuple[str, ...]:
    """Return tags with exactly one skin-format tag: classic or 3d."""
    base = [tag for tag in tags if tag not in ("classic", "3d")]
    result = tuple([*base, "classic" if legacy else "3d"])
    return derive_tags(nickname, result) if nickname else result


# Nicknames of the original curated catalog (before skins_extra.install()
# appends more entries) — every one of them is a real content creator.
_BASE_CATALOG_NICKS = frozenset(entry.nickname.lower() for entry in CATALOG)

# Real players from the extended catalog (skins_extra._RAW).
_EXTRA_PLAYER_NICKS = frozenset({
    "dream", "dreamwastaken", "tubbo_", "ph1lza", "connoreatspants",
    "callahan", "cryaotic", "iballisticsquid", "thejims", "thnxcya",
    "sl1pg8r", "ludwig", "mythpat", "lachlan", "fruitberries", "krtzyy",
    "sylvee", "illumina", "jojosolos", "snifferish", "ryguyrocky",
    "aimsey", "shadoune666", "gamerboy80", "sb737", "michaelmcchill",
    "ethoslab", "tinfoilchef", "biffa2001", "hypnotizd", "thatmumbo",
    "skizzleman", "bluemonkeymc", "hypixel", "rezzus", "plancke",
    "slicedlime", "c418", "kingbdogz", "xlson", "evilseph", "tahg",
    "nathan_adams", "herobrine", "dinnerbone", "grumm", "searge",
    "marc_irl", "minecraftchick", "steve", "alex", "mojang", "jeb",
    "notch_", "jeb_", "steve_", "alex_",
})

# Explicit PvP-focused players beyond knight/assassin-tagged entries.
_PVP_NICKS = frozenset({
    "vikkstar123", "tapl", "fruitberries", "illumina", "shadoune666",
    "sb737", "gamerboy80", "wisp", "purpled", "punz", "sapnap",
    "technoblade", "tommyinnit", "lachlan", "prestonplayz", "unspeakable",
})

# Anime / game characters (players with matching personas too: Etho = Kakashi).
_ANIME_NICKS = frozenset({
    "naruto", "sasuke", "itachi", "kakashi", "goku", "vegeta", "gohan",
    "luffy", "zoro", "sanji", "ichigo", "aizen", "levi", "eren",
    "mikasa", "asuna", "kirito", "natsu", "gojo", "sukuna", "tanjiro",
    "zenitsu", "nezuko", "hinata", "sakura", "zero_two", "rem",
    "emilia", "megumin", "etho",
    "batman", "superman", "spiderman", "ironman", "deadpool", "joker",
    "hulk", "thor", "loki", "odin", "zeus", "hades", "poseidon",
    "anubis", "thanos", "wolverine", "venom", "flash", "aquaman",
    "robin", "nightwing", "daredevil", "punisher", "blackwidow",
    "catwoman", "harley", "wonderwoman", "supergirl", "batgirl", "storm",
    "rogue_", "elektra", "mario", "luigi", "sonic", "link", "zelda",
    "kratos", "geralt", "ciri", "yennefer", "gandalf", "frodo",
    "aragorn", "legolas", "gimli", "sauron", "yoda", "vader",
    "darthvader", "skywalker", "obiwan", "han_solo", "leia",
    "mandalorian", "boba_fett", "pikachu", "samus", "cloud", "sephiroth",
    "tifa", "lara_croft", "aloy", "joel", "ellie", "master_chief",
    "cortana", "arthas", "illidan", "thrall", "jaina", "sylvanas",
    "leroy", "gordon_freeman", "chell", "dovahkiin", "neo", "trinity",
    "morpheus", "terminator", "predator", "robot", "android", "cyborg",
    "alien", "ninja", "ninja_", "shinobi", "ronin", "kunoichi",
    "samurai", "elf",
})

# Mobs and fantasy creatures (including players with mob-like personas).
_MOB_NICKS = frozenset({
    "creeper", "enderman", "zombie", "skeleton", "pigman", "wither",
    "blaze", "ghast", "slime", "witch", "villager", "golem", "herobrine",
    "vampire", "demon", "wraith", "necromancer", "warlock", "lich",
    "undead", "zombie_", "hellhound", "darkness", "nightmare", "abyss",
    "void", "chaos", "doom", "doomguy", "diablo", "lucifer", "satan",
    "grim", "reaper", "reaper_", "shade", "spectre", "banshee",
    "succubus", "hex", "raven", "fox", "wolf", "panda", "tiger",
    "lion", "bear", "eagle", "dragon", "phoenix", "shark", "frog",
    "cat", "dog", "bunny", "bee", "penguin", "owl", "raven_",
    "snake", "spider",
    # Players with mob/fantasy personas from the curated catalog.
    "ranboo", "slimecicle", "zombiecleo", "antfrost", "fundy",
    "foolishgamers", "ijevin", "eret", "philza", "goodtimewithscar",
    "docm77", "welsknight", "badboyhalo", "theorionsound", "awesamdude",
})


def derive_tags(nickname: str, tags: tuple[str, ...]) -> tuple[str, ...]:
    """Augment raw tags with the new navigation categories (youtube/pvp/anime/mob)."""
    nick = (nickname or "").lower()
    result = list(tags)
    if nick in _BASE_CATALOG_NICKS or nick in _EXTRA_PLAYER_NICKS:
        result.append("youtube")
    if "knight" in tags or "assassin" in tags or nick in _PVP_NICKS:
        result.append("pvp")
    if nick in _ANIME_NICKS:
        result.append("anime")
    if nick in _MOB_NICKS:
        result.append("mob")
    return tuple(dict.fromkeys(result))


CATALOG = tuple(
    CatalogEntry(
        nickname=entry.nickname,
        tags=kind_tags(entry.tags, entry.nickname.lower() in LEGACY_CATALOG_NICKS, entry.nickname),
    )
    for entry in CATALOG
)

CATALOG_BY_NICK = {entry.nickname.lower(): entry for entry in CATALOG}

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "popular": ("популяр", "popular", "топ", "top", "best"),
    "youtube": ("ютуб", "youtube", "стрим", "stream", "блогер", "тубер"),
    "pvp": ("pvp", "трайхард", "tryhard", "арена", "battl"),
    "anime": ("аниме", "anime", "игров", "game", "манга", "manga"),
    "mob": ("моб", "mob", "фэнтези", "fantasy", "монстр", "monster"),
    "male": ("муж", "male", "парн", "boy", "мальчик"),
    "female": ("дев", "жен", "female", "girl", "девочк"),
    "knight": ("рыцар", "knight", "рыц", "paladin", "паладин"),
    "assassin": ("ассасин", "assassin", "убийц", "ninja", "ниндзя", "hood"),
    "dark": ("неф", "мрач", "тёмн", "темн", "dark", "evil", "демон", "demon"),
    "3d": ("3d", "слои", "volume", "объём", "объем"),
    "classic": ("классик", "classic", "2d", "старый", "old", "ретро"),
}


def skin_id_for_nick(nickname: str) -> str:
    return f"nick_{nickname.lower()}"


def is_catalog_nick(nickname: str) -> bool:
    name = (nickname or "").strip()
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", name))


def catalog_entry_for(nickname: str) -> CatalogEntry | None:
    return CATALOG_BY_NICK.get((nickname or "").lower())


def search_catalog(query: str) -> list[CatalogEntry]:
    query = (query or "").strip().lower()
    if not query:
        return list(CATALOG)
    result: list[CatalogEntry] = []
    for entry in CATALOG:
        haystack = [entry.nickname.lower(), *entry.tags]
        for tag in entry.tags:
            haystack.extend(CATEGORY_KEYWORDS.get(tag, ()))
        if any(query in value for value in haystack):
            result.append(entry)
    return result


# ---------------------------------------------------------------------------
# Texture helpers + lazy remote lookup.
# ---------------------------------------------------------------------------

def normalize_skin_png(png: bytes) -> tuple[bytes, bool]:
    """Return a modern 64x64 PNG and whether the source was a legacy 64x32."""
    try:
        source = Image.open(io.BytesIO(png))
        source.load()
        source = source.convert("RGBA")
    except Exception as exc:
        raise ValueError("Это не похоже на PNG-скин Minecraft.") from exc

    if source.size == (64, 32):
        modern = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        modern.paste(source, (0, 0))
        # Legacy skins have no hat layer.  Some providers fill that area with
        # opaque black; clearing it prevents a black "mask" in previews.
        modern.paste((0, 0, 0, 0), (32, 0, 64, 16))
        # Mirror the right leg/arm into the modern left limb slots.
        right_leg = source.crop((0, 16, 16, 32))
        right_arm = source.crop((40, 16, 56, 32))
        modern.paste(right_leg.transpose(Image.FLIP_LEFT_RIGHT), (16, 48))
        modern.paste(right_arm.transpose(Image.FLIP_LEFT_RIGHT), (32, 48))
        out = io.BytesIO()
        modern.save(out, format="PNG")
        return out.getvalue(), True

    if source.size != (64, 64):
        raise ValueError("Скин должен быть PNG 64×64 (или 64×32).")
    return png, False


def detect_model(png: bytes) -> str:
    try:
        img = Image.open(io.BytesIO(png)).convert("RGBA")
    except Exception:
        return "classic"
    if img.height < 64:
        return "classic"
    px = img.load()
    probes = [(54, 20), (55, 20), (54, 31), (55, 31), (46, 52), (47, 52), (30, 52), (31, 52)]
    transparent = 0
    for x, y in probes:
        if x < img.width and y < img.height and px[x, y][3] == 0:
            transparent += 1
    return "slim" if transparent >= 2 else "classic"


def _download(url: str, timeout=(5, 16)) -> bytes:
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    response.raise_for_status()
    data = response.content
    if not data or data[:2] != b"\x89P":
        raise ValueError("not a png")
    return data


def _cache_paths(nickname: str) -> tuple[Path, Path]:
    key = nickname.lower()
    return SKINS_CACHE_DIR / f"nick_{key}.png", SKINS_CACHE_DIR / f"nick_{key}.json"


def _read_cached(nickname: str) -> Skin | None:
    png_path, meta_path = _cache_paths(nickname)
    if not png_path.is_file():
        return None
    try:
        raw = png_path.read_bytes()
        png, normalized_legacy = normalize_skin_png(raw)
        if png != raw:
            png_path.write_bytes(png)
        metadata: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                loaded = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    metadata = loaded
            except Exception:
                pass
        # Cached legacy textures are already expanded to 64x64, so the
        # original format must come from the sidecar metadata.
        legacy = bool(metadata.get("legacy")) or normalized_legacy
        model = str(metadata.get("model") or "").lower()
        if legacy:
            model = "classic"
        elif model not in ("classic", "slim"):
            model = detect_model(png)
        return Skin(
            id=skin_id_for_nick(nickname),
            name=nickname,
            nickname=nickname,
            model=model,
            png=png,
            source="cache",
            tags=kind_tags((), legacy),
            legacy=legacy,
        )
    except Exception:
        logger.debug("Повреждён кэш скина %s", nickname, exc_info=True)
        return None


def cached_catalog_skin(entry: CatalogEntry) -> Skin:
    cached = _read_cached(entry.nickname)
    if cached:
        cached.tags = derive_tags(entry.nickname, kind_tags(entry.tags, cached.legacy))
        cached.name = entry.nickname
        cached.source = "catalog"
        return cached
    return Skin(
        id=skin_id_for_nick(entry.nickname),
        name=entry.nickname,
        nickname=entry.nickname,
        tags=kind_tags(entry.tags, entry.nickname.lower() in LEGACY_CATALOG_NICKS, entry.nickname),
    )


def store_cached_skin(skin_id: str, nickname: str, model: str, png: bytes) -> Skin | None:
    """Persist a skin texture restored from the cloud profile cache."""
    sid = (skin_id or "").strip()
    if not sid or not png:
        return None
    try:
        png, legacy = normalize_skin_png(png)
    except ValueError:
        return None
    actual = "classic" if legacy else ("slim" if (model or "").lower() == "slim" else detect_model(png))
    try:
        SKINS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        if sid.lower().startswith("local_"):
            digest = sid[6:]
            if digest:
                (SKINS_CACHE_DIR / f"upload_{digest}.png").write_bytes(png)
                return Skin(
                    id=sid, name="Мой скин", model=actual, png=png,
                    source="local", tags=kind_tags((), legacy), legacy=legacy,
                )
        nick = sid[5:].strip() if sid.lower().startswith("nick_") else ""
        if not nick:
            nick = (nickname or "").strip()
        if nick and re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
            png_path, meta_path = _cache_paths(nick)
            png_path.write_bytes(png)
            meta_path.write_text(
                json.dumps({"model": actual, "legacy": legacy}),
                encoding="utf-8",
            )
            return Skin(
                id=skin_id_for_nick(nick), name=nick, nickname=nick, model=actual,
                png=png, source="cache", tags=kind_tags((), legacy), legacy=legacy,
            )
    except OSError:
        logger.debug("Не удалось сохранить облачный скин %s", sid, exc_info=True)
    return None


def cached_skin_by_id(skin_id: str) -> Skin | None:
    if skin_id.startswith("nick_"):
        nickname = skin_id[5:]
        if is_catalog_nick(nickname):
            entry = catalog_entry_for(nickname)
            if entry:
                return cached_catalog_skin(entry)
            cached = _read_cached(nickname)
            if cached:
                return cached
    if skin_id.startswith("local_"):
        digest = skin_id[6:]
        path = SKINS_CACHE_DIR / f"upload_{digest}.png"
        if path.is_file():
            try:
                raw = path.read_bytes()
                png, legacy = normalize_skin_png(raw)
                model = "classic" if legacy else detect_model(png)
                return Skin(
                    id=skin_id,
                    name="Мой скин",
                    nickname="",
                    model=model,
                    png=png,
                    source="local",
                    tags=kind_tags((), legacy),
                    legacy=legacy,
                )
            except Exception:
                logger.debug("Не удалось прочитать загруженный скин %s", skin_id, exc_info=True)
    return None


def fetch_skin_by_nick(nickname: str) -> Skin:
    nickname = (nickname or "").strip()
    valid, message = validate_nickname(nickname)
    if not valid:
        raise ValueError(message)

    cached = _read_cached(nickname)
    if cached:
        entry = catalog_entry_for(nickname)
        if entry:
            cached.tags = derive_tags(entry.nickname, kind_tags(entry.tags, cached.legacy))
            cached.name = entry.nickname
        return cached

    SKINS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    png = b""
    source = ""
    for url, label in (
        (f"https://minotar.net/skin/{nickname}", "minotar"),
        (f"https://crafthead.net/skin/{nickname}", "crafthead"),
        (f"https://mc-heads.net/skin/{nickname}", "mc-heads"),
    ):
        try:
            png = _download(url)
            source = label
            break
        except Exception:
            logger.debug("Скин %s недоступен через %s", nickname, label, exc_info=True)

    if not png:
        raise ValueError(f"Не удалось найти скин для {nickname}. Проверьте ник или интернет.")

    png, legacy = normalize_skin_png(png)
    model = "classic" if legacy else detect_model(png)
    png_path, meta_path = _cache_paths(nickname)
    try:
        png_path.write_bytes(png)
        meta_path.write_text(
            json.dumps({"model": model, "source": source, "legacy": legacy}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        logger.debug("Не удалось сохранить скин %s в кэш", nickname, exc_info=True)

    entry = catalog_entry_for(nickname)
    return Skin(
        id=skin_id_for_nick(nickname),
        name=entry.nickname if entry else nickname,
        nickname=nickname,
        model=model,
        png=png,
        source="api" if not entry else "catalog",
        tags=derive_tags(nickname, kind_tags(entry.tags if entry else (), legacy)) if entry else kind_tags((), legacy),
        legacy=legacy,
    )


def load_local_png(path: Path) -> Skin:
    raw = path.read_bytes()
    png, legacy = normalize_skin_png(raw)
    model = "classic" if legacy else detect_model(png)
    return Skin(
        id=f"local_{path.stem}",
        name=path.stem or "Мой скин",
        model=model,
        png=png,
        source="local",
        tags=kind_tags((), legacy),
        legacy=legacy,
    )


def import_local_png(path: Path) -> Skin:
    skin = load_local_png(path)
    SKINS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(skin.png).hexdigest()[:12]
    target = SKINS_CACHE_DIR / f"upload_{digest}.png"
    try:
        target.write_bytes(skin.png)
    except OSError:
        logger.debug("Не удалось сохранить загруженный скин", exc_info=True)
    skin.id = f"local_{digest}"
    return skin


# ---------------------------------------------------------------------------
# Supabase sync + local fallback cache.
# ---------------------------------------------------------------------------

class SkinsService:
    def __init__(self, config: Config, friends: Any):
        self.config = config
        self.friends = friends

    def _local(self) -> dict:
        if SKINS_LOCAL_FILE.is_file():
            try:
                return json.loads(SKINS_LOCAL_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"own": None, "friends": []}

    def _save_local(self, data: dict) -> None:
        try:
            SKINS_LOCAL_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            logger.debug("Не удалось сохранить локальный кэш скинов", exc_info=True)

    def push_skin(self, nickname: str, skin: Skin) -> None:
        png, legacy = normalize_skin_png(skin.png)
        model = "classic" if legacy else ("slim" if skin.model == "slim" else "classic")
        encoded = base64.b64encode(png).decode("ascii")
        payload = {
            "p_id": self.friends.identity["id"],
            "p_secret": self.friends.identity["secret"],
            "p_nickname": nickname,
            "p_model": model,
            "p_skin_base64": encoded,
        }
        try:
            self.friends._rpc("nova_set_skin", payload)
        except Exception:
            logger.warning("Supabase скины недоступны, сохраняю локально", exc_info=True)
        data = self._local()
        data["own"] = {"nickname": nickname, "model": model, "skin_base64": encoded}
        self._save_local(data)

    def pull_skins(self) -> list[Skin]:
        skins: list[Skin] = []
        try:
            data = self.friends._rpc(
                "nova_get_skins",
                {"p_id": self.friends.identity["id"], "p_secret": self.friends.identity["secret"]},
            )
            items = data.get("skins") or []
            local = self._local()
            local["friends"] = items
            self._save_local(local)
        except Exception:
            logger.debug("Supabase скины недоступны, использую локальный кэш", exc_info=True)
            items = self._local().get("friends") or []
            own = self._local().get("own")
            if own:
                items = [own] + items
        for item in items:
            try:
                png = base64.b64decode(item.get("skin_base64") or "")
                if png:
                    png, legacy = normalize_skin_png(png)
                    skins.append(Skin(
                        id=str(item.get("user_id") or item.get("nickname")),
                        name=str(item.get("nickname") or "Player"),
                        nickname=str(item.get("nickname") or ""),
                        model="classic" if legacy else str(item.get("model") or "classic"),
                        png=png,
                        source="supabase",
                        tags=kind_tags((), legacy),
                        legacy=legacy,
                    ))
            except Exception:
                logger.debug("Некорректный скин в базе", exc_info=True)
        return skins

    def own_skin(self) -> Skin | None:
        own = self._local().get("own")
        if not own:
            return None
        try:
            png = base64.b64decode(own.get("skin_base64") or "")
            png, legacy = normalize_skin_png(png)
            return Skin(
                id="own",
                name=own.get("nickname", "Player"),
                nickname=own.get("nickname", ""),
                model="classic" if legacy else own.get("model", "classic"),
                png=png,
                source="local",
                tags=kind_tags((), legacy),
                legacy=legacy,
            )
        except Exception:
            return None

    def restore_own(self, nickname: str, png: bytes, model: str = "") -> Skin | None:
        """Apply a cloud-restored texture as the local own skin (avatar + game)."""
        if not png:
            return None
        try:
            png, legacy = normalize_skin_png(png)
        except ValueError:
            return None
        actual = "classic" if legacy else (
            "slim" if (model or "").lower() == "slim" else detect_model(png)
        )
        data = self._local()
        data["own"] = {
            "nickname": nickname or "Player",
            "model": actual,
            "skin_base64": base64.b64encode(png).decode("ascii"),
        }
        self._save_local(data)
        return Skin(
            id="own", name=nickname or "Player", nickname=nickname or "",
            model=actual, png=png, source="local",
            tags=kind_tags((), legacy), legacy=legacy,
        )


# ---------------------------------------------------------------------------
# authlib-injector + tiny local Yggdrasil proxy.
# ---------------------------------------------------------------------------

def ensure_authlib() -> Path:
    AUTHLIB_JAR.parent.mkdir(parents=True, exist_ok=True)
    if AUTHLIB_JAR.is_file() and AUTHLIB_JAR.stat().st_size > 10_000:
        return AUTHLIB_JAR
    bundled = resource_path("assets/authlib-injector.jar")
    if bundled.is_file() and bundled.stat().st_size > 10_000:
        shutil.copyfile(bundled, AUTHLIB_JAR)
        logger.info("authlib-injector взят из комплекта: %s", AUTHLIB_JAR)
        return AUTHLIB_JAR
    part = AUTHLIB_JAR.with_suffix(".jar.part")
    last_error: Exception | None = None
    for url in AUTHLIB_URLS:
        try:
            with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=(10, 120)) as r:
                r.raise_for_status()
                with open(part, "wb") as handle:
                    for chunk in r.iter_content(chunk_size=256 * 1024):
                        if chunk:
                            handle.write(chunk)
            if part.stat().st_size < 10_000:
                raise RuntimeError("файл слишком маленький")
            part.replace(AUTHLIB_JAR)
            logger.info("authlib-injector скачан: %s", AUTHLIB_JAR)
            return AUTHLIB_JAR
        except Exception as exc:
            last_error = exc
            part.unlink(missing_ok=True)
            logger.debug("Не удалось скачать authlib-injector с %s", url, exc_info=True)
    raise RuntimeError(f"Не удалось скачать authlib-injector.jar: {last_error}")


def ensure_yggdrasil_key() -> RsaKey:
    YGGDRASIL_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not YGGDRASIL_KEY_FILE.is_file():
        bundled = resource_path("tools/yggdrasil_key.pem")
        if bundled.is_file():
            try:
                shutil.copyfile(bundled, YGGDRASIL_KEY_FILE)
            except OSError:
                logger.debug("Не удалось скопировать ключ Yggdrasil", exc_info=True)
    return load_or_create_key(YGGDRASIL_KEY_FILE)


class _YggHandler(BaseHTTPRequestHandler):
    server_version = "NOVA-Yggdrasil/1.0"

    def log_message(self, *args):  # silence
        pass

    def _send(self, code: int, body: bytes = b"", ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj: Any, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _profile(self, nickname: str):
        if not nickname:
            return None
        store = self.server.skin_store  # type: ignore[attr-defined]
        entry = store.get(nickname.lower())
        if not entry:
            return None
        _png, model, digest = entry
        uid = offline_uuid(nickname).replace("-", "")
        port = self.server.server_port  # type: ignore[attr-defined]
        textures = {
            "timestamp": int(time.time() * 1000),
            "profileId": uid,
            "profileName": nickname,
            "textures": {
                "SKIN": {
                    "url": f"http://127.0.0.1:{port}/textures/{digest}.png",
                }
            },
        }
        if model == "slim":
            textures["textures"]["SKIN"]["metadata"] = {"model": "slim"}
        value = base64.b64encode(
            json.dumps(textures, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        prop: dict[str, str] = {"name": "textures", "value": value}
        key: RsaKey | None = getattr(self.server, "key", None)
        if key is not None:
            prop["signature"] = base64.b64encode(key.sign_sha1(value.encode("utf-8"))).decode("ascii")
        return {"id": uid, "name": nickname, "properties": [prop]}

    def _profile_by_uuid(self, uid: str):
        uid = (uid or "").replace("-", "").lower()
        nick = self.server.uuid_map.get(uid)  # type: ignore[attr-defined]
        return self._profile(nick) if nick else None

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path in ("", "/"):
            key = getattr(self.server, "key", None)
            if key is None:
                self._json({"error": "key", "errorMessage": "RSA key is not ready"}, 500)
                return
            self._json({
                "meta": {
                    "serverName": "NOVA",
                    "implementationName": "NOVA Launcher",
                    "implementationVersion": APP_VERSION,
                },
                "skinDomains": ["127.0.0.1", "localhost"],
                "signaturePublickey": key.public_pem(),
            })
            return
        if path.startswith("/textures/") and path.endswith(".png"):
            token = path[len("/textures/"):-4].lower()
            textures = self.server.texture_store  # type: ignore[attr-defined]
            png = textures.get(token)
            if png is None:
                # Compatibility with texture URLs from older launcher builds.
                entry = self.server.skin_store.get(token)  # type: ignore[attr-defined]
                png = entry[0] if entry else None
            if png:
                self._send(200, png, "image/png")
            else:
                self._send(404)
            return
        if path == "/sessionserver/session/minecraft/hasJoined":
            qs = parse_qs(parsed.query)
            nick = (qs.get("username") or [""])[0]
            profile = self._profile(nick)
            if profile:
                self._json(profile)
            else:
                self._send(204)
            return
        for prefix in ("/sessionserver/session/minecraft/profile/", "/profiles/minecraft/", "/api/profiles/minecraft/"):
            if path.startswith(prefix):
                profile = self._profile_by_uuid(path[len(prefix):])
                if profile:
                    self._json(profile)
                else:
                    self._send(204)
                return
        self._send(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if path == "/sessionserver/session/minecraft/join":
            self._send(204)
            return
        if path in ("/profiles/minecraft", "/api/profiles/minecraft"):
            try:
                names = json.loads(raw.decode("utf-8"))
            except Exception:
                names = []
            result = [p for p in (self._profile(str(n)) for n in names) if p]
            self._json(result)
            return
        self._send(404)


class YggdrasilServer:
    def __init__(self):
        self.skin_store: dict[str, tuple[bytes, str, str]] = {}
        self.texture_store: dict[str, bytes] = {}
        self.uuid_map: dict[str, str] = {}
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.key: RsaKey | None = None
        self.port = 0

    def set_skins(self, skins: list[Skin]) -> None:
        self.skin_store.clear()
        self.uuid_map.clear()
        self.texture_store.clear()
        for skin in skins:
            if not skin.nickname or not skin.png:
                continue
            try:
                png, legacy = normalize_skin_png(skin.png)
            except Exception:
                logger.debug("Пропускаю некорректный скин %s", skin.nickname, exc_info=True)
                continue
            model = "classic" if legacy else ("slim" if skin.model == "slim" else "classic")
            digest = hashlib.sha1(png).hexdigest()
            self.skin_store[skin.nickname.lower()] = (png, model, digest)
            self.texture_store[digest] = png
            self.uuid_map[offline_uuid(skin.nickname).replace("-", "").lower()] = skin.nickname

    def start(self) -> int:
        if self.httpd:
            return self.port
        self.key = ensure_yggdrasil_key()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _YggHandler)
        self.httpd.skin_store = self.skin_store  # type: ignore[attr-defined]
        self.httpd.texture_store = self.texture_store  # type: ignore[attr-defined]
        self.httpd.uuid_map = self.uuid_map  # type: ignore[attr-defined]
        self.httpd.key = self.key  # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self.httpd.server_port = self.port  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="nova-yggdrasil", daemon=True)
        self.thread.start()
        logger.info("Yggdrasil-прокси запущен на 127.0.0.1:%s", self.port)
        return self.port

    def stop(self) -> None:
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None


def _yggdrasil_prefetched(server: "YggdrasilServer") -> str:
    """Prefetch the Yggdrasil API metadata for authlib-injector.

    authlib-injector normally downloads the API root itself; passing the
    prefetched (URL-safe base64) body removes one roundtrip and makes the
    first skin resolve reliably even with a flaky network.
    """
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{server.port}/", timeout=3
        ) as response:
            raw = response.read()
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    except Exception:
        logger.debug("Не удалось получить prefetched-метаданные Yggdrasil", exc_info=True)
        return ""


def authlib_prefetched_property(server: "YggdrasilServer" | None) -> str:
    """Return the -Dauthlibinjector.yggdrasil.prefetched JVM property."""
    if server is None:
        return ""
    prefetched = _yggdrasil_prefetched(server)
    if not prefetched:
        return ""
    return f"-Dauthlibinjector.yggdrasil.prefetched={prefetched}"


def build_javaagent(config: Config, friends: Any, skins_service: SkinsService) -> tuple[str, YggdrasilServer | None]:
    """Return (-javaagent arg, server) or ('', None) when disabled/unavailable."""
    if not getattr(config, "skins_enabled", True):
        return "", None
    # Bind all local skins to the current player's nickname so the UUID
    # in the game (offline_uuid(config.nickname)) matches the Yggdrasil map.
    current_nick = getattr(config, "nickname", "Player") or "Player"
    skins: list[Skin] = []
    try:
        own = skins_service.own_skin()
        if own and own.png:
            own = Skin(id=own.id, name=own.name, nickname=current_nick,
                       model=own.model, png=own.png, source=own.source,
                       tags=own.tags, legacy=own.legacy)
            skins.append(own)
    except Exception:
        logger.debug("Не удалось прочитать свой скин", exc_info=True)
    # Older/edge builds may only record the applied skin in config.json —
    # resolve it there too so the game never falls back to Steve.
    applied = config.applied_skin
    if applied.get("id") and not any(
        s.id.lower() == str(applied["id"]).lower() for s in skins
    ):
        try:
            skin = cached_skin_by_id(str(applied["id"]))
            if skin is None and str(applied["id"]).startswith("nick_"):
                skin = fetch_skin_by_nick(str(applied["id"])[5:])
            if skin is not None and skin.png:
                skin = Skin(id=skin.id, name=skin.name, nickname=current_nick,
                            model="slim" if applied.get("model") == "slim" else skin.model,
                            png=skin.png, source=skin.source, tags=skin.tags, legacy=skin.legacy)
                skins.append(skin)
        except Exception:
            logger.debug("Не удалось восстановить применённый скин", exc_info=True)
    try:
        for skin in skins_service.pull_skins():
            if not any(s.nickname.lower() == skin.nickname.lower() for s in skins):
                skins.append(skin)
    except Exception:
        logger.warning("Скины друзей недоступны, использую только свой скин", exc_info=True)
    if not skins:
        return "", None
    try:
        server = YggdrasilServer()
        server.set_skins(skins)
        server.start()
        jar = ensure_authlib()
        logger.info(
            "Yggdrasil-сервер скинов запущен на 127.0.0.1:%s (скинов: %s)",
            server.port,
            len(skins),
        )
        return f"-javaagent:{jar}=http://127.0.0.1:{server.port}", server
    except Exception:
        logger.warning("Не удалось запустить скины через authlib-injector", exc_info=True)
        return "", None
