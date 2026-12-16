from __future__ import annotations

import random

from morkbotted.character import Character, ClassFeature, ClassTemplate, Companion

NAME_TABLE = [
    "Aerg-Tval", "Agn", "Arvant", "Belsum", "Belum", "Brint", "Borda", "Daeru",
    "Eldar", "Felban", "Gotven", "Graft", "Grin", "Grittr", "Haeru", "Hargha",
    "Harmug", "Jotna", "Karg", "Karva", "Katla", "Keftar", "Klort", "Kratar",
    "Kutz", "Kvetin", "Lygan", "Margar", "Merkari", "Nagl", "Niduk", "Nifehl",
    "Prugl", "Qillnach", "Risten", "Svind", "Theras", "Therg", "Torvul", "Torn",
    "Urm", "Urvarg", "Vagal", "Vatan", "Von", "Vrakh", "Vresi", "Wemut",
]

GEAR_CARRY = [
    "Nothing but your own bad decisions",
    "Nothing but your own bad decisions",
    "Backpack (holds 7 normal-sized items)",
    "Sack (holds 10 normal-sized items)",
    "Small wagon",
    "Donkey",
]

GEAR_TABLE_ONE = [
    "Rope (30 feet)",
    "Presence + 4 torches",
    "Lantern with oil for Presence + 6 hours",
    "Magnesium strip",
    "Random unclean scroll",
    "Sharp needle",
    "Medicine chest (Presence + 4 uses)",
    "Metal file and lockpicks",
    "Bear trap",
    "Bomb",
    "Bottle of red poison (d4 doses)",
    "Silver crucifix",
]

GEAR_TABLE_TWO = [
    "Life elixir (d4 doses)",
    "Random sacred scroll",
    "Small but vicious dog",
    "d4 monkeys that ignore but love you",
    "Exquisite perfume worth 25s",
    "Toolbox",
    "Heavy chain (15 feet)",
    "Grappling hook",
    "Shield",
    "Crowbar",
    "Lard",
    "Tent",
]

TERRIBLE_TRAITS = [
    "Endlessly aggravated", "Inferiority complex", "Problems with authority", "Loud mouth",
    "Cruel", "Egocentric", "Nihilistic", "Prone to substance abuse", "Conflicted", "Shrewd",
    "Vindictive", "Cowardly", "Lazy", "Suspicious", "Ruthless", "Worried", "Bitter",
    "Deceitful", "Wasteful", "Arrogant",
]

BROKEN_BODIES = [
    "Staring manic gaze", "Covered in blasphemous tattoos", "Rotting face hidden by a mask",
    "Missing three toes and walks with a limp", "Starved, gaunt, and pale",
    "One hand replaced with a rusting hook (d6 damage)", "Decaying teeth",
    "Hauntingly beautiful and unnervingly clean", "Hands caked with sores",
    "Cataracts spreading through both eyes", "Long tangled hair with a resident cockroach",
    "Broken, crushed ears", "Juddering and stuttering from nerve damage or stress",
    "Corpulent, ravenous, and drooling", "One hand lacks a thumb and index finger",
    "Red, swollen alcoholic's nose", "Resting maniac face", "Chronic, foul-smelling athlete's foot",
    "A freshly slashed eye hidden by a patch", "Cracked black nails ready to fall off",
]

BAD_HABITS = [
    "Obsessively collects small sharp stones", "Tests every blade on their own flesh",
    "Cannot stop drinking once they start", "Gambling addict who must bet every day",
    "Cannot tolerate criticism", "Cannot get to the point or finish a story",
    "Treats a carried skull as their best friend", "Picks their nose until it bleeds",
    "Laughs at and then explains their own jokes", "Constantly announces and explains their nihilism",
    "Inveterate bug eater", "Dresses more extravagantly as stress increases",
    "Constantly coughs, snorts, spits, and swallows", "Pyromaniac",
    "Loses important items and forgets vital facts", "Insecure shit-stirrer who talks about whoever just left",
    "Stutters when lying", "Giggles at the worst possible moments",
    "Whistles while hiding and denies doing it", "Makes jewelry from the teeth of the dead",
]

TROUBLING_TALES = [
    "Pursued for manslaughter with a bounty on your head.",
    "Deep in debt, with the debt passing to increasingly ruthless collectors.",
    "Possess a rare and highly sought-after item.",
    "Bear a cursed wound that never heals.",
    "Had a secret affair with royalty and still possess proof.",
    "Escaped a cult and now see its agents everywhere.",
    "Killed and replaced the person whose identity you now use.",
    "Banished and disowned for deeds no one will name.",
    "Deserted after witnessing a massacre and are hunted by former comrades.",
    "Very recently murdered a close relative.",
    "Miscalibrated a puzzle cube and awakened something below.",
    "Evil creatures are drawn to the scent of your spoor.",
    "A metal shard inches toward your heart, with a small chance of killing you each day.",
    "Violence drove you into the wilderness, where the trees now whisper to you.",
    "Cursed to share other people's nightmares, so you sleep far from everyone.",
    "At permanent war with all corvids and carry a sling for that purpose.",
    "Dreamed of a forgotten underground temple and now understand insects and worms.",
    "A golem tracks you because of an agreement erased from your memory.",
    "You accept that your fate is to burn or be burned.",
    "Your flesh heals twice as fast while your companions heal twice as slowly.",
]

WEAPONS = {
    4: ["Femur d4", "Staff d4", "Shortsword d4", "Knife d4"],
    6: ["Femur d4", "Staff d4", "Shortsword d4", "Knife d4", "Warhammer d6", "Sword d6"],
    8: ["Femur d4", "Staff d4", "Shortsword d4", "Knife d4", "Warhammer d6", "Sword d6", "Bow d6 (ammunition abstracted)", "Flail d8"],
    10: ["Femur d4", "Staff d4", "Shortsword d4", "Knife d4", "Warhammer d6", "Sword d6", "Bow d6 (ammunition abstracted)", "Flail d8", "Crossbow d8 (ammunition abstracted)", "Zweihander d10"],
}

ARMOR = {
    2: ["No armor", "Light armor"],
    4: ["No armor", "Light armor", "Medium armor", "Heavy armor"],
}

CLASS_RULES = {
    "classless": {"silver": (2, 6, 10), "omens": (1, 2), "hp_die": 8, "weapon_die": 10, "armor_die": 4, "raw_mods": {}, "feature_picks": {}},
    "fanged-deserter": {"silver": (2, 6, 10), "omens": (1, 2), "hp_die": 10, "weapon_die": 10, "armor_die": 4, "raw_mods": {"strength": 2, "agility": -1, "presence": -1}, "feature_picks": {"special_item": 1}},
    "gutterborn-scum": {"silver": (1, 6, 10), "omens": (1, 2), "hp_die": 6, "weapon_die": 6, "armor_die": 2, "raw_mods": {"strength": -2}, "feature_picks": {"specialty": 1}},
    "esoteric-hermit": {"silver": (1, 6, 10), "omens": (1, 4), "hp_die": 4, "weapon_die": 4, "armor_die": 2, "raw_mods": {"presence": 2, "strength": -2}, "feature_picks": {"special_feature": 1}},
    "wretched-royalty": {"silver": (4, 6, 10), "omens": (1, 2), "hp_die": 6, "weapon_die": 8, "armor_die": 4, "armor_options": ("No armor", "Light armor", "Medium armor"), "raw_mods": {}, "feature_picks": {"royal_relic": 2}},
    "heretical-priest": {"silver": (3, 6, 10), "omens": (1, 4), "hp_die": 8, "weapon_die": 8, "armor_die": 4, "raw_mods": {"presence": 2, "strength": -2}, "feature_picks": {"holy_item": 1}},
    "occult-herbmaster": {"silver": (2, 6, 10), "omens": (1, 2), "hp_die": 6, "weapon_die": 6, "armor_die": 2, "raw_mods": {"toughness": 2, "strength": -2}, "feature_picks": {"decoction": 2}},
    "cursed-skinwalker": {"silver": (2, 6, 10), "omens": (1, 2), "hp_die": 8, "weapon_die": 6, "armor_die": 2, "raw_mods": {"presence": -2, "strength": 1, "toughness": 1}, "feature_picks": {"beast_form": 1}},
    "dead-gods-prophet": {"silver": (1, 6, 5), "omens": (1, 3), "hp_die": 4, "weapon_die": 4, "armor_die": 2, "raw_mods": {"presence": 2, "toughness": -2}, "feature_picks": {"gift": 2}},
    "pale-one": {"silver": (1, 6, 10), "omens": (1, 4), "hp_die": 6, "weapon_die": 6, "armor_die": 2, "raw_mods": {"agility": 1, "presence": 1, "toughness": -2}, "feature_picks": {"blessing": 1}},
    "forlorn-philosopher": {"silver": (1, 6, 10), "omens": (1, 4), "hp_die": 4, "weapon_die": 6, "armor_die": 2, "raw_mods": {"presence": 2, "strength": -2}, "feature_picks": {"philosopher_asset": 1}},
    "dire-hunter": {"silver": (1, 6, 10), "omens": (1, 2), "hp_die": 6, "weapon_die": 10, "armor_die": 2, "raw_mods": {"agility": 1, "presence": 1, "strength": -2}, "feature_picks": {"mantle": 1, "arcane_effect": 2}},
}

DEAD_GOD_NAME_PARTS = (
    ("Acrophoe", "Elioch", "Ekk", "Ghzat", "Gnost", "Häil", "Kvera", "Malais", "Varkka", "Öde"),
    ("of Blood", "of Death", "of Decay", "of Flies", "of Impotence", "of Panic", "of Rot", "of Rust", "of Unease", "of the Flesh"),
    ("Beacon", "Bearer", "Bride", "Child", "Herald", "King", "Lady", "Prince", "Queen", "Song"),
)


def supports_random_generation(class_template: ClassTemplate) -> bool:
    return class_template.slug in CLASS_RULES


def _roll(num: int, sides: int, roller: random.Random | None = None) -> int:
    rng = roller or random
    return sum(rng.randint(1, sides) for _ in range(num))


def _to_modifier(total: int) -> int:
    if total <= 4:
        return -3
    if total <= 6:
        return -2
    if total <= 8:
        return -1
    if total <= 12:
        return 0
    if total <= 14:
        return 1
    if total <= 16:
        return 2
    return 3


def _roll_ability(
    raw_adjustment: int = 0,
    *,
    drop_lowest: bool = False,
    roller: random.Random | None = None,
) -> int:
    rng = roller or random
    dice = [rng.randint(1, 6) for _ in range(4 if drop_lowest else 3)]
    if drop_lowest:
        dice.remove(min(dice))
    return _to_modifier(sum(dice) + raw_adjustment)


def _pick_weapon(weapon_die: int, roller: random.Random | None = None) -> str:
    rng = roller or random
    table = WEAPONS[weapon_die]
    return rng.choice(table)


def _pick_armor(rules: dict, roller: random.Random | None = None) -> str:
    rng = roller or random
    table = rules.get("armor_options", ARMOR[rules["armor_die"]])
    return rng.choice(table)


def _pick_features(
    class_template: ClassTemplate,
    picks: dict[str, int],
    roller: random.Random | None = None,
) -> list[ClassFeature]:
    rng = roller or random
    chosen: list[ClassFeature] = []
    for category, count in picks.items():
        options = [feature for feature in class_template.features if feature.category == category]
        if not options:
            continue
        chosen.extend(rng.sample(options, min(count, len(options))))
    return chosen


def _companion(
    name: str,
    kind: str,
    attack: str,
    notes: str,
    *,
    hp: int = 0,
) -> Companion:
    return Companion(name=name, kind=kind, hp=hp, max_hp=hp, attack=attack, notes=notes)


def generate_random_character(
    *,
    class_template: ClassTemplate,
    user_id: int,
    discord_name: str,
    name: str = "",
    roller: random.Random | None = None,
) -> Character:
    if not supports_random_generation(class_template):
        raise ValueError(
            f"{class_template.name} does not have structured scvmbirth rules. Use `/mork create` for this class."
        )
    rules = CLASS_RULES[class_template.slug]
    rng = roller or random
    raw_mods = rules["raw_mods"]
    ability_names = ("agility", "presence", "strength", "toughness")
    classless_boosts = set(rng.sample(ability_names, 2)) if class_template.slug == "classless" else set()
    abilities = {
        ability_name: _roll_ability(
            raw_mods.get(ability_name, 0),
            drop_lowest=ability_name in classless_boosts,
            roller=rng,
        )
        for ability_name in ability_names
    }
    agility = abilities["agility"]
    presence = abilities["presence"]
    strength = abilities["strength"]
    toughness = abilities["toughness"]
    hp = max(1, toughness + rng.randint(1, rules["hp_die"]))
    omens = _roll(*rules["omens"], roller=rng)
    powers = max(0, presence + rng.randint(1, 4))
    silver = _roll(rules["silver"][0], rules["silver"][1], rng) * rules["silver"][2]

    gear_one_options = GEAR_TABLE_ONE
    gear_two_options = GEAR_TABLE_TWO
    if class_template.slug == "fanged-deserter":
        gear_one_options = [item for item in GEAR_TABLE_ONE if "scroll" not in item.casefold()]
        gear_two_options = [item for item in GEAR_TABLE_TWO if "scroll" not in item.casefold()]
    gear_two = rng.choice(gear_two_options)
    equipment = [
        _pick_weapon(rules["weapon_die"], rng),
        _pick_armor(rules, rng),
        rng.choice(GEAR_CARRY),
        "Waterskin",
        f"{rng.randint(1, 4)} day(s) of food",
        rng.choice(gear_one_options),
    ]
    companions: list[Companion] = []
    if gear_two == "Small but vicious dog":
        dog_hp = rng.randint(1, 6) + 2
        companions.append(
            Companion(
                name="Vicious Dog",
                kind="Dog",
                hp=dog_hp,
                max_hp=dog_hp,
                attack="Bite d4",
                notes="Only obeys this character.",
            )
        )
    elif gear_two == "d4 monkeys that ignore but love you":
        for index in range(1, rng.randint(1, 4) + 1):
            monkey_hp = rng.randint(1, 4) + 2
            companions.append(
                Companion(
                    name=f"Monkey {index}",
                    kind="Monkey",
                    hp=monkey_hp,
                    max_hp=monkey_hp,
                    attack="Punch/bite d4",
                    notes="Ignores commands but loves this character.",
                )
            )
    else:
        equipment.append(gear_two)

    if class_template.slug == "esoteric-hermit":
        equipment.append(rng.choice(("Random sacred scroll", "Random unclean scroll")))
    if class_template.slug == "occult-herbmaster":
        equipment.append("Portable laboratory")
    if class_template.slug == "dire-hunter":
        equipment.append("Bow d6 (ammunition abstracted)")
        equipment.append("Arcane quiver")
    if class_template.slug == "forlorn-philosopher":
        equipment.append("Tablet of Ochre Obscurity")

    selected_features = _pick_features(class_template, rules["feature_picks"], rng)
    selected_names = {feature.name for feature in selected_features}
    notes = ["Generated by MorkBotted scvmbirth."]

    if "Filthy Fingersmith" in selected_names:
        equipment.append("Lockpicks")
    if "Bard of the Undying" in selected_names:
        equipment.append("Harp")
    if "Ancient Gore-Hound" in selected_names:
        companions.append(_companion(
            "Ancient Gore-Hound", "Dog", "Bite d6 (attack DR10)",
            "10 HP; defence DR12; frenzied around goblins and berserkers.", hp=10,
        ))
    if "Hawk as Weapon" in selected_names:
        companions.append(_companion(
            "Loyal Hawk", "Hawk", "Claws/bite d4 (attack DR10)",
            "Defence DR10; scouts, keeps watch, and is loyal only to this character.", hp=8,
        ))
    if "Hegelian Owl" in selected_names:
        companions.append(_companion(
            "Hegelian Owl", "Owl", "Claws/bite d4 (attack DR8)",
            "Too quick to hit; HP are not defined in the source. Requires Presence DR12 to aid.",
        ))
    if "Poltroon the Court Jester" in selected_names:
        companions.append(_companion(
            "Poltroon", "Court Jester", "No attack defined by source",
            "HP are not defined in the source. Capering grants the party +2 attack/defence for the first two combat rounds.",
        ))
    if "Barbarister the Incredible Horse" in selected_names:
        companions.append(_companion(
            "Barbarister", "Talking Horse", "No attack defined by source",
            "HP are not defined in the source. May grant +2 to logical or intellectual Presence tests when persuaded.",
        ))
    if "Hamfund the Squire" in selected_names:
        companions.append(_companion(
            "Hamfund", "Squire", "Eurekia 2d6",
            "HP are not defined in the source. A 1 on Eurekia's d6 swing roll kills Hamfund and the sword vanishes.",
        ))
    if "Membranous Wings" in selected_names:
        equipment[1] = "No armor (Membranous Wings)"
    if "The Stars Were Right" in selected_names:
        omens = rng.randint(1, 4) + 2

    if class_template.slug == "occult-herbmaster":
        notes.append(f"Daily decoction capacity: {rng.randint(1, 4)} total dose(s); unused doses spoil after 24 hours.")
    if class_template.slug == "dire-hunter":
        notes.append(f"Arcane quiver capacity today: {rng.randint(1, 4)} arrow/bolt charge(s); unused charges fade after 24 hours.")
    if class_template.slug == "dead-gods-prophet":
        god_name = " ".join(rng.choice(parts) for parts in DEAD_GOD_NAME_PARTS)
        notes.append(f"Dead god: {god_name}.")
    if class_template.slug == "pale-one":
        notes.append("Random Power changes each dawn or dusk; choose the timing and roll the Power at the table.")

    traits = rng.sample(TERRIBLE_TRAITS, 2)
    broken_body = rng.choice(BROKEN_BODIES)
    bad_habit = rng.choice(BAD_HABITS)
    troubling_tale = rng.choice(TROUBLING_TALES)

    return Character(
        user_id=user_id,
        discord_name=discord_name,
        name=name.strip() or rng.choice(NAME_TABLE),
        class_id=class_template.id,
        class_name=class_template.name,
        background=troubling_tale,
        description=(
            f"Traits: {traits[0]}; {traits[1]}. "
            f"Body: {broken_body}. Bad habit: {bad_habit}."
        ),
        agility=agility,
        presence=presence,
        strength=strength,
        toughness=toughness,
        hp=hp,
        max_hp=hp,
        omens=omens,
        powers=powers,
        silver=silver,
        equipment=equipment,
        companions=companions,
        notes=notes,
        selected_class_feature_ids=[feature.id for feature in selected_features if feature.id is not None],
        class_template=class_template,
    )
