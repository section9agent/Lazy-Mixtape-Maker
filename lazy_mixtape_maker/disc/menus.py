"""The menus of a disc: what's on each page, how each style looks, and drawing them.

Everything is drawn on a sheet of 1920 x 1080, whatever the disc's own picture size is. A menu has three layers:

  the background    moving: a small shader (assets/menus/*.glsl), a visual of the mix, covers, or your own picture or video
  static()          the title and what's behind the words
  item()            each thing that can be chosen: as it is normally, when it's chosen, and when it's pressed

On a Blu-ray the items are pictures of their own that the player shows; on a DVD they're part of the video, and the
player only colours the chosen one (overlay())."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

W, H = 1920, 1080
MAX_ITEMS = 18                       # on one page (what a DVD can have on a wide picture)
COMPACT = 16                         # how far a menu can be squeezed (see Menu)
SMALLER = (1, 1, .9, .8, .9, .8, .72, .64, .57, .5)     # the letters then
CUT = (900, 680, 520, 400, 300, 220, 160)              # and how wide a title may be from 10 on
FOLDER = "menus"


def assets() -> Path:
    import sys
    base = Path(getattr(sys, "_MEIPASS", "")) / "assets" if getattr(sys, "frozen", False) else Path(__file__).parent.parent / "assets"
    return base / FOLDER


# ------------------------------------------------------------------ what a style is made of
@dataclass(frozen=True)
class Letters:
    font: str                        # a file in assets/menus/fonts
    size: float
    fill: tuple                      # one colour, or several from the top down
    glow: str = ""
    glow_size: float = 0.0
    spacing: float = 0.0             # between letters, as a part of the size
    upper: bool = False
    shadow: tuple = ()               # (x, y, colour, how strong)
    outline: tuple = ()              # (width, colour)
    split: bool = False              # with a red and a blue ghost


@dataclass(frozen=True)
class Chosen:
    """How the chosen item stands out."""
    kind: str                        # "glow" (its letters change colour), "bar" (a bar behind them) or "pen" (marked with a pen)
    accent: str
    text: str = "#ffffff"            # the letters on a bar
    marker: str = "arrow"            # arrow | dot | slash | star | note | none
    pressed: str = "#ffffff"
    glow: str = ""                   # the light around it ("": the accent's)


@dataclass(frozen=True)
class Style:
    key: str
    name: str
    about: str
    title: Letters
    item: Letters
    chosen: Chosen
    dim: str = "#9aa3b5"             # the artists' names, and the numbers
    panel: str = ""                  # what's behind the words
    title_box: tuple = (110, 62, 1120, 168)
    box: tuple = (110, 262, 1010, 640)          # where the songs go: x, y, width, height
    align: str = "left"
    big: float = 1.75                # how much bigger "Play All" and "Song Select" are
    shader: str = ""                 # ("" : the key)
    backdrop: str = "shader"         # shader | covers | visual | own
    light: bool = False              # a light background
    tint: str = "#05040c"            # the colour of the shade behind the words...
    shade: float = 1.0               # ...and how strong it is


def _s(key, name, about, title, item, chosen, **k) -> Style:
    return Style(key, name, about, title, item, chosen, **k)


STYLES: dict[str, Style] = {s.key: s for s in (
    # -- neon and retro
    _s("sunset", "Synthwave Sunset", "A neon grid rolling towards a striped sun",
       Letters("MrDafoe-Regular", 170, ("#ffffff", "#ffd0f0", "#ff5fc4"), "#ff2fa8", 26, shadow=(0, 6, "#3a0640", .8)),
       Letters("Audiowide-Regular", 38, ("#d9f7ff",), "#16b9ff", 9, upper=True), Chosen("glow", "#ffe873", glow="#ff3fb4"), dim="#8fc7ea", panel="shade"),
    _s("plaza", "Vaporwave Plaza", "Pastel columns, a chequered floor and an old computer's window",
       Letters("AbrilFatface-Regular", 128, ("#ffffff",), "", 0, .14, shadow=(6, 6, "#18a7b5", .95)),
       Letters("VT323-Regular", 48, ("#2a1a4a",)), Chosen("bar", "#e0439f", "#ffffff", "none", "#6a3ad0"), dim="#7d5c9c", panel="window",
       title_box=(100, 40, 1500, 170), box=(130, 318, 980, 590), light=True),
    _s("cyberpunk", "Neon City", "Rain, neon signs and a skyline after midnight",
       Letters("ChakraPetch-Bold", 132, ("#fff36b", "#f7e12a"), "#e7c800", 12, .02, True, split=True),
       Letters("ChakraPetch-SemiBold", 40, ("#8ff6ff",), "#00c8ff", 6), Chosen("bar", "#f7e12a", "#0a0a14", "slash", "#ff2f7f"), dim="#6ba4bf", panel="shade"),
    _s("nightdrive", "Night Drive", "An empty motorway after midnight, seen from behind the wheel",
       Letters("RacingSansOne-Regular", 142, ("#ffffff", "#ffe0b8", "#ff8d62"), "#ff4f5e", 18, shadow=(0, 5, "#12040c", .8)),
       Letters("TitilliumWeb-SemiBold", 41, ("#e9f0ff",), shadow=(0, 2, "#04050c", .8)), Chosen("glow", "#62f0ff", glow="#0fb6d8"), dim="#93a0c2", panel="shade"),
    _s("mall", "Dead Mall", "Neon signs, a shiny floor and nobody there",
       Letters("Pacifico-Regular", 124, ("#ffffff", "#ffd6ec"), "#ff3f9e", 24), Letters("Poppins-Medium", 36, ("#fff0f8",), shadow=(0, 2, "#1a0418", .8)),
       Chosen("bar", "#ff5fb0", "#ffffff", "none", "#23d6d6"), dim="#d3aecb", panel="shade", tint="#180518", shade=1.1),
    _s("citypop", "City Pop", "Blue sky, a palm and a swimming pool",
       Letters("Shrikhand-Regular", 124, ("#ffffff",), shadow=(6, 7, "#ff5f8f", 1.)), Letters("Poppins-SemiBold", 36, ("#17407a",)),
       Chosen("bar", "#ff5f8f", "#ffffff", "none", "#12a5c9"), dim="#6684ad", panel="frost", light=True),
    _s("disco", "Disco Ball", "A mirror ball and its lights going round the room",
       Letters("Fascinate-Regular", 134, ("#fff6cf", "#ffcf62", "#ff86cf"), "#ff3fd0", 18), Letters("Poppins-SemiBold", 36, ("#ffffff",), shadow=(0, 2, "#12031c", .8)),
       Chosen("glow", "#ffdc72", marker="star", glow="#ff7ad0"), dim="#c3a2dc", panel="shade", tint="#0c0214", shade=1.15),
    _s("lasers", "Club Lasers", "Beams, haze and a dance floor",
       Letters("Monoton-Regular", 126, ("#ffffff", "#ffc4ef"), "#ff35c8", 24, 0, True), Letters("Audiowide-Regular", 37, ("#f1e6ff",), "#8a4dff", 8, upper=True), Chosen("glow", "#6ff6ff", glow="#10c8ff"), dim="#b094e0", panel="shade"),
    _s("neonsign", "Neon Sign", "Glowing tubes on a brick wall",
       Letters("Sacramento-Regular", 196, ("#ffffff", "#ffe3f1"), "#ff2f86", 28, outline=(1.6, "#ffd9eb")), Letters("VarelaRound-Regular", 38, ("#e9fbff",), "#19b4ff", 8),
       Chosen("glow", "#ffcf9a", glow="#ff6a1a"), dim="#93bccf", panel="shade", shade=.8),
    _s("y2k", "Millennium", "Liquid metal, rings and lens flares: a DVD of the early 2000s",
       Letters("Michroma-Regular", 92, ("#ffffff", "#e8f4ff", "#6ea8dc", "#dff1ff"), "#4aa8ff", 14, .02, True, outline=(2, "#0a2c5c")),
       Letters("TitilliumWeb-SemiBold", 41, ("#e4f2ff",), "#2f8dff", 7), Chosen("bar", "#58b7ff", "#04152e", "arrow", "#ffffff"), dim="#8db6dc", panel="shade"),
    _s("homepage", "Homepage '98", "Stars, flames, a turning globe and a visitor counter",
       Letters("ComicNeue-Bold", 124, ("#ffff33",), shadow=(5, 6, "#ff1f1f", 1.)), Letters("ComicNeue-Bold", 41, ("#5ee0ff",)),
       Chosen("bar", "#ffff33", "#10109a", "none", "#ff4fe0"), dim="#b9b9d8", panel="table", title_box=(110, 36, 1100, 150), box=(130, 288, 980, 590)),
    _s("arcade", "Arcade", "Big pixels, a night sky and an equaliser skyline",
       Letters("PressStart2P-Regular", 78, ("#fff27a", "#ffb13d", "#ff4f8b"), "", 0, 0, True, shadow=(6, 6, "#5a1fae", 1.)),
       Letters("PressStart2P-Regular", 25, ("#ffffff",), upper=True), Chosen("glow", "#ffe14a", pressed="#5cf2ff"), dim="#7f8fe0", panel="", big=1.7),
    _s("pocket", "Pocket Game", "Four shades of green, on a very small screen",
       Letters("PressStart2P-Regular", 62, ("#0e2b16",), upper=True), Letters("PressStart2P-Regular", 24, ("#0e2b16",), upper=True),
       Chosen("bar", "#0e2b16", "#c3d04c", "none", "#375f27"), dim="#4a6f2c", panel="dialog", light=True, big=1.7, title_box=(105, 50, 1120, 130), box=(120, 250, 975, 620)),
    _s("space", "Hyperspace", "Stars streaking past",
       Letters("Audiowide-Regular", 116, ("#ffffff", "#a9d4ff"), "#4c8dff", 22, .03, True), Letters("TitilliumWeb-SemiBold", 41, ("#e6eeff",), shadow=(0, 2, "#000010", .8)), Chosen("glow", "#ffdc7a", glow="#ff9a2c"), dim="#8398c8", panel="shade"),
    # -- tapes, records and machines
    _s("cassette", "Mixtape", "A turning cassette and a handwritten card",
       Letters("PermanentMarker-Regular", 104, ("#2b2540",)), Letters("PatrickHand-Regular", 47, ("#33304a",)),
       Chosen("pen", "#ffd21f", "#d2203f", "none", "#ff8f4a"), dim="#837d99", panel="card", title_box=(170, 92, 800, 128), box=(150, 246, 860, 670), light=True),
    _s("eighttrack", "8-Track", "A cartridge pushed into the player: four programs, one after another",
       Letters("BowlbyOne-Regular", 88, ("#5b2a12",)), Letters("Barlow-SemiBold", 40, ("#4a2a18",)),
       Chosen("bar", "#e2571f", "#fff6df", "none", "#7a2f14"), dim="#98785a", panel="programs", title_box=(100, 176, 1080, 116), box=(100, 304, 910, 616), light=True),
    _s("reel", "Reel to Reel", "Two big reels turning on a tape deck",
       Letters("OleoScript-Bold", 136, ("#ffffff", "#c4cad3"), shadow=(0, 4, "#000000", .8)), Letters("Barlow-SemiBold", 40, ("#e1e5ec",)),
       Chosen("glow", "#ffa24a"), dim="#8d94a0"),
    _s("vinyl", "Record Player", "A spinning record on a wooden turntable",
       Letters("Righteous-Regular", 124, ("#ffe9c4", "#ffb45a"), shadow=(0, 6, "#120502", .85)),
       Letters("Poppins-Medium", 37, ("#ffeed6",), shadow=(0, 2, "#120502", .7)), Chosen("glow", "#ff9a3c", marker="dot"), dim="#c79a72", panel="shade", box=(110, 262, 960, 640)),
    _s("cd", "Compact Disc", "Rainbows running over a silver disc",
       Letters("UnicaOne-Regular", 156, ("#ffffff", "#cfe2ff", "#ffd3f0"), "#7aa8ff", 12), Letters("TitilliumWeb-SemiBold", 41, ("#eef3ff",)),
       Chosen("bar", "#f4f7ff", "#10131c", "none", "#8fe3ff"), dim="#8f9ab3"),
    _s("boombox", "Boombox", "A loudspeaker that jumps with the bass",
       Letters("Bungee-Regular", 84, ("#15161c",), shadow=(0, 2, "#ffffff", .6)), Letters("BarlowCondensed-SemiBold", 45, ("#f1f4f8",)),
       Chosen("bar", "#ff3b52", "#ffffff", "none", "#ffd02e"), dim="#99a3b4", title_box=(62, 22, 1170, 128), box=(100, 246, 985, 690)),
    _s("hifi", "Hi-Fi", "Needles that swing to the music, and a glowing display",
       Letters("Michroma-Regular", 74, ("#2a2c31",), "", 0, .03, True, shadow=(0, 2, "#ffffff", .55)),
       Letters("VT323-Regular", 50, ("#54f3e0",), "#1fd8c4", 7, upper=True), Chosen("bar", "#54f3e0", "#04211e", "none", "#ffffff"), dim="#2ba596", panel="display",
       title_box=(110, 60, 1010, 130), box=(150, 262, 930, 640)),
    _s("radio", "Night Radio", "A glowing dial, and a magic eye that watches the music",
       Letters("Federo-Regular", 132, ("#ffe9bf", "#eab052"), "#ff8a1f", 10, shadow=(0, 4, "#0c0401", .8)), Letters("Poppins-Medium", 36, ("#ffe9c9",), shadow=(0, 2, "#0c0401", .8)),
       Chosen("glow", "#ffb84d", marker="dot"), dim="#bd9465", panel="dial", title_box=(110, 126, 1030, 146), box=(110, 290, 1030, 640)),
    _s("jukebox", "Jukebox", "Glowing tubes, rising bubbles and title strips",
       Letters("Yellowtail-Regular", 150, ("#fff6d0", "#ffd23c"), "#ff7a1a", 20, shadow=(0, 5, "#2a0404", .8)),
       Letters("SpecialElite-Regular", 36, ("#3a1410",)), Chosen("bar", "#ffd83a", "#a3121a", "none", "#ffffff"), dim="#8a4b3c", panel="strips", title_box=(420, 56, 1080, 150),
       box=(455, 236, 1010, 670), align="center", big=1.35, light=True),
    _s("vhs", "VHS Tape", "The blue screen of a video recorder, tracking and all",
       Letters("VT323-Regular", 176, ("#ffffff",), "", 0, .03, True, split=True, shadow=(5, 5, "#000040", .6)),
       Letters("VT323-Regular", 54, ("#ffffff",), upper=True, shadow=(3, 3, "#000040", .6)), Chosen("bar", "#ffffff", "#1a22c8", "arrow", "#ffe75e"), dim="#b9c1ff", panel="osd"),
    _s("tvwall", "TV Wall", "Fifteen old televisions, all on different channels",
       Letters("RubikMonoOne-Regular", 84, ("#ffffff",), upper=True, split=True, shadow=(0, 6, "#000000", .9)), Letters("SpaceMono-Bold", 34, ("#ffffff",)),
       Chosen("bar", "#2fe0ff", "#06141a", "none", "#ff4fa0"), dim="#a3b4c0", panel="glass", shade=1.5, title_box=(110, 62, 1010, 168)),
    _s("scope", "Oscilloscope", "Curves of green light, and the wave of the music",
       Letters("ShareTechMono-Regular", 120, ("#d0ffe4",), "#28ff85", 16), Letters("ShareTechMono-Regular", 41, ("#96ffc2",), "#1fe070", 6),
       Chosen("bar", "#4bff9d", "#02140a", "none", "#f0ffd0"), dim="#48b27a", panel="readout", title_box=(110, 62, 1050, 168)),
    _s("mainframe", "Mainframe", "An amber terminal beside the tape drives",
       Letters("SpaceMono-Bold", 96, ("#ffc065",), "#ff8a00", 14, upper=True), Letters("ShareTechMono-Regular", 42, ("#ffb547",), "#ff8a00", 6, upper=True),
       Chosen("bar", "#ffb640", "#1c0d00", "none", "#fff0c8"), dim="#c07a22", title_box=(124, 106, 960, 140), box=(120, 268, 975, 660)),
    # -- places and moods
    _s("liminal", "Liminal", "An endless yellow corridor under humming lights",
       Letters("SpecialElite-Regular", 112, ("#fdf6d8",), "#fff2b0", 14, .02, shadow=(0, 4, "#1a1504", .8)),
       Letters("SpecialElite-Regular", 38, ("#f6efcf",), shadow=(0, 2, "#1a1504", .8)), Chosen("glow", "#ffd84a", marker="none", pressed="#ff9b4a"), dim="#c3b77c", panel="camcorder"),
    _s("pools", "Pool Rooms", "White tiles, still water, one room after another",
       Letters("VarelaRound-Regular", 120, ("#ffffff", "#d6fbf7"), shadow=(0, 4, "#02282d", .7)), Letters("VarelaRound-Regular", 37, ("#effffd",), shadow=(0, 2, "#02282d", .7)),
       Chosen("bar", "#e4fffb", "#06464c", "none", "#ffe27a"), dim="#a9dcd9", panel="shade", tint="#02262b", shade=1.1),
    _s("rain", "Rainy Window", "Drops running down the glass, lights far away",
       Letters("Satisfy-Regular", 144, ("#ffffff", "#ffe0c2"), "#ffa56a", 14), Letters("Poppins-Medium", 36, ("#f5f0fa",), shadow=(0, 2, "#070410", .8)),
       Chosen("glow", "#ffc582", marker="dot"), dim="#aea6c4", panel="shade", tint="#070410", shade=1.1),
    _s("cabin", "Winter Cabin", "Snow falling round a cabin with the lights on",
       Letters("BerkshireSwash-Regular", 132, ("#ffffff", "#dce9ff"), "#8fb8ff", 14, shadow=(0, 4, "#040a22", .7)), Letters("Poppins-Medium", 36, ("#f4f8ff",), shadow=(0, 2, "#040a22", .8)),
       Chosen("glow", "#ffd67c", marker="star"), dim="#b4c4e6", panel="shade", tint="#050b24", shade=1.15),
    _s("haunted", "Haunted", "A crooked house, bats and a full moon",
       Letters("Creepster-Regular", 166, ("#e2ff66", "#7fdc22"), "#5fc400", 14, shadow=(0, 6, "#05020c", .9)), Letters("SpecialElite-Regular", 38, ("#f1ebf8",), shadow=(0, 2, "#05020c", .8)),
       Chosen("glow", "#ffa233", pressed="#e2ff66"), dim="#a698bd", panel="shade", shade=.6),
    _s("aurora", "Northern Lights", "A quiet aurora over a lake",
       Letters("Italiana-Regular", 140, ("#ffffff", "#c9ffe9"), "#2fffb0", 18, .03),
       Letters("Poppins-Medium", 36, ("#eafff7",), shadow=(0, 2, "#00130f", .7)), Chosen("glow", "#5dffbe", marker="dot"), dim="#86bdb0", panel="shade"),
    _s("aquarium", "Aquarium", "Fish, bubbles and light from above",
       Letters("Chango-Regular", 104, ("#ffffff", "#bdf2ff"), shadow=(0, 6, "#021b38", .8)), Letters("VarelaRound-Regular", 38, ("#f2fdff",), shadow=(0, 2, "#021b38", .8)),
       Chosen("bar", "#ffa033", "#05223f", "none", "#ffe07a"), dim="#a6d6ea", panel="shade", tint="#011a35"),
    _s("industrial", "Industrial", "Steel plates, a slow fan and sparks",
       Letters("BlackOpsOne-Regular", 120, ("#f4f0ea", "#b5ada3"), upper=True, shadow=(0, 6, "#000000", .9)), Letters("BarlowCondensed-SemiBold", 46, ("#eee9e1",), upper=True, shadow=(0, 2, "#000000", .9)),
       Chosen("bar", "#ffb200", "#15110a", "none", "#ff5a1f"), dim="#aba295", panel="shade", shade=.8),
    _s("lava", "Lava Lamp", "Warm blobs that rise and sink",
       Letters("SpicyRice-Regular", 146, ("#ffe594", "#ff9440", "#ff4f8b"), shadow=(0, 6, "#22041e", .9)), Letters("Righteous-Regular", 38, ("#ffecdc",)),
       Chosen("bar", "#ff7a2f", "#2b0620", "none", "#ffe594"), dim="#cb97ba"),
    _s("haze", "Dream Haze", "Soft colours and lamps far out of focus",
       Letters("PoiretOne-Regular", 146, ("#ffffff",), "#ff9fd6", 14, outline=(1.7, "#ffffff")), Letters("Poppins-Medium", 36, ("#fff4fb",), shadow=(0, 2, "#170525", .7)),
       Chosen("glow", "#ffdcae", marker="dot", glow="#ff8f6a"), dim="#dcbce4", panel="shade", tint="#170525"),
    _s("liquid", "Liquid Light", "Oil and colour on a projector, 1967",
       Letters("Chicle-Regular", 172, ("#fff684", "#ffb02e"), outline=(7, "#2a0540")), Letters("Righteous-Regular", 38, ("#ffffff",)),
       Chosen("bar", "#ffd21f", "#2a0540", "none", "#ff5a9d"), dim="#cbb6ea", panel="glass", tint="#170326", shade=1.45),
    # -- signs and print
    _s("marquee", "Movie Marquee", "Black letters on a lit sign, and lamps that run round it",
       Letters("BungeeInline-Regular", 100, ("#fff2cc", "#ffc04d"), "#ff3d2e", 22, upper=True), Letters("BebasNeue-Regular", 51, ("#1b1a1e",)),
       Chosen("bar", "#d3132b", "#ffffff", "none", "#1b1a1e"), dim="#7a736c", panel="rails", title_box=(62, 52, 1130, 170), box=(130, 300, 975, 625), light=True),
    _s("departures", "Departures", "A board of clattering letters, and a plane taking off",
       Letters("BarlowCondensed-SemiBold", 104, ("#17140a",), upper=True), Letters("ShareTechMono-Regular", 43, ("#f7f4e9",), spacing=.09, upper=True),
       Chosen("bar", "#ffc61a", "#17140a", "none", "#ffffff"), dim="#a9a493", panel="board", title_box=(222, 66, 900, 118), box=(92, 236, 1050, 690), big=1.4),
    _s("deco", "Art Deco", "Golden rays over a city of the twenties",
       Letters("Limelight-Regular", 124, ("#fff3cd", "#e6bd62", "#bb8431")), Letters("Federo-Regular", 43, ("#f6e7c0",)),
       Chosen("bar", "#e8bd62", "#0a1216", "none", "#fff3cd"), dim="#a5946a", title_box=(130, 86, 1080, 160), box=(130, 268, 990, 630)),
    _s("comic", "Comic Book", "Dots, rays and a big bang",
       Letters("Bangers-Regular", 158, ("#fff04a", "#ffb01f"), upper=True, outline=(8, "#0e0b16"), shadow=(9, 11, "#0e0b16", 1.)), Letters("ComicNeue-Bold", 41, ("#17131f",)),
       Chosen("bar", "#e8222d", "#ffffff", "none", "#1f7ae0"), dim="#706b7e", panel="caption", light=True),
    _s("zine", "Punk Zine", "Cut out, glued down and photocopied",
       Letters("SpecialElite-Regular", 128, ("#ffffff",)), Letters("SpecialElite-Regular", 35, ("#151417",)),
       Chosen("bar", "#ff1f7a", "#ffffff", "none", "#ffe600"), dim="#6d6a66", panel="cuttings", title_box=(90, 40, 1130, 190), light=True),
    _s("blueprint", "Blueprint", "A cassette, drawn to scale",
       Letters("ArchitectsDaughter-Regular", 122, ("#ffffff",)), Letters("ArchitectsDaughter-Regular", 41, ("#ecf4ff",)),
       Chosen("glow", "#ffe45c", glow="#ffb52e", pressed="#ffffff"), dim="#adc9f4", panel="drawing", title_box=(124, 78, 1040, 168), box=(110, 268, 1010, 640)),
    _s("seventies", "Seventies", "Rounded stripes in orange, mustard and cream",
       Letters("Righteous-Regular", 128, ("#f6e0b4",), shadow=(5, 5, "#e0601f", 1.)), Letters("Righteous-Regular", 38, ("#f3dfb8",)), Chosen("bar", "#f2a93a", "#3b160f", "dot", "#f6e0b4"), dim="#c08a5a"),
    _s("ink", "Minimal Dark", "Big plain letters on slow, dark colours",
       Letters("BebasNeue-Regular", 176, ("#ffffff",), "", 0, .01), Letters("Barlow-SemiBold", 40, ("#c9ced9",)), Chosen("glow", "#ffffff", marker="slash", pressed="#ff7a90"), dim="#7a8294"),
    _s("paper", "Minimal Light", "Dark letters on soft paper colours",
       Letters("DMSerifDisplay-Regular", 146, ("#22242c",)), Letters("Barlow-SemiBold", 39, ("#4a4e5c",)), Chosen("glow", "#e2483d", marker="slash", pressed="#22242c"), dim="#9297a6", light=True),
    # -- from your mix, or your own
    _s("covers", "Cover Wall", "The covers of your songs drifting past",
       Letters("BebasNeue-Regular", 168, ("#ffffff",), "", 0, .01, shadow=(0, 4, "#000000", .7)), Letters("Barlow-SemiBold", 40, ("#e4e7ee",), shadow=(0, 2, "#000000", .8)),
       Chosen("bar", "#ffffff", "#101218", "none", "#ff7a90"), dim="#a3abbd", panel="shade", backdrop="covers"),
    _s("visuals", "From the Mix", "One of the mix's own visuals behind the menu",
       Letters("Audiowide-Regular", 112, ("#ffffff",), "#000000", 16, .01), Letters("Poppins-SemiBold", 36, ("#ffffff",), shadow=(0, 2, "#000000", .9)), Chosen("bar", "#ff5d73", "#ffffff", "none", "#ffffff"), dim="#b9bfcd",
       panel="glass", backdrop="visual"),
    _s("own", "My Own Background", "Your own picture or video",
       Letters("Poppins-SemiBold", 108, ("#ffffff",), "#000000", 14, 0), Letters("Poppins-SemiBold", 36, ("#ffffff",), shadow=(0, 2, "#000000", .9)), Chosen("bar", "#ff5d73", "#ffffff", "none", "#ffffff"), dim="#c3c8d4",
       panel="glass", backdrop="own"),
)}
# how the picker sorts them
GROUPS: dict[str, tuple[str, ...]] = {
    "Neon and retro": ("sunset", "plaza", "cyberpunk", "nightdrive", "mall", "citypop", "disco", "lasers", "neonsign", "y2k", "homepage", "arcade", "pocket", "space"),
    "Tapes, records and machines": ("cassette", "eighttrack", "reel", "vinyl", "cd", "boombox", "hifi", "radio", "jukebox", "vhs", "tvwall", "scope", "mainframe"),
    "Places and moods": ("liminal", "pools", "rain", "cabin", "haunted", "aurora", "aquarium", "industrial", "lava", "haze", "liquid"),
    "Signs and print": ("marquee", "departures", "deco", "comic", "zine", "blueprint", "seventies", "ink", "paper"),
    "From your mix, or your own": ("covers", "visuals", "own"),
}

# lettering that can be put on a background of your own: (name, title font, its size, font of the songs, its size, all capitals)
LETTERING = {
    "clean": ("Clean", "Poppins-SemiBold", 108, "Poppins-SemiBold", 36, False), "poster": ("Poster", "BebasNeue-Regular", 164, "Barlow-SemiBold", 40, False),
    "brush": ("Neon brush", "MrDafoe-Regular", 160, "Audiowide-Regular", 36, False), "marker": ("Marker pen", "PermanentMarker-Regular", 112, "PatrickHand-Regular", 46, False),
    "elegant": ("Elegant", "Italiana-Regular", 138, "Poppins-Medium", 35, False), "serif": ("Serif", "AbrilFatface-Regular", 122, "Barlow-SemiBold", 39, False),
    "retro": ("Seventies", "Righteous-Regular", 122, "Righteous-Regular", 37, False), "future": ("Future", "Michroma-Regular", 86, "TitilliumWeb-SemiBold", 40, False),
    "tube": ("Neon tubes", "Monoton-Regular", 122, "Audiowide-Regular", 35, False), "typed": ("Typewriter", "SpecialElite-Regular", 112, "SpecialElite-Regular", 38, False),
    "terminal": ("Terminal", "VT323-Regular", 170, "VT323-Regular", 52, True), "pixels": ("Pixels", "PressStart2P-Regular", 76, "PressStart2P-Regular", 24, True),
    "script": ("Neon script", "Sacramento-Regular", 190, "VarelaRound-Regular", 38, False), "deco": ("Art deco", "Limelight-Regular", 124, "Federo-Regular", 43, False),
    "stencil": ("Stencil", "BlackOpsOne-Regular", 118, "BarlowCondensed-SemiBold", 46, True), "comic": ("Comic", "Bangers-Regular", 156, "ComicNeue-Bold", 41, False),
    "spooky": ("Spooky", "Creepster-Regular", 162, "SpecialElite-Regular", 38, False), "groovy": ("Groovy", "Shrikhand-Regular", 122, "Righteous-Regular", 37, False),
    "sign": ("Shop sign", "Bungee-Regular", 88, "BarlowCondensed-SemiBold", 45, False), "winter": ("Storybook", "BerkshireSwash-Regular", 130, "Poppins-Medium", 36, False),
}
FREE = ("covers", "visuals", "own")              # the styles whose lettering and colour can be chosen


@dataclass
class Choice:
    """What was picked for the menu. It's kept with the project."""
    style: str = "sunset"
    title: str = ""                              # ("": the project's name)
    artists: bool = True                         # say who each song is by
    music: str = "song"                          # song (a part of the mix) | file | none
    music_song: int = 0                          # which song, counted from 1 (0: the app picks)
    music_file: str = ""
    picture: str = ""                            # your own background
    dim: int = 30                                # how much darker it's made, in %
    accent: str = "#ff5d73"
    letters: str = "clean"
    visual: str = ""                             # the visual behind "From the Mix" ("": the first song's)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Choice":
        c = cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})
        if c.style not in STYLES:
            c.style = "sunset"
        if c.letters not in LETTERING:
            c.letters = "clean"
        return c


def style_for(c: Choice) -> Style:
    """The style, with your own lettering and colour where they can be chosen."""
    s = STYLES[c.style]
    if c.style not in FREE:
        return s
    _, tf, ts, bf, bs, up = LETTERING[c.letters]
    dark_text = _luma(c.accent) > .6
    return replace(s, title=replace(s.title, font=tf, size=ts, upper=up), item=replace(s.item, font=bf, size=bs, upper=up),
                   chosen=replace(s.chosen, accent=c.accent, text="#101218" if dark_text else "#ffffff", pressed="#ffffff" if not dark_text else "#ff5d73"))


def _luma(c: str) -> float:
    r, g, b = _rgb(c)
    return (.299 * r + .587 * g + .114 * b) / 255


def _rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


# ------------------------------------------------------------------ what's on the pages
@dataclass
class Item:
    kind: str                        # play | songs | song | page
    text: str
    artist: str = ""
    to: int = 0                      # the song (from 0), or the page (from 0)
    box: tuple = (0, 0, 0, 0)        # x, y, width, height
    links: tuple = (0, 0, 0, 0)      # the items above, below, left and right of it
    align: str = "left"
    size: float = 1.0
    lines: tuple = ()                # of a song: its lines, each made of (words, "main" | "dim", how far from the left)


@dataclass
class Page:
    kind: str                        # main | songs
    items: list[Item] = field(default_factory=list)
    label: str = ""
    row: float = 0.0                 # how high a song of one line is


def lay_out(st: Style, songs: list[tuple[str, str]], artists: bool = True, measure=None) -> list[Page]:
    """The main menu, and as many pages of songs as it takes. songs: (title, artist).
    measure(the song, the height of a row, its width, the most height there is) -> (its lines, its height, how big its letters
    are): a long title takes several lines. Without it every song has one."""
    x, y, w, h = st.box
    two = len(songs) > 45                        # a long mix: two columns
    if two:
        x, w = (min(x, 130), W - 2 * min(x, 130)) if st.align == "left" else (345, W - 690)
    rows, cols = (7, 2) if two else (9 if st.key != "jukebox" else 8, 1)
    pages = []
    mid = y + h * .42
    step = 124 if st.panel != "strips" else 134
    a = Item("play", "Play All", box=(x, mid - step, min(w, 900) if st.align == "left" else w, step), links=(1, 1, 0, 0), align=st.align, size=st.big)
    b = Item("songs", "Song Select", to=1, box=(x, mid, a.box[2], step), links=(0, 0, 1, 1), align=st.align, size=st.big)
    pages.append(Page("main", [a, b]))
    cw = (w - 40 * (cols - 1)) / cols
    foot = 74                                    # room for the buttons below
    for top in (0, 30 if st.panel != "window" else 0):               # (and for "1 / 3" above, if there are several pages)
        space = h - foot - 14 - top
        row_h = space / rows
        filled, used = [[[]]], 0.0               # pages of columns of songs
        for j, (title, artist) in enumerate(songs):
            it = Item("song", title, artist if artists else "", j)
            tall = row_h
            if measure:
                it.lines, tall, it.size = measure(it, row_h, cw, space)
            col = filled[-1][-1]
            if col and (used + tall > space + .5 or len(col) >= rows):
                if len(filled[-1]) < cols:
                    filled[-1].append([])
                else:
                    filled.append([[]])
                col, used = filled[-1][-1], 0.0
            it.box = (x + (len(filled[-1]) - 1) * (cw + 40), y + top + used, cw, tall)
            col.append(it)
            used += tall
        if len(filled) == 1:
            break
    count = len(filled)
    for p, columns in enumerate(filled):
        items = [it for col in columns for it in col]
        n = len(items)
        starts = [sum(len(col) for col in columns[:c]) for c in range(len(columns))]
        for c, col in enumerate(columns):
            other = [(starts[k] + j, it) for k in range(len(columns)) if k != c for j, it in enumerate(columns[k])]
            for r, it in enumerate(col):
                mid = it.box[1] + it.box[3] / 2
                side = min(other, key=lambda o: abs(o[1].box[1] + o[1].box[3] / 2 - mid))[0] if other else starts[c] + r
                it.links = (starts[c] + r - 1 if r else None, starts[c] + r + 1 if r + 1 < len(col) else None, side, side)
        nav = [("Previous", p)] if p else []
        nav += [("Main Menu", 0)]
        nav += [("Next", p + 2)] if p + 1 < count else []
        nw = min(400, w / 3 - 8)
        for k, (text, to) in enumerate(nav):
            slot = {"Previous": 0, "Main Menu": 1, "Next": 2}[text] if count > 1 else 0
            al = ("left", "center", "right")[slot] if count > 1 else st.align
            bx = x + (w - nw) * slot / 2 if count > 1 else x if al == "left" else x + (w - nw) / 2
            items.append(Item("page", text, to=to, box=(bx, y + h - foot, nw, foot), align=al,
                              links=(None, None, n + (k - 1) % len(nav), n + (k + 1) % len(nav))))
        lowest = [s + len(col) - 1 for s, col in zip(starts, columns)]
        for j, it in enumerate(items):           # up from the top row, and down from the bottom one: to the line below the songs, and back
            up, down, left, right = it.links
            if it.kind == "song":
                home = n + (len(nav) // 2 if len(nav) > 1 else 0)
                it.links = (home if up is None else up, home if down is None else down, left, right)
            else:
                it.links = (lowest[-1] if it.align == "right" and len(lowest) > 1 else lowest[0], 0, left, right)
        pages.append(Page("songs", items, f"{p + 1} / {count}" if count > 1 else "", row_h))
    return pages


# ------------------------------------------------------------------ drawing
_FONTS: dict[str, str] = {}


def load_fonts() -> None:
    """Make the lettering known to Qt (once; needs a QGuiApplication)."""
    if _FONTS:
        return
    from PySide6.QtGui import QFontDatabase, QGuiApplication
    if QGuiApplication.instance() is None:       # (from the command line)
        import os
        import sys
        if sys.platform != "win32":              # (on Windows only the usual way knows the fonts for Korean and the like)
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        load_fonts.app = QGuiApplication([])     # type: ignore[attr-defined]
    for f in sorted((assets() / "fonts").glob("*.ttf")):
        n = QFontDatabase.addApplicationFont(str(f))
        fam = QFontDatabase.applicationFontFamilies(n) if n >= 0 else []
        _FONTS[f.stem] = fam[0] if fam else ""


def _font(name: str, size: float):
    from PySide6.QtGui import QFont
    load_fonts()
    f = QFont(_FONTS.get(name) or "Arial")
    for end, weight in (("SemiBold", QFont.Weight.DemiBold), ("Medium", QFont.Weight.Medium), ("Bold", QFont.Weight.Bold)):
        if name.endswith(end):
            f.setWeight(weight)
            break
    f.setPixelSize(max(4, round(size)))
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setStyleStrategy(QFont.StyleStrategy.PreferOutline)
    return f


def _words(text: str, look: Letters, size: float, width: float | None = None):
    """-> (the letters' outline, starting at 0, 0 on the line they stand on; how wide they are)"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QFontMetricsF, QPainterPath
    f = _font(look.font, size)
    if look.spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, look.spacing * size)
    fm = QFontMetricsF(f)
    t = text.upper() if look.upper else text
    if width is not None and fm.horizontalAdvance(t) > width:
        t = fm.elidedText(t, Qt.TextElideMode.ElideRight, width)
    path = QPainterPath()
    path.addText(0, 0, f, t)
    return path, fm.horizontalAdvance(t) - look.spacing * size


def _gradient(colours, top: float, bottom: float):
    from PySide6.QtGui import QBrush, QColor, QLinearGradient
    if len(colours) == 1:
        return QBrush(QColor(colours[0]))
    g = QLinearGradient(0, top, 0, bottom)
    for k, c in enumerate(colours):
        g.setColorAt(k / (len(colours) - 1), QColor(c))
    return QBrush(g)


def _light(p, path, colour: str, size: float, strength: float = 1.0) -> None:
    """Light around a shape: its outline, blurred at a quarter of the size."""
    from PIL import Image, ImageFilter
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    t = p.worldTransform()
    sx, sy = max(.05, t.m11()), max(.05, t.m22())
    r = path.boundingRect().adjusted(-3 * size, -3 * size, 3 * size, 3 * size)
    k = .25 if min(sx, sy) > .5 else .5
    w, h = max(2, math.ceil(r.width() * sx * k)), max(2, math.ceil(r.height() * sy * k))
    m = QImage(w, h, QImage.Format.Format_Grayscale8)
    m.fill(0)
    q = QPainter(m)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.scale(w / r.width(), h / r.height())
    q.translate(-r.left(), -r.top())
    q.fillPath(path, Qt.GlobalColor.white)
    q.end()
    a = np.frombuffer(m.constBits(), np.uint8).reshape(h, m.bytesPerLine())[:, :w]
    im = Image.fromarray(a.copy())
    s = size * h / r.height()
    b = np.asarray(im.filter(ImageFilter.GaussianBlur(s * .45)), np.float32) + np.asarray(im.filter(ImageFilter.GaussianBlur(s * 1.1)), np.float32) * .9
    b = np.clip(b * strength, 0, 255)
    c = QColor(colour)
    out = np.empty((h, w, 4), np.uint8)
    for i, v in enumerate((c.blue(), c.green(), c.red())):
        out[..., i] = b * v / 255
    out[..., 3] = b
    img = QImage(out.tobytes(), w, h, 4 * w, QImage.Format.Format_ARGB32_Premultiplied)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(r, img, QRectF(0, 0, w, h))


def _letter(p, path, look: Letters, fill=None, glow: str | None = None, glow_size: float | None = None) -> None:
    """Draw letters in their style (the painter already stands where they go)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainterPath, QPen
    r = path.boundingRect()
    g, gs = look.glow if glow is None else glow, look.glow_size if glow_size is None else glow_size
    if look.shadow:
        x, y, c, a = look.shadow
        c = QColor(c)
        c.setAlphaF(a)
        p.fillPath(path.translated(x, y), c)
    if g and gs:
        _light(p, path, g, gs)
    if look.split:
        for x, c in ((-4, "#ff2f6a"), (4, "#19e3ff")):
            c = QColor(c)
            c.setAlphaF(.75)
            p.fillPath(path.translated(x * max(.5, look.size / 130), 0), c)
    if look.outline:
        pen = QPen(QColor(look.outline[1]), look.outline[0] * 2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.strokePath(path, pen)
    p.fillPath(path if isinstance(path, QPainterPath) else path, _gradient(fill or look.fill, r.top(), r.bottom()))


def _marker(kind: str, size: float):
    """A small sign beside the chosen item, standing on the line at 0, 0."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainterPath
    m = QPainterPath()
    s = size
    if kind == "arrow":
        m.moveTo(0, -.66 * s); m.lineTo(.50 * s, -.36 * s); m.lineTo(0, -.06 * s); m.closeSubpath()
    elif kind == "dot":
        m.addEllipse(QRectF(.08 * s, -.52 * s, .32 * s, .32 * s))
    elif kind == "slash":
        m.addRect(QRectF(.14 * s, -.80 * s, .14 * s, .96 * s))
    elif kind == "star":
        for k in range(10):
            r, a = (.30 if k % 2 == 0 else .125) * s, math.pi * k / 5
            (m.lineTo if k else m.moveTo)(.26 * s + r * math.sin(a), -.36 * s - r * math.cos(a))
        m.closeSubpath()
    return m


_MIDDLE: dict[str, float] = {}


def _middle(font: str) -> float:
    """Half the height of a font's capitals, as a part of its size: how far below the middle of a line its letters stand."""
    if font not in _MIDDLE:
        h = _words("H", Letters(font, 200, ()), 200)[0].boundingRect()
        _MIDDLE[font] = min(.55, max(.2, -(h.top() + h.bottom()) / 2 / 200))
    return _MIDDLE[font]


def _flaps_for(c: str) -> int:
    """How many flaps of a departures board a letter takes."""
    import unicodedata
    return 0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1


def _belongs(word: str, n: int) -> bool:
    """Does letter n stay with the one before it (an accent, or a part of an emoji)?"""
    import unicodedata
    return bool(unicodedata.combining(word[n])) or word[n] in "\u200d\ufe0f" or word[n - 1] == "\u200d"


class Menu:
    """A disc's menu, ready to be drawn. Painters must be scaled so that the whole picture is 1920 x 1080."""

    def __init__(self, choice: Choice, songs: list[tuple[str, str]], name: str = "", compact: int = 0):
        """compact (for a mix with so many songs that a Blu-ray player couldn't hold all their pictures): 1 takes the
        light away from round the letters and keeps what's behind a song as short as its words, 2 and 3 make the letters
        smaller too, 4 and 5 leave out the artists, and from 6 on
        they're smaller still. Only from 10 on, with many hundreds of songs, are long titles cut short."""
        load_fonts()
        self.choice, self.style = choice, style_for(choice)
        if compact:
            self.style = replace(self.style, item=replace(self.style.item, size=self.style.item.size * SMALLER[min(compact, 9)], glow="", glow_size=0))
        self.compact = compact
        self.title = (choice.title or name or "My Mixtape").strip()
        self.songs = songs
        self.two = len(songs) > 45
        self._metrics: dict = {}
        self.pages = lay_out(self.style, songs, choice.artists and compact < 4, self._measure)
        self.row = self.pages[-1].row
        xs = [i.box[0] for g in self.pages for i in g.items]
        ends = [i.box[0] + i.box[2] for g in self.pages for i in g.items]
        self.area = (min(xs), self.style.box[1], max(ends) - min(xs), self.style.box[3])

    # -- what doesn't change
    def static(self, p) -> None:
        """What every page has: the title and what's behind the words."""
        from PySide6.QtGui import QPainter
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.style.backdrop in ("own", "visual") and self.choice.dim > 0:       # your picture, or a visual, made darker
            p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0, min(100, self.choice.dim) * 255 // 100))
        getattr(self, "_" + (self.style.panel or "plain"))(p)
        self._title(p)
        p.restore()

    def _title(self, p) -> None:
        if self.style.key == "zine":
            return self._ransom(p)
        st = self.style
        x, y, w, h = st.title_box
        look = st.title
        size = look.size
        path, width = _words(self.title, look, size)
        lines = [self.title]
        if width > w and " " in self.title and width > 1.25 * w:       # two lines, broken where they're about as long
            words = self.title.split()
            best = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
            lines = [" ".join(words[:best]), " ".join(words[best:])]
            size = min(size, h * .60)
        made = [_words(t, look, size) for t in lines]
        k = min(1.0, w / max(1.0, *[max(m[1], m[0].boundingRect().width()) for m in made]))
        if k < 1:                                                  # smaller, and only if that would be tiny is it cut short
            size *= max(.34, k)
            made = [_words(t, look, size, w if k < .34 else None) for t in lines]
        look = replace(look, size=size, glow_size=look.glow_size * size / st.title.size)
        box = [m[0].boundingRect() for m in made]
        step = size * .98
        total = -box[0].top() + step * (len(made) - 1) + max(0.0, box[-1].bottom())
        base = y + (h - total) / 2 - box[0].top()
        for (path, _), r in zip(made, box):
            at = x - r.left() if st.align == "left" else x + (w - r.width()) / 2 - r.left()
            p.save()
            p.translate(at, base)
            _letter(p, path, look)
            p.restore()
            base += step

    def _ransom(self, p) -> None:
        """The title in letters cut out of newspapers."""
        import random
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QPolygonF
        x, y, w, h = self.style.title_box
        rnd = random.Random(self.title)
        fonts = ("AbrilFatface-Regular", "BebasNeue-Regular", "SpecialElite-Regular", "Righteous-Regular", "BowlbyOne-Regular", "DMSerifDisplay-Regular", "BlackOpsOne-Regular", "Poppins-SemiBold", "Limelight-Regular")
        papers = (("#f3efe4", "#17161a"), ("#17161a", "#f7f3ea"), ("#ff1f7a", "#ffffff"), ("#e4dccb", "#17161a"), ("#ffe600", "#17161a"), ("#ffffff", "#c4142c"), ("#cfd4d8", "#17161a"))
        words, last = [], ""
        for word in self.title.split():
            made = []
            for ch in word:
                font = rnd.choice([f for f in fonts if f != last])
                last = font
                k = rnd.uniform(.90, 1.10)
                path, _ = _words(ch.upper() if rnd.random() < .72 else ch, Letters(font, 100, ()), 100 * k)
                made.append((path, path.boundingRect(), rnd.choice(papers), rnd.uniform(-7, 7), [rnd.uniform(-3, 3) for _ in range(8)], rnd.uniform(-5, 5)))
            words.append(made)

        def wide(some) -> float:
            return sum(sum(max(24.0, m[1].width()) + 23 for m in word) for word in some) + 42 * (len(some) - 1)
        lines = [words]
        if len(words) > 1 and wide(words) > 1.15 * w:
            best = min(range(1, len(words)), key=lambda k: max(wide(words[:k]), wide(words[k:])))
            lines = [words[:best], words[best:]]
        k = min(1.0, w / max(wide(line) for line in lines), h / (118 * len(lines)))
        p.save()
        p.translate(x, y + h / 2 - 118 * k * len(lines) / 2)
        p.scale(k, k)
        for row, line in enumerate(lines):
            at = 0.0
            for word in line:
                for path, r, (paper, ink), turn, j, drop in word:
                    cw = max(24.0, r.width()) + 23
                    top, bottom = min(-80.0, r.top()) - 9, max(6.0, r.bottom()) + 9
                    p.save()
                    p.translate(at + cw / 2, row * 118 + 94 + drop)
                    p.rotate(turn)
                    q = QPolygonF([QPointF(-cw / 2 + j[0], top + j[1]), QPointF(cw / 2 + j[2], top + j[3]), QPointF(cw / 2 + j[4], bottom + j[5]), QPointF(-cw / 2 + j[6], bottom + j[7])])
                    self._shape(p, q.translated(5, 7), QColor(0, 0, 0, 130))
                    self._shape(p, q, QColor(paper))
                    p.fillPath(path.translated(-r.center().x(), 0), QColor(ink))
                    p.restore()
                    at += cw
                at += 42
        p.restore()

    @staticmethod
    def _shape(p, polygon, colour) -> None:
        from PySide6.QtGui import QPainterPath
        o = QPainterPath()
        o.addPolygon(polygon)
        o.closeSubpath()
        p.fillPath(o, colour)

    @staticmethod
    def _write(p, text: str, look: Letters, x: float, y: float, align: str = "left", turn: float = 0.0) -> float:
        """Small print: its line starts, has its middle, or ends at x, y. -> how wide it is"""
        path, w = _words(text, look, look.size)
        p.save()
        p.translate(x, y)
        if turn:
            p.rotate(turn)
        p.translate({"left": 0.0, "center": -w / 2, "right": -w}[align], 0)
        _letter(p, path, look)
        p.restore()
        return w

    def _around(self, m: float = 34):
        from PySide6.QtCore import QRectF
        x, y, w, h = self.area
        return QRectF(x - m, y - m * .7, w + 2 * m, h + m * 1.5)

    def _plain(self, p) -> None:
        if self.two and not self.style.light:
            self._shade(p)

    def _shade(self, p) -> None:
        """Darker on the side the words are on."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient
        end = W if self.two else 1330
        g = QLinearGradient(0, 0, end, 0)
        for at, a in ((0, .62), (.55, .50), (1, .42 if self.two else 0)):
            c = QColor(self.style.tint)
            c.setAlphaF(min(.92, a * (max(1.2, self.style.shade) if self.two else self.style.shade)))
            g.setColorAt(at, c)
        p.fillRect(QRectF(0, 0, end, H), g)

    def _glass(self, p) -> None:
        from PySide6.QtGui import QColor, QPainterPath, QPen
        r, a = QPainterPath(), self._around()
        if self.style.key in ("tvwall", "liquid"):                 # (so much going on that the title needs it too)
            a.setTop(34)
        r.addRoundedRect(a, 26, 26)
        c = QColor("#0a0b12" if self.style.tint == "#05040c" else self.style.tint)
        c.setAlphaF(min(.92, .56 * self.style.shade))
        p.fillPath(r, c)
        e = QColor("#ffffff")
        e.setAlphaF(.16)
        p.strokePath(r, QPen(e, 2))

    def _window(self, p) -> None:
        """A window of a computer of the nineties."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient
        r = self._around(30)
        r.setTop(r.top() - 62)
        shadow = QColor("#2a0a4a")
        shadow.setAlphaF(.28)
        p.fillRect(r.translated(14, 16), shadow)

        def raised(q, up=True, face="#d9d2e6"):
            p.fillRect(q, QColor(face))
            light, dark = ("#ffffff", "#7d7391") if up else ("#7d7391", "#ffffff")
            p.fillRect(QRectF(q.left(), q.top(), q.width(), 4), QColor(light))
            p.fillRect(QRectF(q.left(), q.top(), 4, q.height()), QColor(light))
            p.fillRect(QRectF(q.left(), q.bottom() - 4, q.width(), 4), QColor(dark))
            p.fillRect(QRectF(q.right() - 4, q.top(), 4, q.height()), QColor(dark))
        raised(r)
        bar = QRectF(r.left() + 9, r.top() + 9, r.width() - 18, 48)
        g = QLinearGradient(bar.left(), 0, bar.right(), 0)
        for at, c in ((0, "#7a2fc4"), (.55, "#e0439f"), (1, "#36c6d8")):
            g.setColorAt(at, QColor(c))
        p.fillRect(bar, g)
        look = Letters("VT323-Regular", 40, ("#ffffff",), spacing=.02)
        p.save()
        p.translate(bar.left() + 16, bar.bottom() - 13)
        _letter(p, _words("mixtape.exe", look, 40)[0], look)
        p.restore()
        for k, sign in enumerate(("x", "o", "_")):
            q = QRectF(bar.right() - 43 - k * 44, bar.top() + 6, 38, 36)
            raised(q)
            m = Letters("VT323-Regular", 34, ("#2a1a4a",))
            path = _words(sign, m, 34)[0]
            b = path.boundingRect()
            p.save()
            p.translate(q.center().x() - b.center().x(), q.center().y() - (b.center().y() if sign != "_" else b.center().y() - 6))
            _letter(p, path, m)
            p.restore()
        raised(QRectF(r.left() + 14, bar.bottom() + 8, r.width() - 28, r.bottom() - bar.bottom() - 22), False, "#fbf7ff")

    def _card(self, p) -> None:
        """The paper card of a cassette."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor
        x, y, w, h = self.area
        r = QRectF(x - 52, 66, w + 104, H - 66 - 62)
        c = QColor("#2a1030")
        c.setAlphaF(.30)
        p.save()
        if not self.two:
            p.translate(r.center())
            p.rotate(-.7)
            p.translate(-r.center())
        p.fillRect(r.translated(12, 16), c)
        p.fillRect(r, QColor("#fbf6ea"))
        for k, col in enumerate(("#f25463", "#ffa53f", "#ffd458", "#1fa9ad")):
            p.fillRect(QRectF(r.left(), r.top() + k * 7, r.width(), 7), QColor(col))
        p.restore()
        c = QColor("#4a78b8")
        c.setAlphaF(.33)
        songs = next(g for g in self.pages if g.kind == "songs")
        rows = sorted({round(i.box[1] + i.box[3], 1) for i in songs.items if i.kind == "song"})
        if rows:
            step = self.row
            n = round((y + h - 74 - 14 - y) / step)
            first = songs.items[0].box[1]
            for k in range(n + 1):
                p.fillRect(QRectF(r.left() + 6, first + k * step, r.width() - 12, 2), c)

    def _strips(self, p) -> None:
        self._plain(p)

    def _display(self, p) -> None:
        """The dark glass of a stereo's display."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPen, QRadialGradient
        r = self._around(40)
        o = QPainterPath()
        o.addRoundedRect(r.adjusted(-12, -12, 12, 12), 20, 20)
        g = QLinearGradient(0, r.top() - 12, 0, r.bottom() + 12)
        g.setColorAt(0, QColor("#55585f")); g.setColorAt(.5, QColor("#202227")); g.setColorAt(1, QColor("#c9ccd2"))
        p.fillPath(o, g)
        i = QPainterPath()
        i.addRoundedRect(r, 12, 12)
        p.fillPath(i, QColor("#03100f"))
        g = QRadialGradient(r.center(), r.width() * .7)
        a, b = QColor("#0c4a44"), QColor("#03100f")
        a.setAlphaF(.75); b.setAlphaF(0)
        g.setColorAt(0, a); g.setColorAt(1, b)
        p.fillPath(i, g)
        c = QColor("#000000")
        c.setAlphaF(.20)
        for k in range(int(r.height() // 6)):
            p.fillRect(QRectF(r.left(), r.top() + k * 6, r.width(), 2), c)
        p.strokePath(i, QPen(QColor("#000000"), 3))

    def _osd(self, p) -> None:
        """What a video recorder writes on the screen."""
        self._plain(p)
        look = Letters("VT323-Regular", 66, ("#ffffff",), upper=True, shadow=(4, 4, "#000040", .6))
        path, w = _words("Play", look, 66)
        p.save()
        p.translate(W - 130 - 66 - w, 146)
        _letter(p, path, look)
        p.translate(w + 24, 0)
        _letter(p, _marker("arrow", 74), look)
        p.restore()
        path, w = _words("SP   0:00:00", look, 66)
        p.save()
        p.translate(W - 130 - w, H - 86)
        _letter(p, path, look)
        p.restore()

    def _camcorder(self, p) -> None:
        """The corners of a camcorder's viewfinder."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QPen
        self._shade(p)
        c = QColor("#fdf6d8")
        c.setAlphaF(.75)
        p.setPen(QPen(c, 4))
        for sx in (0, 1):
            for sy in (0, 1):
                x, y = (W - 62 if sx else 62), (H - 48 if sy else 48)
                dx, dy = (-58 if sx else 58), (-58 if sy else 58)
                p.drawLine(QPointF(x, y), QPointF(x + dx, y))
                p.drawLine(QPointF(x, y), QPointF(x, y + dy))
        p.setPen(QPen(QColor(0, 0, 0, 0)))
        p.setBrush(QColor("#ff3b30"))
        p.drawEllipse(QPointF(W - 236, 106), 13, 13)
        look = Letters("VT323-Regular", 60, ("#fdf6d8",))
        p.save()
        p.translate(W - 206, 124)
        _letter(p, _words("REC", look, 60)[0], look)
        p.restore()

    def _table(self, p) -> None:
        """A page of 1998: a table with a thick frame."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor
        self._plain(p)
        r = self._around(26)
        r.setTop(r.top() - 60)

        def bevel(q, t, up):
            a, b = ("#f4f4f4", "#6c6c6c") if up else ("#6c6c6c", "#f4f4f4")
            p.fillRect(q, QColor("#c0c0c0"))
            for k in range(t):
                p.fillRect(QRectF(q.left() + k, q.top() + k, q.width() - 2 * k, 1.5), QColor(a)); p.fillRect(QRectF(q.left() + k, q.top() + k, 1.5, q.height() - 2 * k), QColor(a))
                p.fillRect(QRectF(q.left() + k, q.bottom() - k - 1.5, q.width() - 2 * k, 1.5), QColor(b)); p.fillRect(QRectF(q.right() - k - 1.5, q.top() + k, 1.5, q.height() - 2 * k), QColor(b))
        bevel(r, 5, True)
        top = QRectF(r.left() + 12, r.top() + 12, r.width() - 24, 52)
        bevel(top.adjusted(-3, -3, 3, 3), 3, False)
        p.fillRect(top, QColor("#7a1f9c"))
        self._write(p, "Welcome to my homepage!!!", Letters("ComicNeue-Bold", 36, ("#ffffff",)), top.center().x(), top.bottom() - 14, "center")
        body = QRectF(r.left() + 12, top.bottom() + 10, r.width() - 24, r.bottom() - top.bottom() - 22)
        bevel(body.adjusted(-3, -3, 3, 3), 3, False)
        p.fillRect(body, QColor("#04042e"))
        if not self.two:
            at = 960 + .54 * 1080
            self._write(p, "You are visitor number", Letters("ComicNeue-Bold", 33, ("#ffffff",)), at, 664, "center")
            w = self._write(p, "Sign my guestbook!", Letters("ComicNeue-Bold", 36, ("#7aa2ff",)), at, 832, "center")
            p.fillRect(QRectF(at - w / 2, 839, w, 3), QColor("#7aa2ff"))
            self._write(p, "Best viewed at 800 x 600", Letters("ComicNeue-Bold", 27, ("#b9b9d8",)), at, 888, "center")

    def _programs(self, p) -> None:
        """The numbers on the lamps of an 8-track player."""
        if not self.two:
            for k in range(4):
                self._write(p, str(k + 1), Letters("BowlbyOne-Regular", 50, ("#fff3d6",), shadow=(0, 2, "#2a0c02", .6)), 960 + 1080 * (.408 + .118 * k), 236, "center")

    def _dial(self, p) -> None:
        """The numbers on a radio's dial."""
        if not self.two:
            x, y, r = 960 + .56 * 1080, 540 - .055 * 1080, .285 * 1080 * .70
            look = Letters("Federo-Regular", 39, ("#2a0c02",))
            for k, n in enumerate(("55", "60", "70", "80", "100", "120", "140", "160")):
                a = -2.30 + 4.60 * k / 7
                self._write(p, n, look, x + r * math.sin(a), y - r * math.cos(a) + 13, "center")

    def _readout(self, p) -> None:
        """What an oscilloscope is set to."""
        self._plain(p)
        look = Letters("ShareTechMono-Regular", 29, ("#3fae74",))
        if not self.two:
            for text, x in (("CH1 0.5V", 1200), ("CH2 0.5V", 1378), ("M 2.0ms", 1556), ("X-Y", 1748)):
                self._write(p, text, look, x, 104)

    def _rails(self, p) -> None:
        """The rails a cinema's letters stand on, and its name on the tall sign."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor
        x, y, w, h = self.area
        left, right = (116, 1804) if self.two else (99, 1134)
        first = self.pages[1].items[0].box[1] + self.row / 2 + self.style.item.size * _middle(self.style.item.font) + 5
        for k in range(int((y + h - 4 - first) // self.row) + 1):           # (right under each line's letters)
            at = first + k * self.row
            p.fillRect(QRectF(left, at, right - left, 2), QColor("#cfc8bb"))
            p.fillRect(QRectF(left, at + 2, right - left, 2), QColor("#ffffff"))
        if not self.two:
            look = Letters("Limelight-Regular", 98, ("#fffaf0", "#ffe3a8"), "#ff7a2a", 14)
            for k, c in enumerate("MIXTAPE"):
                self._write(p, c, look, 960 + .58 * 1080, 352 + 90 * k, "center")

    def _board(self, p) -> None:
        """The departures board: a black case with a yellow sign on top."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPen
        x, y, w, h = self.area
        r = QRectF(x - 32, 46, w + 64, y + h - 46 + 24)
        o = QPainterPath()
        o.addRoundedRect(r, 14, 14)
        p.fillPath(o.translated(10, 14), QColor(0, 0, 0, 110))
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor("#3a3c43")); g.setColorAt(1, QColor("#26272c"))
        p.fillPath(o, g)
        p.strokePath(o, QPen(QColor("#4a4c54"), 3))
        sign = QPainterPath()
        sign.addRoundedRect(QRectF(r.left() + 16, r.top() + 16, r.width() - 32, 126), 7, 7)
        p.fillPath(sign, QColor("#ffc61a"))
        plane = QPainterPath()                                     # (seen from above, on its way up to the right)
        for k, (a, b) in enumerate(((0, -50), (5, -42), (6, -16), (46, 14), (46, 24), (6, 11), (4, 36), (17, 46), (17, 53), (0, 48))):
            (plane.lineTo if k else plane.moveTo)(a, b)
        for a, b in ((-17, 53), (-17, 46), (-4, 36), (-6, 11), (-46, 24), (-46, 14), (-6, -16), (-5, -42)):
            plane.lineTo(a, b)
        plane.closeSubpath()
        p.save()
        p.translate(r.left() + 84, r.top() + 79)
        p.rotate(45)
        p.fillPath(plane, QColor("#17140a"))
        p.restore()

    def _caption(self, p) -> None:
        """A comic's caption box, and the sound of the bang."""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QPainterPath, QPen
        r = self._around(30)
        o = QPainterPath()
        o.addRect(r)
        p.fillPath(o.translated(16, 18), QColor("#0e0b16"))
        p.fillPath(o, QColor("#fffdf4"))
        pen = QPen(QColor("#0e0b16"), 8)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.strokePath(o, pen)
        if not self.two:
            look = Letters("Bangers-Regular", 178, ("#ff3b30", "#c40f1f"), outline=(8, "#0e0b16"), shadow=(7, 9, "#0e0b16", 1.))
            self._write(p, "BOOM!", look, 960 + .53 * 1080, 540 - .035 * 1080 + 62, "center", -9)

    def _frost(self, p) -> None:
        """A pane of milky glass."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainterPath
        r = self._around(34)
        o = QPainterPath()
        o.addRoundedRect(r, 30, 30)
        p.fillPath(o.translated(0, 12), QColor(16, 60, 120, 50))
        p.fillPath(o, QColor(255, 255, 255, 226))
        for k, c in enumerate(("#ff5f8f", "#ffb02e", "#19b7c9")):
            p.fillRect(QRectF(r.left() + 40 + 62 * k, r.top(), 50, 10), QColor(c))

    def _dialog(self, p) -> None:
        """The box a small game speaks in: everything is made of dots of 7.5."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor
        d = 7.5
        r = self._around(30)
        r = QRectF(round(r.left() / d) * d, round(r.top() / d) * d, round(r.width() / d) * d, round(r.height() / d) * d)
        dark, light = QColor("#0e2b16"), QColor("#bfcc48")
        for k, c in ((0, dark), (1, light), (2, dark), (3, light)):
            q = r.adjusted(k * d, k * d, -k * d, -k * d)
            p.fillRect(q.adjusted(d, 0, -d, 0), c)
            p.fillRect(q.adjusted(0, d, 0, -d), c)

    def _cuttings(self, p) -> None:
        pass

    def _drawing(self, p) -> None:
        """The measures and the small print of a technical drawing."""
        self._plain(p)
        if self.two:
            return
        look = Letters("ArchitectsDaughter-Regular", 30, ("#ffffff",))
        at = 960 + .525 * 1080
        self._write(p, "100.4", look, at, 184, "center")
        self._write(p, "63.8", look, 960 + .221 * 1080 + 10, 400, "center", -90)
        self._write(p, "No. 90  -  Compact Cassette", replace(look, size=34), at, 889, "center")
        for k, text in enumerate(("Scale 1:1", "Type II", "Side A")):
            self._write(p, text, replace(look, size=27), 960 + 1080 * (.525 + .176 * (k - 1)), 960, "center")

    # -- what can be chosen
    def heading(self, p, page: int) -> None:
        """Which page of songs this is (when there are several)."""
        from PySide6.QtGui import QPainter
        g = self.pages[page]
        if not g.label:
            return
        st = self.style
        window, strips = st.panel == "window", st.panel == "strips"
        look = replace(st.item, fill=("#ffffff" if window else "#f0c9a0" if strips else "#b9b5ad" if st.panel == "cuttings" else st.dim,), glow="", glow_size=0)
        size = 40 if window else st.item.size * .82
        path, w = _words(g.label, look, size)
        x, y, aw, _ = self.area
        r = self._around(30)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(*((r.right() - 175 - w, r.top() - 62 + 44) if window else (x + aw - w - 24, y + {"dialog": 27, "table": 23, "rails": 24, "caption": 24}.get(st.panel, 16))))
        _letter(p, path, look)
        p.restore()

    def _width(self, text: str, what: str, size: float) -> float:
        """How wide words are; on a departures board: how many flaps they take."""
        if self.style.panel == "board":
            return sum(map(_flaps_for, text))
        from PySide6.QtGui import QFont, QFontMetricsF
        look = self.style.item
        size *= .80 if what == "dim" else 1
        fm = self._metrics.get(size)
        if fm is None:
            f = _font(look.font, size)
            if look.spacing:
                f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, look.spacing * size)
            fm = self._metrics[size] = QFontMetricsF(f)
        return fm.horizontalAdvance(text.upper() if look.upper else text) - look.spacing * size

    def _places(self, it: Item, width: float, size: float) -> tuple[float, float, float, float]:
        """Of a song's words, from the left of its box: (where its number ends, where the words begin), how much room they
        have, and how far the lines after the first go in."""
        st = self.style
        pad = 26 if st.chosen.kind in ("bar", "pen") else 46 if st.chosen.marker != "none" else 0
        col = size * (1.35 if len(self.songs) < 100 else 1.9) * (1.5 if st.item.font == "PressStart2P-Regular" else 1)
        left = pad + col + size * .12
        room = width - left - (20 if st.chosen.kind != "glow" else 6) - (20 if st.panel == "cuttings" else 0)
        return pad + col - size * .30, left, room, size * .75

    def _line_step(self, size: float, row: float) -> float:
        """From one line of a song to the next: on ruled paper and on a board, a whole row."""
        if self.style.panel in ("card", "rails", "board") and self.compact < 6 and size >= self.style.item.size * .99:
            return row
        return size * (1.55 if self.style.item.font == "PressStart2P-Regular" or self.style.panel == "board" else 1.16)

    def _measure(self, it: Item, row: float, width: float, most: float):
        """For lay_out(): a song's lines, how high they are together, and how big the letters are."""
        k = 1.0
        while True:
            size = self.style.item.size * k
            if self.style.panel == "board":
                n = self._across(size, width)
                room, indent = n - len(str(len(self.songs))) - 1, 1
            else:
                _, _, room, indent = self._places(it, width, size)
            if self.compact > 9:                                   # (the last way out: one line, cut short)
                return (((it.text, "main", 0.0),),), row, k
            lines = self._break(it, room, indent, size)
            step = self._line_step(size, row)
            tall = row * len(lines) if step == row else max(row, len(lines) * step + size * (.95 if self.style.panel == "strips" else .45))
            if len(lines) == 1:
                tall = row
            if tall <= most or k < .15:
                return lines, min(tall, most), k
            k *= .88                                               # (a title longer than a page: smaller)

    def _break(self, it: Item, room: float, indent: float, size: float) -> tuple:
        """A song's lines: artist and title side by side if they fit, or else the title below the artist, or else broken
        wherever a line is full. Nothing is ever left out."""
        def wide(text, what):
            return self._width(text, what, size)
        title, artist = " ".join(it.text.split()), " ".join(it.artist.split())
        board = self.style.panel == "board"
        a, t = wide(artist, "dim") if artist else 0, wide(title, "main")
        if not artist:
            if t <= room:
                return (((title, "main", 0.0),),)
        else:
            at = int(room * .40) if board else a + size * .75      # (on a board the titles have a column of their own)
            if a <= (at - 1 if board else at) and at + t <= room:
                return (((artist, "dim", 0.0), (title, "main", at)),)
            if a <= room and t <= room - indent:
                return ((artist, "dim", 0.0),), ((title, "main", 0.0),)
        lines, at = [[]], 0.0                                      # at: where the line's last words begin
        for what, words in (("dim", artist.split()), ("main", title.split())):
            for word in words:
                line = lines[-1]
                full = room - (indent if len(lines) > 1 else 0)
                if line and line[-1][1] == what and at + wide(line[-1][0] + " " + word, what) <= full:
                    line[-1][0] += " " + word
                    continue
                if line and line[-1][1] != what:
                    x = at + wide(*line[-1][:2]) + (2 if board else size * .75)
                    if x + wide(word, what) <= full:
                        line.append([word, what, x])
                        at = x
                        continue
                if line:
                    lines.append([])
                    full = room - indent
                at = 0.0
                while wide(word, what) > full and len(word) > 1:   # (a word longer than a line, or no spaces, as in Japanese)
                    n = 1
                    while n < len(word) and (wide(word[:n + 1], what) <= full or _belongs(word, n)):
                        n += 1
                    if n >= len(word):
                        break
                    lines[-1].append([word[:n], what, 0.0])
                    lines.append([])
                    word, full = word[n:], room - indent
                lines[-1].append([word, what, 0.0])
        return tuple(tuple(tuple(part) for part in line) for line in lines)

    def _parts(self, it: Item):
        """An item's words: [(outline, x, y, "main" | "dim")], the box around them, how big they are, and the line the first
        ones stand on."""
        from PySide6.QtCore import QRectF
        st = self.style
        size = st.item.size * it.size
        x, y, w, h = it.box
        if st.panel == "board":
            return self._on_flaps(it)
        if st.panel == "cuttings":                                 # (stuck on by hand)
            x += (0, 13, 4, 20, 8, 1, 17, 6, 11)[(it.to if it.kind == "song" else 3) % 9]
        step = self._line_step(size, self.row)
        base = y + h / 2 + size * _middle(st.item.font) - step * (max(1, len(it.lines)) - 1) / 2
        pad = 26 if st.chosen.kind in ("bar", "pen") else 46 if st.chosen.marker != "none" else 0
        if it.kind == "page":
            size *= .92
        parts = []
        if it.kind == "song":
            end, left, room, indent = self._places(it, w, size)
            num, nw = _words(str(it.to + 1), st.item, size)
            parts.append((num, x + end - nw, base, "dim"))
            for k, line in enumerate(it.lines):
                for text, what, at in line:
                    look = replace(st.item, glow="", glow_size=0) if what == "dim" else st.item
                    path, _ = _words(text, look, size * (.80 if what == "dim" else 1), min(room, CUT[min(self.compact - 10, 6)]) if self.compact > 9 else None)
                    parts.append((path, x + left + (indent if k else 0) + at, base + k * step, what))
        else:
            path, tw = _words(it.text, st.item, size)
            if tw > w - 2 * pad:                                   # (never cut short: smaller)
                size *= (w - 2 * pad) / tw
                path, tw = _words(it.text, st.item, size)
            at = x + pad if it.align == "left" else x + (w - tw) / 2 if it.align == "center" else x + w - pad - tw
            parts.append((path, at, base, "main"))
        box = QRectF()
        for path, px, py, _ in parts:
            box = box.united(path.boundingRect().translated(px, py))
        return parts, box, size, base

    def _flap(self, size: float) -> float:
        """How wide a flap is for letters of this size."""
        from PySide6.QtGui import QFontMetricsF
        st = self.style
        if "flap" not in self._metrics:
            self._metrics["flap"] = QFontMetricsF(_font(st.item.font, 200)).horizontalAdvance("0") / 200 + st.item.spacing
        return self._metrics["flap"] * size

    def _across(self, size: float, width: float) -> int:
        """How many flaps a row of songs has."""
        return int(width // self._flap(size * (.82 if self.two else 1)))

    def _flaps(self, it: Item):
        """The little flaps an item stands on: [the boxes of each row], how big the letters are, and from one to the next"""
        from PySide6.QtCore import QRectF
        st = self.style
        x, y, w, h = it.box
        size = st.item.size * it.size * (.92 if it.kind == "page" else .82 if self.two and it.kind == "song" else 1)
        n, rows = len(it.text) + 2, max(1, len(it.lines))
        if it.kind == "song":
            n = self._across(st.item.size * it.size, w)
            if self.compact:                                       # (no more than its words need)
                need = max(at + (1 if k else 0) + self._width(text, what, size) for k, line in enumerate(it.lines) for text, what, at in line)
                if self.compact > 9:
                    need = min(need, int(CUT[min(self.compact - 10, 6)] / self._flap(size)))
                n = min(n, len(str(len(self.songs))) + 2 + int(need))
        elif n * self._flap(size) > w:
            size *= w / (n * self._flap(size))
        cw, step = self._flap(size), h / rows
        tall = min(step - 7, size * 1.32)
        left = x if it.align == "left" else x + (w - n * cw) / (2 if it.align == "center" else 1)
        return [[QRectF(left + k * cw + 1.3, y + (r + .5) * step - tall / 2, cw - 2.6, tall) for k in range(n)] for r in range(rows)], size, cw

    def _on_flaps(self, it: Item):
        """_parts() for a departures board: one letter on every flap (two for a Chinese, Japanese or Korean one)."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainterPath
        st = self.style
        rows, size, cw = self._flaps(it)
        down = size * _middle(st.item.font)
        parts = []

        def put(text, r, k, what):
            cells = rows[r]
            whole = QPainterPath()
            for n, c in enumerate(text):
                room = _flaps_for(c)
                if k + room > len(cells):                          # (only where titles are cut short)
                    break
                if n + 1 < len(text) and k + room + _flaps_for(text[n + 1]) > len(cells):
                    c = "."
                path, wide = _words(c, st.item, size)
                whole.addPath(path.translated((k + room / 2) * cw - wide / 2, 0) if room else path.translated((k - .5) * cw - wide / 2, 0))
                k += room
            parts.append((whole, cells[0].left() - 1.3, cells[0].center().y() + down, what))
        if it.kind == "song":
            digits = len(str(len(self.songs)))
            put(str(it.to + 1).rjust(digits), 0, 0, "dim")
            for r, line in enumerate(it.lines):
                for text, what, at in line:
                    put(text, r, digits + 1 + (1 if r else 0) + int(at), what)
        else:
            put(it.text, 0, 1, "main")
        box = QRectF()
        for cells in rows:
            box = box.united(cells[0]).united(cells[-1])
        return parts, box, size, rows[0][0].center().y() + down

    def _bar_of(self, it: Item, box):
        """The bar behind a chosen item, and the shape it has."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainterPath
        x, y, w, h = it.box
        st = self.style
        wide = it.kind == "song" and not self.compact and st.chosen.kind == "bar" and st.panel != "strips"
        one = min(h - 8, st.item.size * it.size * 1.5)             # (a bar of one line, which sets how round it is)
        tall = min(h - 8, one + (max(1, len(it.lines)) - 1) * self._line_step(st.item.size * it.size, self.row))
        r = QRectF(x + 4 if wide else box.left() - 22, y + h / 2 - tall / 2, w - 8 if wide else box.width() + 44, tall)
        b = QPainterPath()
        if st.panel == "board":
            for c in sum(self._flaps(it)[0], []):
                b.addRoundedRect(c, 3, 3)
        elif st.panel == "cuttings":                               # a strip cut out with scissors, never quite straight
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QPolygonF
            r = QRectF(box.left() - 16, r.top(), box.width() + 34, r.height())
            j = [((it.to * 7 + 3 * k + len(it.text) * 5) % 9 - 4) * .9 for k in range(6)]
            b.addPolygon(QPolygonF([QPointF(r.left() + j[0], r.top() + j[1]), QPointF(r.right() + j[2], r.top() + j[3]), QPointF(r.right() + j[4] * 1.6, r.bottom() - j[1]), QPointF(r.left() - j[5], r.bottom() + j[3])]))
            b.closeSubpath()
        elif st.key == "cyberpunk":                                  # a cut corner
            k = one * .38
            b.moveTo(r.left(), r.top()); b.lineTo(r.right(), r.top()); b.lineTo(r.right(), r.bottom() - k); b.lineTo(r.right() - k, r.bottom())
            b.lineTo(r.left(), r.bottom()); b.closeSubpath()
        elif st.key in ("vhs", "plaza", "hifi", "homepage", "pocket", "scope", "mainframe", "tvwall", "industrial", "marquee", "comic", "deco"):
            b.addRect(r)
        else:
            q = one * (.5 if st.key in ("y2k", "seventies", "lava", "liquid", "aquarium", "citypop", "pools") else .22)
            b.addRoundedRect(r, q, q)
        return b

    def _strip(self, p, it: Item, state: str) -> None:
        """A jukebox's title strip."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainterPath
        x, y, w, h = it.box
        w = w if it.kind != "page" else w - 24
        r = QRectF(x + (0 if it.kind != "page" else 12), y + 6, w, h - 12)
        if it.kind in ("play", "songs"):
            r = QRectF(x + w * .2, y + 14, w * .6, h - 28)
        elif it.kind == "song" and self.compact:
            _, box, size, _ = self._parts(it)
            tall = size * (1.64 if self.compact < 6 else 1.4) + (len(it.lines) - 1) * self._line_step(size, self.row)
            r = QRectF(x, y + h / 2 - tall / 2, min(w, box.right() - x + (24 if self.compact < 6 else 12)), tall)
        face = {"normal": "#fdf3da", "chosen": self.style.chosen.accent, "pressed": self.style.chosen.pressed}[state]
        o = QPainterPath()
        o.addRoundedRect(r, 10, 10)
        p.fillPath(o, QColor("#c4242c"))
        i = QPainterPath()
        i.addRoundedRect(r.adjusted(5, 5, -5, -5), 7, 7)
        p.fillPath(i, QColor(face))

    def item(self, p, page: int, k: int, state: str = "normal") -> None:
        from PySide6.QtGui import QColor, QPainter
        it, st = self.pages[page].items[k], self.style
        ch = st.chosen
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        parts, box, size, base = self._parts(it)
        look = replace(st.item, size=size)
        lit = ch.pressed if state == "pressed" else ch.accent
        main, dim = None, (st.dim,)
        if st.panel == "strips":
            self._strip(p, it, state)
            main = None if state == "normal" else (ch.text,)
            dim = dim if state == "normal" else (ch.text,)
        elif st.panel in ("board", "cuttings"):
            on = state != "normal"
            text = "#17140a" if _luma(lit) > .5 else "#ffffff"
            main, dim = ((text,), (text,)) if on else (None, dim)
            if st.panel == "board":
                self._draw_flaps(p, it, lit if on else "#17181b")
            else:
                bar = self._bar_of(it, box)
                p.fillPath(bar.translated(5, 6), QColor(0, 0, 0, 120))
                p.fillPath(bar, QColor(lit if on else "#f1ede2"))
        elif state != "normal":
            if ch.kind == "bar":
                bar = self._bar_of(it, box)
                p.fillPath(bar, QColor(lit))
                text = ch.text if abs(_luma(lit) - _luma(ch.text)) > .3 else "#101218" if _luma(lit) > .5 else "#ffffff"
                look = replace(look, glow="", glow_size=0, shadow=(), split=False)
                main = dim = (text,)
            elif ch.kind == "pen":
                bar = self._bar_of(it, box)
                p.fillPath(bar, QColor(lit))
                main = dim = (ch.text,)
            else:
                main, dim = (lit,), (lit,)
                look = replace(look, glow=ch.glow or lit, glow_size=max(8.0, look.glow_size * 1.3) * it.size ** .5) if not st.light and st.item.font != "PressStart2P-Regular" and st.key != "ink" and not self.compact else look
        for path, x, y, what in parts:
            p.save()
            p.translate(x, y)
            some = look if what == "main" else replace(look, shadow=look.shadow, glow="" if state == "normal" else look.glow, split=False)
            _letter(p, path, some, main if what == "main" else dim)
            p.restore()
        if st.panel == "board":                                    # the gap between the halves of a flap
            from PySide6.QtCore import QRectF
            for c in sum(self._flaps(it)[0], []):
                p.fillRect(QRectF(c.left(), c.center().y() - .8, c.width(), 1.6), QColor(0, 0, 0, 170 if state == "normal" else 90))
        if state != "normal" and ch.marker != "none" and ch.kind == "glow":
            m = self._marker_at(it, box, size, base)
            _letter(p, m, replace(look, glow_size=look.glow_size), (lit,))
        p.restore()

    def _draw_flaps(self, p, it: Item, colour: str) -> None:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainterPath
        low = QColor(colour).darker(118)
        for c in sum(self._flaps(it)[0], []):
            o = QPainterPath()
            o.addRoundedRect(c, 3, 3)
            p.fillPath(o, QColor(colour))
            half = QPainterPath()
            half.addRect(QRectF(c.left(), c.center().y(), c.width(), c.height()))
            p.fillPath(o.intersected(half), low)

    def _marker_at(self, it: Item, box, size, base):
        m = _marker(self.style.chosen.marker, size)
        x = box.left() - size * .95 if it.kind != "song" else it.box[0] + 2
        return m.translated(x, base + (size * -.06 if self.style.item.font == "PressStart2P-Regular" else 0))

    # -- for a DVD
    def overlay(self, page: int, w: int, h: int, squeeze: bool = False) -> np.ndarray:
        """What the player lays over a page for the chosen item, as numbers 0..3 (see overlay_colours)."""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter
        ch = self.style.chosen

        def mask(draw) -> np.ndarray:
            m = QImage(w, h, QImage.Format.Format_Grayscale8)
            m.fill(0)
            q = QPainter(m)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            if squeeze:                          # (shown on a narrow screen: three quarters as high, in the middle)
                q.translate(0, h // 8)
                q.scale(1, .75)
            q.scale(w / W, h / H)
            draw(q)
            q.end()
            return np.frombuffer(m.constBits(), np.uint8).reshape(h, m.bytesPerLine())[:, :w].astype(np.int32)
        items = self.pages[page].items

        def words(q):
            for it in items:
                for path, x, y, _ in self._parts(it)[0]:
                    q.fillPath(path.translated(x, y), Qt.GlobalColor.white)

        def signs(q):
            for it in items:
                parts, box, size, base = self._parts(it)
                if ch.kind == "glow" and ch.marker != "none":
                    q.fillPath(self._marker_at(it, box, size, base), Qt.GlobalColor.white)

        def bars(q):
            for it in items:
                if self.style.panel == "strips":
                    x, y, bw, bh = it.box
                    from PySide6.QtCore import QRectF
                    r = QRectF(x + 5, y + 11, bw - 10, bh - 22) if it.kind == "song" else QRectF(x + 17, y + 11, bw - 34, bh - 22) if it.kind == "page" else QRectF(x + bw * .2 + 5, y + 19, bw * .6 - 10, bh - 38)
                    q.fillRect(r, Qt.GlobalColor.white)
                else:
                    q.fillPath(self._bar_of(it, self._parts(it)[1]), Qt.GlobalColor.white)
        t = mask(words)
        if ch.kind == "glow":
            a = np.maximum(t, mask(signs))
            return ((a * 3 + 127) // 255).astype(np.uint8)
        b = mask(bars)
        out = np.where(b >= 128, np.where(t >= 170, 1, np.where(t >= 85, 2, 3)), 0)
        return out.astype(np.uint8)

    def overlay_colours(self) -> tuple[list[tuple[int, int, int]], list[tuple], list[tuple]]:
        """-> (colours, for the chosen item: (colour, how solid 0-15) for 0..3, the same for a pressed one)"""
        ch = self.style.chosen
        back = "#ffffff" if self.style.light else "#101018"

        def set_for(lit: str, first: int):
            if ch.kind == "glow":
                return [lit], [(0, 0), (first, 5), (first, 10), (first, 15)]
            text = ch.text if abs(_luma(lit) - _luma(ch.text)) > .3 else "#101218" if _luma(lit) > .5 else "#ffffff"
            a, b = _rgb(lit), _rgb(text)
            half = "#%02x%02x%02x" % tuple((x + y) // 2 for x, y in zip(a, b))
            return [lit, text, half], [(0, 0), (first + 1, 15), (first + 2, 15), (first, 15)]
        c1, m1 = set_for(ch.accent, 1)
        c2, m2 = set_for(ch.pressed, 1 + len(c1))
        return [_rgb(back)] + [_rgb(c) for c in c1 + c2], m1, m2

    def button_box(self, page: int, k: int) -> tuple[float, float, float, float]:
        """Where a DVD player shows the overlay for an item (x1, y1, x2, y2)."""
        it = self.pages[page].items[k]
        x, y, w, h = it.box
        _, box, size, _ = self._parts(it)
        left, right = min(x, box.left() - size * 1.1), max(x + w if it.kind == "song" else 0, box.right() + 26)
        if self.style.panel == "strips" or self.style.chosen.kind != "glow":
            left, right = min(left, box.left() - 26), max(right, box.right() + 26)
            if it.kind != "song":
                left, right = max(x - 24, left), min(max(x + w, box.right() + 26), right) if it.align != "center" or it.kind == "page" else x + w
        return max(0.0, left), y + 1, min(W - 1.0, right), y + h - 1


def picture(draw, w: int, h: int) -> np.ndarray:
    """What draw(painter) draws, as (h, w, 4) red, green, blue, how solid (not multiplied)."""
    from PySide6.QtGui import QImage, QPainter
    m = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    m.fill(0)
    p = QPainter(m)
    p.scale(w / W, h / H)
    draw(p)
    p.end()
    m = m.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(m.constBits(), np.uint8).reshape(h, m.bytesPerLine())[:, :w * 4].reshape(h, w, 4).copy()
