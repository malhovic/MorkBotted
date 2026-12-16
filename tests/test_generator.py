import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from morkbotted.character import Character, ClassFeature, ClassTemplate
from morkbotted.features import use_character_feature
from morkbotted.generator import ARMOR, CLASS_RULES, WEAPONS, _roll_ability, generate_random_character
from morkbotted.powers import apply_power_action, roll_daily_powers
from morkbotted.storage import CharacterStore


class MorkGeneratorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = CharacterStore(Path(self.temporary_directory.name) / "generator.db")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _generate(self, slug: str, seed: int = 1) -> Character:
        template = self.store.find_class(slug)
        self.assertIsNotNone(template, slug)
        return generate_random_character(
            class_template=template,
            user_id=1,
            discord_name="Tester",
            roller=random.Random(seed),
        )

    def _generate_with_feature(self, slug: str, feature_name: str) -> Character:
        for seed in range(500):
            character = self._generate(slug, seed)
            if feature_name in {feature.name for feature in character.selected_class_features()}:
                return character
        self.fail(f"No deterministic seed selected {feature_name} for {slug}")

    def test_every_supported_class_generates_complete_character_details(self) -> None:
        for seed, slug in enumerate(CLASS_RULES):
            character = self._generate(slug, seed)
            self.assertTrue(character.name)
            self.assertTrue(character.background)
            self.assertIn("Traits:", character.description)
            self.assertIn("Body:", character.description)
            self.assertIn("Bad habit:", character.description)
            self.assertGreaterEqual(character.powers, 0)
            self.assertLessEqual(character.powers, 7)

    def test_every_supported_class_uses_its_explicit_weapon_armor_and_feature_rules(self) -> None:
        for seed, (slug, rules) in enumerate(CLASS_RULES.items(), start=100):
            with self.subTest(slug=slug):
                character = self._generate(slug, seed)
                self.assertIn(character.equipment[0], WEAPONS[rules["weapon_die"]])
                allowed_armor = rules.get("armor_options", ARMOR[rules["armor_die"]])
                if character.equipment[1].startswith("No armor (Membranous Wings)"):
                    self.assertEqual(slug, "pale-one")
                else:
                    self.assertIn(character.equipment[1], allowed_armor)
                self.assertEqual(
                    len(character.selected_class_features()),
                    sum(rules["feature_picks"].values()),
                )

    def test_class_specific_starting_items_and_secondary_rolls(self) -> None:
        esoteric = self._generate("esoteric-hermit", 10)
        self.assertTrue(any(item in {"Random sacred scroll", "Random unclean scroll"} for item in esoteric.equipment))

        herbmaster = self._generate("occult-herbmaster", 11)
        self.assertIn("Portable laboratory", herbmaster.equipment)
        self.assertRegex(" ".join(herbmaster.notes), r"Daily decoction capacity: [1-4]")

        philosopher = self._generate("forlorn-philosopher", 12)
        self.assertIn("Tablet of Ochre Obscurity", philosopher.equipment)

        hunter = self._generate("dire-hunter", 13)
        self.assertIn("Bow d6 (ammunition abstracted)", hunter.equipment)
        self.assertIn("Arcane quiver", hunter.equipment)
        self.assertRegex(" ".join(hunter.notes), r"Arcane quiver capacity today: [1-4]")

        prophet = self._generate("dead-gods-prophet", 14)
        self.assertNotIn("Words of a dead god", prophet.equipment)
        self.assertIn("Dead god:", " ".join(prophet.notes))

    def test_wretched_royalty_never_generates_heavy_armor(self) -> None:
        for seed in range(100):
            character = self._generate("wretched-royalty", seed)
            self.assertNotEqual(character.equipment[1], "Heavy armor")

    def test_fanged_deserter_rerolls_starting_scrolls(self) -> None:
        for seed in range(100):
            character = self._generate("fanged-deserter", seed)
            self.assertFalse(any("scroll" in item.casefold() for item in character.equipment))

    def test_feature_dependent_items_companions_and_rules_are_applied(self) -> None:
        fingersmith = self._generate_with_feature("gutterborn-scum", "Filthy Fingersmith")
        self.assertIn("Lockpicks", fingersmith.equipment)

        hound_owner = self._generate_with_feature("fanged-deserter", "Ancient Gore-Hound")
        hound = next(companion for companion in hound_owner.companions if companion.name == "Ancient Gore-Hound")
        self.assertEqual((hound.hp, hound.max_hp), (10, 10))

        hawk_owner = self._generate_with_feature("esoteric-hermit", "Hawk as Weapon")
        hawk = next(companion for companion in hawk_owner.companions if companion.kind == "Hawk")
        self.assertEqual(hawk.hp, 8)

        owl_owner = self._generate_with_feature("forlorn-philosopher", "Hegelian Owl")
        owl = next(companion for companion in owl_owner.companions if companion.kind == "Owl")
        self.assertEqual(owl.max_hp, 0)
        self.assertIn("not defined by source", "\n".join(owl_owner.sheet_lines()))

        for relic, companion_name in (
            ("Poltroon the Court Jester", "Poltroon"),
            ("Barbarister the Incredible Horse", "Barbarister"),
            ("Hamfund the Squire", "Hamfund"),
        ):
            royal = self._generate_with_feature("wretched-royalty", relic)
            companion = next(item for item in royal.companions if item.name == companion_name)
            self.assertEqual(companion.max_hp, 0)

        bard = self._generate_with_feature("esoteric-hermit", "Bard of the Undying")
        self.assertIn("Harp", bard.equipment)

        winged = self._generate_with_feature("pale-one", "Membranous Wings")
        self.assertEqual(winged.equipment[1], "No armor (Membranous Wings)")

        starred = self._generate_with_feature("pale-one", "The Stars Were Right")
        self.assertGreaterEqual(starred.omens, 3)
        self.assertLessEqual(starred.omens, 6)

    def test_custom_name_is_independent_of_class_selection(self) -> None:
        template = self.store.find_class("Esoteric Hermit")
        character = generate_random_character(
            class_template=template,
            user_id=1,
            discord_name="Tester",
            name="Vresi",
        )
        self.assertEqual(character.name, "Vresi")
        self.assertEqual(character.class_name, "Esoteric Hermit")

    def test_homebrew_without_structured_rules_is_not_generated_as_classless(self) -> None:
        template = ClassTemplate(
            slug="grave-botanist",
            name="Grave Botanist",
            source="Server homebrew",
            description="Cultivates corpse flowers.",
        )
        with self.assertRaisesRegex(ValueError, "does not have structured scvmbirth rules"):
            generate_random_character(
                class_template=template,
                user_id=1,
                discord_name="Tester",
            )

    def test_classless_boost_roll_drops_the_lowest_of_four_dice(self) -> None:
        with patch("morkbotted.generator.random.randint", side_effect=[1, 4, 5, 6]):
            self.assertEqual(_roll_ability(drop_lowest=True), 2)

    def test_small_vicious_dog_is_rolled_and_persisted_as_companion(self) -> None:
        template = self.store.find_class("Esoteric Hermit")
        random.seed(11)
        character = generate_random_character(
            class_template=template,
            user_id=1,
            discord_name="Tester",
        )
        self.assertEqual(len(character.companions), 1)
        dog = character.companions[0]
        self.assertEqual(dog.kind, "Dog")
        self.assertEqual(dog.attack, "Bite d4")
        self.assertGreaterEqual(dog.hp, 3)
        self.assertLessEqual(dog.hp, 8)
        self.assertNotIn("Small but vicious dog", character.equipment)

        saved = self.store.upsert(character)
        reloaded = self.store.get_character_by_id(saved.id)
        self.assertEqual(reloaded.companions, character.companions)
        self.assertIn("Companion:", "\n".join(reloaded.sheet_lines()))

    def test_bow_and_crossbow_ammunition_is_explicitly_abstracted(self) -> None:
        ranged_weapons_seen = set()
        for seed in range(300):
            random.seed(seed)
            character = generate_random_character(
                class_template=self.store.find_class("Classless"),
                user_id=1,
                discord_name="Tester",
            )
            weapon = character.equipment[0]
            if weapon.startswith(("Bow", "Crossbow")):
                ranged_weapons_seen.add(weapon.split()[0])
                self.assertIn("ammunition abstracted", weapon)
        self.assertEqual(ranged_weapons_seen, {"Bow", "Crossbow"})

    def test_book_of_boiling_blood_exposes_activation_roll(self) -> None:
        feature = ClassFeature(
            id=1,
            category="special_feature",
            roll_label="2",
            name="Book of Boiling Blood",
            description="Complete stored rules.",
        )
        character = Character(
            user_id=1,
            discord_name="Tester",
            class_name="Esoteric Hermit",
            selected_class_feature_ids=[1],
            class_template=ClassTemplate(
                slug="esoteric-hermit",
                name="Esoteric Hermit",
                source="Core",
                description="Hermit",
                features=[feature],
            ),
        )
        result = use_character_feature(character, "Book of Boiling Blood", random.Random(0))
        self.assertIn("d2(2)", result)
        self.assertIn("d6(4)", result)
        self.assertIn("fight alongside you", result)
        self.assertIn("enemy fails its DR12 test", result)

    def test_daily_powers_use_presence_plus_d4_with_minimum_zero(self) -> None:
        character = Character(user_id=1, discord_name="Tester", presence=-3)
        self.assertEqual(roll_daily_powers(character, random.Random(1)), 0)
        apply_power_action(character, "set", 3)
        self.assertEqual(character.powers, 3)
        apply_power_action(character, "roll")
        self.assertGreaterEqual(character.powers, 0)


if __name__ == "__main__":
    unittest.main()
