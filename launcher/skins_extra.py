"""Extended skin catalog (only nicknames; textures are fetched lazily & cached).

``install()`` appends these entries to ``launcher.skins.CATALOG`` (duplicates
are skipped) BEFORE launcher.web_bridge is imported, so the "Скины" tab, its
categories and search see them automatically.

Codes: p=popular k=knight a=assassin d=dark m=male f=female 3=3d c=classic
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger("nova.skins.extra")

_CODES = {
    "p": "popular", "k": "knight", "a": "assassin", "d": "dark",
    "m": "male", "f": "female", "3": "3d", "c": "classic",
}

_RAW = """
Dream:pm3 DreamWasTaken:pm3 Tubbo_:pm3 Ph1LzA:pkm3 ConnorEatsPants:pm3 Callahan:m3 Cryaotic:m3 Dantdm:pm3
TheDiamondMinecart:pm3 iBallisticSquid:m3 TheJims:m3 ThnxCya:m3 Sl1pg8r:m3 Ludwig:pm3 Mythpat:m3 Lachlan:m3
Fruitberries:m3 Krtzyy:m3 Sylvee:f3 Illumina:m3 Jojosolos:m3 Snifferish:m3 Ryguyrocky:m3 Aimsey:f3
Shadoune666:m3 Gamerboy80:m3 SB737:m3 Michaelmcchill:m3 Ethoslab:cm Tinfoilchef:m3 Biffa2001:m3 Hypnotizd:m3
ThatMumbo:m3 Skizzleman:m3 BigBST:m3 Beefers:m3 Gizmo:m3 Kaaru:m3 BlueMonkeyMC:m3 Hypixel:pm3
Rezzus:m3 Plancke:m3 Dinnerbone:pcm Grumm:cm Searge:cm slicedlime:cm C418:cm Mojang:pcm Kingbdogz:cm
Xlson:cm EvilSeph:cm Tahg:cm Nathan_Adams:cm Herobrine:pdm Steve:pcm Alex:pcf Creeper:pcm Enderman:pdm
Zombie:dm3 Skeleton:dm3 Pigman:m3 Wither:dm3 Blaze:m3 Ghast:m3 Slime:m3 Witch:df3 Villager:cm Golem:m3
Minecraft:pcm Notch_:cm Jeb:cm Steve_:cm Alex_:cf Steve123:cm Alex123:cf Player:cm Gamer:m3 ProGamer:m3
Knight:pkm3 DarkKnight:pkdm3 Paladin:km3 Templar:kdm3 Crusader:km3 Spartan:pkm3 Gladiator:km3 Viking:pkm3
Samurai:pkm3 Arthur:km3 Lancelot:km3 Excalibur:km3 Camelot:km3 Guardian:km3 Warrior:km3 Berserker:kdm3
Centurion:km3 Legionary:km3 Conqueror:km3 Highlander:km3 Barbarian:km3 Warlord:kdm3 Shieldmaiden:kf3
Valkyrie:kf3 Amazon:kf3 Joan:kf3 Brienne:kf3 Xena:kf3 Athena:kf3
Assassin:pam3 Ezio:pam3 Altair:am3 Reaper:adm3 Ninja_:am3 Shadow:adm3 Ghost:pam3 Phantom:adm3 Hitman:am3
Sniper:am3 Rogue:am3 Stealth:am3 Shinobi:am3 Ronin:am3 Kunoichi:af3 Nightblade:adm3 Silent:am3
Agent47:am3 Sam_Fisher:am3 Connor:am3 Eivor:pam3 Bayek:am3 Shay:am3 Arno:am3 Edward:am3 Kenway:am3
Vampire:dm3 Demon:pdm3 Wraith:dm3 Necromancer:dm3 Warlock:dm3 Lich:dm3 Undead:dm3 Zombie_:dm3 Hellhound:dm3
Darkness:dm3 Nightmare:dm3 Abyss:dm3 Void:dm3 Chaos:dm3 Doom:pdm3 DoomGuy:pdm3 Diablo:dm3 Lucifer:dm3
Satan:dm3 Grim:dm3 Reaper_:dm3 Shade:dm3 Spectre:dm3 Banshee:df3 Succubus:df3 Hex:df3 Raven:df3
Naruto:pm3 Sasuke:pm3 Itachi:pdm3 Kakashi:pm3 Goku:pm3 Vegeta:pm3 Gohan:m3 Luffy:pm3 Zoro:pm3 Sanji:m3
Ichigo:pm3 Aizen:dm3 Levi:pm3 Eren:pm3 Mikasa:pf3 Asuna:pf3 Kirito:pm3 Natsu:m3 Gojo:pm3 Sukuna:pdm3
Tanjiro:pm3 Zenitsu:m3 Nezuko:pf3 Hinata:f3 Sakura:pf3 Zero_Two:pf3 Rem:pf3 Emilia:f3 Megumin:pf3
Batman:pm3 Superman:pm3 Spiderman:pm3 Ironman:pm3 Deadpool:pm3 Joker:pdm3 Hulk:m3 Thor:pkm3 Loki:pdm3
Odin:km3 Zeus:km3 Hades:dm3 Poseidon:km3 Anubis:dm3 Thanos:dm3 Wolverine:m3 Venom:dm3 Flash:m3
Aquaman:m3 Robin:m3 Nightwing:m3 Daredevil:m3 Punisher:dm3 Blackwidow:f3 Catwoman:f3 Harley:pf3
Wonderwoman:pf3 Supergirl:f3 Batgirl:f3 Storm:f3 Rogue_:f3 Elektra:af3
Mario:pcm Luigi:cm Sonic:pm3 Link:pcm Zelda:cf Kratos:pdm3 Geralt:pkm3 Ciri:f3 Yennefer:f3 Gandalf:pm3
Frodo:m3 Aragorn:km3 Legolas:m3 Gimli:km3 Sauron:dm3 Yoda:m3 Vader:pdm3 DarthVader:pdm3 Skywalker:m3
Obiwan:m3 Han_Solo:m3 Leia:f3 Mandalorian:pm3 Boba_Fett:am3 Pikachu:pcm Samus:pf3 Cloud:pm3 Sephiroth:pdm3
Tifa:pf3 Lara_Croft:pf3 Aloy:f3 Joel:m3 Ellie:pf3 Master_Chief:pm3 Cortana:pf3 Arthas:dkm3 Illidan:dm3
Thrall:km3 Jaina:f3 Sylvanas:df3 Leroy:m3 Gordon_Freeman:cm Chell:cf Dovahkiin:km3 Nord:km3 Elf:m3
Luna:f3 Aurora:f3 Stella:f3 Bella:f3 Mia:f3 Emma:pf3 Olivia:f3 Sophia:f3 Isabella:f3 Charlotte:f3
Amelia:f3 Harper:f3 Evelyn:f3 Abigail:f3 Emily:f3 Ella:f3 Scarlett:f3 Grace:f3 Chloe:f3 Victoria:f3
Lily:f3 Hannah_:f3 Zoe:f3 Nora:f3 Riley:f3 Layla:f3 Ellie_:f3 Violet:f3 Hazel:f3 Penelope:f3
Natalie:f3 Savannah:f3 Brooklyn:f3 Bailey:f3 Madison:f3 Aria:f3 Elsa:pf3 Anna:f3 Ariel:f3 Belle:f3
Rapunzel:f3 Mulan:f3 Jasmine:f3 Moana:f3 Tiana:f3 Merida:f3 Aurora_:f3 Cinderella:f3 Snow_White:f3
Liam:m3 Noah:m3 Oliver:m3 Elijah:m3 James:m3 William:m3 Benjamin:m3 Lucas:m3 Henry:m3 Alexander:m3
Mason:m3 Michael:m3 Ethan:m3 Daniel:m3 Jacob:m3 Logan:m3 Jackson:m3 Levi_:m3 Sebastian:m3 Mateo:m3
Jack:m3 Owen:m3 Theodore:m3 Aiden:m3 Samuel:m3 Joseph:m3 John:m3 David:m3 Wyatt:m3 Matthew:m3
Luke:m3 Asher:m3 Carter:m3 Julian:m3 Grayson:m3 Leo:m3 Jayden:m3 Gabriel:m3 Isaac:m3 Lincoln:m3
Anthony:m3 Hudson:m3 Dylan:m3 Ezra:m3 Thomas:m3 Charles:m3 Christopher:m3 Jaxon:m3 Maverick:m3 Josiah:m3
Cowboy:cm Pirate:pm3 Captain:m3 Sailor:m3 Mage:m3 Wizard:pm3 Sorcerer:m3 Druid:m3 Shaman:m3 Archer:m3
Ranger:m3 Hunter:m3 Miner:cm Builder:cm Farmer:cm Chef:cm Doctor:m3 Scientist:m3 Robot:m3 Android:m3
Cyborg:m3 Alien:m3 Astronaut:m3 Cosmonaut:m3 Pilot:m3 Soldier:m3 Commando:m3 Marine:m3 Sheriff:cm
Hacker:dm3 Cyber:m3 Neo:pm3 Trinity:f3 Morpheus:m3 Matrix:m3 Terminator:dm3 Predator:dm3 Alien_:dm3
Fox:m3 Wolf:pm3 Panda:pm3 Tiger:m3 Lion:m3 Bear:m3 Eagle:m3 Dragon:pm3 Phoenix:pm3 Shark:m3
Frog:cm Cat:cf Dog:cm Bunny:cf Bee:cf Penguin:cm Owl:m3 Raven_:dm3 Snake:dm3 Spider:dm3
"""


def _parse():
    from .skins import CatalogEntry

    entries = []
    for token in _RAW.split():
        nick, _, codes = token.partition(":")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
            continue
        tags = tuple(dict.fromkeys(_CODES[c] for c in codes if c in _CODES))
        entries.append(CatalogEntry(nickname=nick, tags=tags or ("popular",)))
    return entries


def install() -> int:
    """Extend skins.CATALOG in place (module attribute); returns added count."""
    from . import skins

    current = tuple(skins.CATALOG)
    known = {entry.nickname.lower() for entry in current}
    added = []
    for entry in _parse():
        key = entry.nickname.lower()
        if key in known:
            continue
        known.add(key)
        added.append(entry)
    skins.CATALOG = current + tuple(added)
    # The nick index must include the appended entries, otherwise catalog
    # cards from _RAW cannot be selected / get their lazy heads.
    skins.CATALOG_BY_NICK = {entry.nickname.lower(): entry for entry in skins.CATALOG}
    logger.info("Каталог скинов: +%d (всего %d)", len(added), len(skins.CATALOG))
    return len(added)
