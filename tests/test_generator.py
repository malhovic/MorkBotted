import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from morkbotted.character import Character, ClassFeature, ClassTemplate
from morkbotted.features import use_character_feature
from morkbotted.generator import CLASS_RULES, _roll_ability, generate_random_character
from morkbotted.powers import apply_power_action, roll_daily_powers
from morkbotted.storage import CharacterStore


class MorkGeneratorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = CharacterStore(Path(self.temporary_directory.name) / "generator.db")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_every_supported_class_generates_complete_character_details(self) -> None:
        random.seed(1918)
        for slug in CLASS_RULES:
            template = self.store.find_class(slug)
            self.assertIsNotNone(template, slug)
            character = generate_random_character(
                class_template=template,
                user_id=1,
                discord_name="Tester",
            )
            self.assertTrue(character.name)
            self.assertTrue(character.background)
            self.assertIn("Traits:", character.description)
            self.assertIn("Body:", character.description)
            self.assertIn("Bad habit:", character.description)
            self.assertGreaterEqual(character.powers, 0)
            self.assertLessEqual(character.powers, 7)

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
