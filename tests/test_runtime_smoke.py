import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from morkbotted.bot import build_bot


class RuntimeSmokeTest(unittest.IsolatedAsyncioTestCase):
    async def test_bot_constructs_initializes_storage_and_registers_commands_offline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "offline-smoke.db"
            environment = {
                "DB_PATH": str(db_path),
                "DATA_DIR": directory,
                "COMMAND_SYNC_GUILD_ID": "",
            }
            with patch.dict(os.environ, environment, clear=False):
                bot = build_bot()

            self.assertFalse(bot.is_ready())
            root_commands = {command.name: command for command in bot.tree.get_commands()}
            self.assertEqual(set(root_commands), {"ping", "helpmb", "mork", "arms"})
            self.assertIn("scvmbirth", {command.name for command in root_commands["mork"].commands})
            self.assertIn("enlist", {command.name for command in root_commands["arms"].commands})

            connection = sqlite3.connect(db_path)
            try:
                tables = {
                    row[0]
                    for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                }
                self.assertTrue({"characters", "classes", "farewell_characters"}.issubset(tables))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                connection.close()

            await bot.close()


if __name__ == "__main__":
    unittest.main()
