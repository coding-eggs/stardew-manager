"""Locate one Windows game installation without traversing Steam libraries."""
import os
from pathlib import Path
from string import ascii_uppercase


STEAM_GAME = Path('steamapps', 'common', 'Stardew Valley')
LIBRARY_GAME = 'SteamLibrary' / STEAM_GAME
GAME_EXE = 'Stardew Valley.exe'
SMAPI_EXE = 'StardewModdingAPI.exe'


def drive_roots():
    if os.name != 'nt':
        return
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for bit, letter in enumerate(ascii_uppercase):
        if mask & (1 << bit):
            yield Path(letter + ':\\')


def candidates():
    for root in drive_roots():
        yield root / LIBRARY_GAME
    # Steam's built-in library is normally inside its Program Files directory.
    programs = os.environ.get('ProgramFiles(x86)')
    if programs:
        yield Path(programs) / 'Steam' / STEAM_GAME


def find_game():
    override = os.environ.get('SDV_GAME', '').strip()
    if override:
        # Never redirect an explicitly selected installation to another drive.
        return Path(override).resolve()
    for folder in candidates():
        try:
            if (folder / GAME_EXE).is_file() or (folder / SMAPI_EXE).is_file():
                return folder.resolve()
        except OSError:
            # An offline volume or inaccessible library must not hide later ones.
            continue
    return None
