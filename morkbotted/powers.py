from __future__ import annotations

import random

from morkbotted.character import Character
from morkbotted.security import escape_discord_text
from morkbotted.resources import set_character_resource


def roll_daily_powers(character: Character, roller: random.Random | None = None) -> int:
    rng = roller or random
    return max(0, character.presence + rng.randint(1, 4))


def power_status_text(character: Character) -> str:
    return (
        f"**{escape_discord_text(character.name)}** has `{character.powers}` Power use(s) recorded. "
        f"Daily formula: `d4 {character.presence:+d}` from Presence, minimum 0."
    )


def apply_power_action(character: Character, action: str, amount: int | None = None) -> str:
    normalized = action.casefold().strip()
    if normalized in {"", "status", "show"}:
        return power_status_text(character)
    if normalized in {"roll", "daily", "newday", "new-day"}:
        set_character_resource(character, "powers", roll_daily_powers(character))
        return f"Daily Powers rolled: `{character.powers}`. {power_status_text(character)}"
    if normalized in {"set", "record"}:
        if amount is None:
            raise ValueError("Give the number of Power uses to record.")
        set_character_resource(character, "powers", amount)
        return power_status_text(character)
    raise ValueError("Use `status`, `roll`, or `set`.")
