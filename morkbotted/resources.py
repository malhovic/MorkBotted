from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol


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
        if value < minimum:
            label = RESOURCE_LABELS[field_name]
            raise ValueError(f"{label} cannot be below {minimum}.")

    if "hp" in values and "max_hp" in values and values["hp"] > values["max_hp"]:
        raise ValueError("Current HP cannot exceed maximum HP.")


def character_resource_values(character: ResourceCharacter) -> dict[str, int]:
    return {field_name: getattr(character, field_name) for field_name in RESOURCE_FIELDS}


def set_character_resource(character: ResourceCharacter, field_name: str, value: int) -> int:
    if field_name not in RESOURCE_MINIMUMS:
        raise ValueError(f"Unknown resource field '{field_name}'.")
    values = character_resource_values(character)
    values[field_name] = value
    validate_resource_values(values)
    setattr(character, field_name, value)
    return value


def adjust_character_resource(character: ResourceCharacter, field_name: str, delta: int) -> int:
    if field_name not in RESOURCE_MINIMUMS:
        raise ValueError(f"Unknown resource field '{field_name}'.")
    return set_character_resource(character, field_name, getattr(character, field_name) + delta)
