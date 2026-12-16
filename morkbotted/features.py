from __future__ import annotations

import random

from morkbotted.character import Character, ClassFeature, selector_matches_feature
from morkbotted.security import escape_discord_text


def find_selected_feature(character: Character, query: str) -> ClassFeature | None:
    normalized = query.strip()
    if not normalized:
        return None
    return next(
        (
            feature
            for feature in character.selected_class_features()
            if selector_matches_feature(normalized, feature)
        ),
        None,
    )


def use_character_feature(
    character: Character,
    query: str,
    roller: random.Random | None = None,
) -> str:
    feature = find_selected_feature(character, query)
    if feature is None:
        raise ValueError("That feature is not selected on the active character.")

    if feature.name.casefold() == "book of boiling blood":
        rng = roller or random
        slayer_count = rng.randint(1, 2)
        obedience_roll = rng.randint(1, 6)
        if obedience_roll <= 4:
            outcome = "The summoned Berserker-Slayer(s) fight alongside you for this battle."
        else:
            outcome = "The summoned Berserker-Slayer(s) turn on you and try to destroy the book."
        return (
            f"Book of Boiling Blood summons `d2({slayer_count})` Berserker-Slayer(s); "
            f"obedience roll: `d6({obedience_roll})`. {outcome} "
            "Make this roll only after the enemy fails its DR12 test and the Berserker-Slayers appear."
        )

    return (
        f"{escape_discord_text(feature.name)}: {escape_discord_text(feature.description)} "
        "No additional automated activation roll is defined yet."
    )
