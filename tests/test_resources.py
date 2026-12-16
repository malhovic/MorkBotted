import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from morkbotted.bot import apply_omen_action, build_bot
from morkbotted.character import Character
from morkbotted.creation import CharacterCreationError, create_character_from_values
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
    def __init__(self) -> None:
        self.response = _Response()
        self.followup = type("Followup", (), {})()
        self.user = type("User", (), {"id": 9001, "display_name": "Validator"})()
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

            await bot.close()


if __name__ == "__main__":
    unittest.main()
