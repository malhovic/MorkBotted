import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from morkbotted.bot import apply_omen_action, build_bot
from morkbotted.character import Character
from morkbotted.creation import CharacterCreationError, create_character_from_values
from morkbotted.numeric import SQLITE_INTEGER_MAX, SQLITE_INTEGER_MIN, parse_int
from morkbotted.powers import apply_power_action
from morkbotted.resources import adjust_character_resource, set_character_resource
from morkbotted.storage import CharacterStore


class ResourceValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = CharacterStore(Path(self.temporary_directory.name) / "resources.db")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_negative_resources_are_rejected_by_set_and_improve_paths(self) -> None:
        for field_name in ("hp", "omens", "powers", "silver"):
            with self.subTest(field=field_name, path="set-field"):
                character = Character(user_id=1, discord_name="Tester", hp=1, max_hp=1)
                with self.assertRaisesRegex(ValueError, "cannot be below"):
                    set_character_resource(character, field_name, -1)
            with self.subTest(field=field_name, path="improve"):
                character = Character(user_id=1, discord_name="Tester", hp=1, max_hp=1)
                with self.assertRaisesRegex(ValueError, "cannot be below"):
                    adjust_character_resource(character, field_name, -2)

    def test_max_hp_and_current_hp_relationship_is_consistent(self) -> None:
        character = Character(user_id=1, discord_name="Tester", hp=5, max_hp=5)
        with self.assertRaisesRegex(ValueError, "Maximum HP cannot be below 1"):
            set_character_resource(character, "max_hp", 0)
        with self.assertRaisesRegex(ValueError, "Current HP cannot exceed maximum HP"):
            set_character_resource(character, "max_hp", 4)
        with self.assertRaisesRegex(ValueError, "Current HP cannot exceed maximum HP"):
            adjust_character_resource(character, "hp", 1)
        self.assertEqual((character.hp, character.max_hp), (5, 5))

    def test_omen_and_power_commands_use_shared_constraints(self) -> None:
        character = Character(user_id=1, discord_name="Tester", hp=1, max_hp=1)
        with self.assertRaisesRegex(ValueError, "Omens cannot be below 0"):
            apply_omen_action(character, "set", -1)
        with self.assertRaisesRegex(ValueError, "Powers cannot be below 0"):
            apply_power_action(character, "set", -1)

    def test_legacy_invalid_resources_can_be_corrected_individually(self) -> None:
        character = Character(
            user_id=1,
            discord_name="Legacy",
            hp=-5,
            max_hp=-2,
            omens=-3,
            powers=-4,
            silver=-10,
        )

        set_character_resource(character, "powers", 2)
        self.assertEqual((character.hp, character.max_hp, character.omens, character.silver), (-5, -2, -3, -10))
        set_character_resource(character, "omens", 1)
        set_character_resource(character, "silver", 0)
        set_character_resource(character, "hp", 0)
        set_character_resource(character, "max_hp", 1)
        self.assertEqual((character.hp, character.max_hp, character.omens, character.powers, character.silver), (0, 1, 1, 2, 0))

    def test_daily_power_roll_uses_shared_validation_without_touching_legacy_fields(self) -> None:
        character = Character(
            user_id=1,
            discord_name="Legacy",
            presence=0,
            hp=-1,
            max_hp=-1,
            omens=-1,
            powers=-1,
            silver=-1,
        )
        apply_power_action(character, "roll")
        self.assertGreaterEqual(character.powers, 0)
        self.assertEqual((character.hp, character.max_hp, character.omens, character.silver), (-1, -1, -1, -1))

    def test_strict_integer_parser_accepts_only_sqlite_safe_signed_integers(self) -> None:
        for raw, expected in (("0", 0), ("+2", 2), ("-2", -2), (" 42 ", 42), (str(SQLITE_INTEGER_MIN), SQLITE_INTEGER_MIN), (str(SQLITE_INTEGER_MAX), SQLITE_INTEGER_MAX)):
            with self.subTest(raw=raw):
                self.assertEqual(parse_int(raw), expected)

        for raw in ("", "+", "-", "1+2", "++2", "2+", "--2", "1.0", "1 2", "two"):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "signed whole number"):
                    parse_int(raw)

        for raw in (str(SQLITE_INTEGER_MIN - 1), str(SQLITE_INTEGER_MAX + 1)):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "SQLite storage"):
                    parse_int(raw)

        character = Character(user_id=1, discord_name="Bounds", hp=1, max_hp=1, silver=SQLITE_INTEGER_MAX)
        with self.assertRaisesRegex(ValueError, "SQLite storage"):
            adjust_character_resource(character, "silver", 1)
        self.assertEqual(character.silver, SQLITE_INTEGER_MAX)

    def test_manual_creation_uses_the_same_resource_constraints(self) -> None:
        values = {
            "user_id": 1,
            "discord_name": "Tester",
            "name": "Scvm",
            "class_name": "Classless",
            "background": "",
            "description": "",
            "agility": "0",
            "presence": "0",
            "strength": "0",
            "toughness": "0",
            "hp": "1",
            "max_hp": "1",
            "omens": "0",
            "powers": "0",
            "silver": "0",
            "equipment": "",
            "notes": "",
        }
        for field_name in ("hp", "omens", "powers", "silver"):
            with self.subTest(field=field_name):
                invalid = values | {field_name: "-1"}
                with self.assertRaises(CharacterCreationError) as raised:
                    create_character_from_values(self.store, **invalid)
                self.assertIn("cannot be below", str(raised.exception))

        with self.assertRaises(CharacterCreationError):
            create_character_from_values(self.store, **(values | {"hp": "2", "max_hp": "1"}))

class _Response:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def is_done(self) -> bool:
        return False

    async def send_message(self, content: str, **kwargs) -> None:
        self.calls.append((content, kwargs))


class _Interaction:
    def __init__(self, user_id: int = 9001) -> None:
        self.response = _Response()
        self.followup = type("Followup", (), {})()
        self.user = type("User", (), {"id": user_id, "display_name": "Validator"})()
        self.guild_id = 9010


class ResourceCommandIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_set_field_and_improve_enforce_equivalent_resource_constraints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"DB_PATH": str(Path(directory) / "commands.db")}):
                bot = build_bot()
            mork = next(command for command in bot.tree.get_commands() if command.name == "mork")
            commands = {command.name: command for command in mork.commands}
            create = _Interaction()
            await commands["create"].callback(
                create,
                name="Bounded Scvm",
                class_name="Classless",
                agility="0",
                presence="0",
                strength="0",
                toughness="0",
                hp="1",
                max_hp="1",
                omens="0",
                powers="0",
                silver="0",
                background="",
                description="",
                equipment="",
                class_feature="",
                notes="",
            )

            invalid_values = {"hp": "-1", "max_hp": "0", "omens": "-1", "powers": "-1", "silver": "-1"}
            invalid_deltas = {"hp": "-2", "max_hp": "-1", "omens": "-1", "powers": "-1", "silver": "-1"}
            for field_name in invalid_values:
                with self.subTest(field=field_name, path="set-field"):
                    interaction = _Interaction()
                    await commands["set-field"].callback(interaction, field_name, invalid_values[field_name])
                    self.assertIn("cannot be below", interaction.response.calls[0][0])
                with self.subTest(field=field_name, path="improve"):
                    interaction = _Interaction()
                    await commands["improve"].callback(interaction, field_name, invalid_deltas[field_name])
                    self.assertIn("cannot be below", interaction.response.calls[0][0])

            for command_name, value in (("set-field", "2"), ("improve", "+1")):
                interaction = _Interaction()
                await commands[command_name].callback(interaction, "hp", value)
                self.assertIn("cannot exceed maximum HP", interaction.response.calls[0][0])

            malformed_cases = (
                ("set-field", "powers", "1+2"),
                ("improve", "powers", "++2"),
                ("set-stat", "agility", "2+"),
                ("set-field", "silver", str(SQLITE_INTEGER_MAX + 1)),
            )
            for command_name, field_name, value in malformed_cases:
                with self.subTest(command=command_name, value=value):
                    before = CharacterStore(Path(directory) / "commands.db").get_active_character(9010, 9001)
                    interaction = _Interaction()
                    await commands[command_name].callback(interaction, field_name, value)
                    message = interaction.response.calls[0][0]
                    self.assertTrue("signed whole number" in message or "SQLite storage" in message)
                    after = CharacterStore(Path(directory) / "commands.db").get_active_character(9010, 9001)
                    self.assertEqual(
                        (after.agility, after.powers, after.silver),
                        (before.agility, before.powers, before.silver),
                    )

            set_silver = _Interaction()
            await commands["set-field"].callback(set_silver, "silver", str(SQLITE_INTEGER_MAX))
            overflow_silver = _Interaction()
            await commands["improve"].callback(overflow_silver, "silver", "+1")
            self.assertIn("SQLite storage", overflow_silver.response.calls[0][0])

            set_agility = _Interaction()
            await commands["set-stat"].callback(set_agility, "agility", str(SQLITE_INTEGER_MAX))
            overflow_agility = _Interaction()
            await commands["improve"].callback(overflow_agility, "agility", "+1")
            self.assertIn("SQLite storage", overflow_agility.response.calls[0][0])
            bounded = CharacterStore(Path(directory) / "commands.db").get_active_character(9010, 9001)
            self.assertEqual((bounded.silver, bounded.agility), (SQLITE_INTEGER_MAX, SQLITE_INTEGER_MAX))

            invalid_create = _Interaction(user_id=9999)
            await commands["create"].callback(
                invalid_create,
                name="Malformed",
                class_name="Classless",
                agility="0",
                presence="0",
                strength="0",
                toughness="0",
                hp="1",
                max_hp="1",
                omens="0",
                powers="1+2",
                silver="0",
                background="",
                description="",
                equipment="",
                class_feature="",
                notes="",
            )
            self.assertIn("whole number", invalid_create.response.calls[0][0])
            self.assertIsNone(CharacterStore(Path(directory) / "commands.db").get(9999))

            oversized_create = _Interaction(user_id=9998)
            await commands["create"].callback(
                oversized_create,
                name="Oversized",
                class_name="Classless",
                agility="0",
                presence="0",
                strength="0",
                toughness="0",
                hp="1",
                max_hp="1",
                omens="0",
                powers="0",
                silver=str(SQLITE_INTEGER_MAX + 1),
                background="",
                description="",
                equipment="",
                class_feature="",
                notes="",
            )
            self.assertIn("SQLite storage", oversized_create.response.calls[0][0])
            self.assertIsNone(CharacterStore(Path(directory) / "commands.db").get(9998))

            await bot.close()

    async def test_set_field_repairs_one_legacy_resource_without_normalizing_others(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "legacy-commands.db"
            with patch.dict(os.environ, {"DB_PATH": str(db_path)}):
                bot = build_bot()
            mork = next(command for command in bot.tree.get_commands() if command.name == "mork")
            commands = {command.name: command for command in mork.commands}
            create = _Interaction()
            await commands["create"].callback(
                create,
                name="Legacy Scvm",
                class_name="Classless",
                agility="0",
                presence="0",
                strength="0",
                toughness="0",
                hp="1",
                max_hp="1",
                omens="0",
                powers="0",
                silver="0",
                background="",
                description="",
                equipment="",
                class_feature="",
                notes="",
            )

            connection = sqlite3.connect(db_path)
            try:
                connection.execute(
                    "UPDATE characters SET hp = -5, max_hp = -2, omens = -3, powers = -4, silver = -10 WHERE user_id = ?",
                    (9001,),
                )
                connection.commit()
            finally:
                connection.close()

            interaction = _Interaction()
            await commands["set-field"].callback(interaction, "powers", "2")
            self.assertIn("powers updated", interaction.response.calls[0][0])
            corrected = CharacterStore(db_path).get_active_character(9010, 9001)
            self.assertEqual(corrected.powers, 2)
            self.assertEqual((corrected.hp, corrected.max_hp, corrected.omens, corrected.silver), (-5, -2, -3, -10))

            await bot.close()


if __name__ == "__main__":
    unittest.main()
