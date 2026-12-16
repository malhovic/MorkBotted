import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from morkbotted.bot import DISCORD_MESSAGE_LIMIT, build_bot, build_character_sheet, send_interaction_text
from morkbotted.character import Character


class _Response:
    def __init__(self, done: bool = False) -> None:
        self.done = done
        self.calls: list[tuple[str, dict]] = []

    def is_done(self) -> bool:
        return self.done

    async def send_message(self, content: str, **kwargs) -> None:
        self.calls.append((content, kwargs))


class _Followup:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def send(self, content: str, **kwargs) -> None:
        self.calls.append((content, kwargs))


class _Interaction:
    def __init__(self, done: bool = False) -> None:
        self.response = _Response(done)
        self.followup = _Followup()
        self.user = type("User", (), {"id": 1234, "display_name": "Tester"})()
        self.guild_id = 5678


class DiscordResponseSafetyTest(unittest.IsolatedAsyncioTestCase):
    async def test_long_character_sheet_has_readable_preview_and_complete_download(self) -> None:
        character = Character(
            user_id=1,
            discord_name="Tester",
            name="Long-Suffering Scvm",
            class_name="Classless",
            background="A" * 700,
            description="B" * 700,
            equipment=[f"Relic {index}: " + "C" * 120 for index in range(12)],
            notes=["D" * 500],
        )
        sheet = build_character_sheet(character)
        self.assertGreater(len(sheet), DISCORD_MESSAGE_LIMIT)

        interaction = _Interaction()
        await send_interaction_text(
            interaction,
            sheet,
            ephemeral=True,
            filename="long-sheet.txt",
        )

        self.assertEqual(len(interaction.response.calls), 1)
        message, kwargs = interaction.response.calls[0]
        self.assertLessEqual(len(message), DISCORD_MESSAGE_LIMIT)
        self.assertIn("Preview:", message)
        self.assertIn("Long-Suffering Scvm", message)
        self.assertTrue(kwargs["ephemeral"])
        attached = kwargs["file"]
        self.assertEqual(attached.filename, "long-sheet.txt")
        attached.fp.seek(0)
        self.assertEqual(attached.fp.read().decode("utf-8"), sheet)

    async def test_long_sheet_uses_followup_after_deferred_response(self) -> None:
        interaction = _Interaction(done=True)
        content = "Character saved.\n" + ("grim detail\n" * 300)

        await send_interaction_text(interaction, content, ephemeral=True, filename="created.txt")

        self.assertEqual(interaction.response.calls, [])
        self.assertEqual(len(interaction.followup.calls), 1)
        message, kwargs = interaction.followup.calls[0]
        self.assertLessEqual(len(message), DISCORD_MESSAGE_LIMIT)
        self.assertIn("Character saved.", message)
        self.assertEqual(kwargs["file"].filename, "created.txt")

    async def test_short_sheet_remains_inline(self) -> None:
        interaction = _Interaction()
        await send_interaction_text(interaction, "Short sheet", ephemeral=True)
        self.assertEqual(interaction.response.calls, [("Short sheet", {"ephemeral": True})])
        self.assertEqual(interaction.followup.calls, [])

    async def test_mork_create_and_sheet_commands_use_overflow_safe_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "responses.db"
            with patch.dict(os.environ, {"DB_PATH": str(db_path)}):
                bot = build_bot()
            mork = next(command for command in bot.tree.get_commands() if command.name == "mork")
            commands = {command.name: command for command in mork.commands}
            equipment = ",".join(f"Item {index} " + ("x" * 100) for index in range(20))
            create_interaction = _Interaction()

            await commands["create"].callback(
                create_interaction,
                name="Overflow Scvm",
                class_name="Classless",
                agility="0",
                presence="0",
                strength="0",
                toughness="0",
                hp="1",
                max_hp="1",
                omens="0",
                silver="0",
                background="b" * 400,
                description="d" * 400,
                equipment=equipment,
                notes="",
                powers="0",
                class_feature="",
            )
            create_message, create_kwargs = create_interaction.response.calls[0]
            self.assertLessEqual(len(create_message), DISCORD_MESSAGE_LIMIT)
            self.assertIn("file", create_kwargs)

            sheet_interaction = _Interaction()
            await commands["sheet"].callback(sheet_interaction)
            sheet_message, sheet_kwargs = sheet_interaction.response.calls[0]
            self.assertLessEqual(len(sheet_message), DISCORD_MESSAGE_LIMIT)
            self.assertIn("file", sheet_kwargs)
            await bot.close()


if __name__ == "__main__":
    unittest.main()
