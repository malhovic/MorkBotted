from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from morkbotted.numeric import validate_sqlite_integer


RESOURCE_FIELDS = ("hp", "max_hp", "omens", "powers", "silver")
RESOURCE_MINIMUMS = {
    "hp": 0,
    "max_hp": 1,
    "omens": 0,
    "powers": 0,
    "silver": 0,
}
RESOURCE_LABELS = {
    "hp": "HP",
    "max_hp": "Maximum HP",
    "omens": "Omens",
    "powers": "Powers",
    "silver": "Silver",
}


class ResourceCharacter(Protocol):
    hp: int
    max_hp: int
    omens: int
    powers: int
    silver: int


def validate_resource_values(values: Mapping[str, int]) -> None:
    for field_name, minimum in RESOURCE_MINIMUMS.items():
        if field_name not in values:
            continue
        value = values[field_name]
        validate_sqlite_integer(value)
        if value < minimum:
            label = RESOURCE_LABELS[field_name]
            raise ValueError(f"{label} cannot be below {minimum}.")

    if "hp" in values and "max_hp" in values and values["hp"] > values["max_hp"]:
        raise ValueError("Current HP cannot exceed maximum HP.")


def validate_resource_update(character: ResourceCharacter, field_name: str, value: int) -> None:
    if field_name not in RESOURCE_MINIMUMS:
        raise ValueError(f"Unknown resource field '{field_name}'.")
    validate_sqlite_integer(value)
    minimum = RESOURCE_MINIMUMS[field_name]
    if value < minimum:
        raise ValueError(f"{RESOURCE_LABELS[field_name]} cannot be below {minimum}.")

    # Existing databases can contain historical values that predate validation.
    # Validate only the edited field, and enforce the HP relationship only when
    # its counterpart is already independently valid. This lets players repair
    # legacy values one at a time without normalizing unrelated data.
    if field_name == "hp" and character.max_hp >= RESOURCE_MINIMUMS["max_hp"] and value > character.max_hp:
        raise ValueError("Current HP cannot exceed maximum HP.")
    if field_name == "max_hp" and character.hp >= RESOURCE_MINIMUMS["hp"] and character.hp > value:
        raise ValueError("Current HP cannot exceed maximum HP.")


def set_character_resource(character: ResourceCharacter, field_name: str, value: int) -> int:
    validate_resource_update(character, field_name, value)
    setattr(character, field_name, value)
    return value


def adjust_character_resource(character: ResourceCharacter, field_name: str, delta: int) -> int:
    if field_name not in RESOURCE_MINIMUMS:
        raise ValueError(f"Unknown resource field '{field_name}'.")
    return set_character_resource(character, field_name, getattr(character, field_name) + delta)
