import sqlite3
import unittest
from pathlib import Path

from morkbotted.character import Character
from morkbotted.storage import CharacterStore


class CharacterManagementTest(unittest.TestCase):
    def setUp(self) -> None:
        self.db_path = Path("data") / "character_management_test.db"
        self._remove_test_db()

    def tearDown(self) -> None:
        self._remove_test_db()

    def _remove_test_db(self) -> None:
        for path in (
            self.db_path,
            self.db_path.with_name(f"{self.db_path.name}-journal"),
            self.db_path.with_name(f"{self.db_path.name}-wal"),
            self.db_path.with_name(f"{self.db_path.name}-shm"),
        ):
            if path.exists():
                path.unlink()

    def test_delete_removes_character_dependents_and_active_selections(self) -> None:
        store = CharacterStore(self.db_path)
        character = store.upsert(
            Character(
                user_id=10,
                discord_name="Tester",
                name="Doomed",
                class_name="Classless",
                equipment=["Rusty knife"],
                notes=["Marked for deletion"],
            )
        )
        assert character.id is not None
        store.set_active_character(100, 10, character.id)
        store.set_active_character(200, 10, character.id)

        self.assertFalse(store.delete_character(character.id, user_id=99))
        self.assertIsNotNone(store.get_character_by_id(character.id))
        self.assertTrue(store.delete_character(character.id, user_id=10))
        self.assertIsNone(store.get_character_by_id(character.id))
        self.assertIsNone(store.get_active_character(100, 10))
        self.assertIsNone(store.get_active_character(200, 10))

    def test_switch_lookup_rejects_archived_character_selected_by_id(self) -> None:
        store = CharacterStore(self.db_path)
        character = store.upsert(
            Character(user_id=10, discord_name="Tester", name="Retired", class_name="Classless")
        )
        assert character.id is not None
        store.set_character_status(character.id, "archived")

        self.assertIsNone(store.find_character(10, str(character.id), include_archived=False))
        self.assertIsNotNone(store.find_character(10, str(character.id), include_archived=True))

    def test_startup_repairs_temporary_character_foreign_key_before_delete(self) -> None:
        store = CharacterStore(self.db_path)
        character = store.upsert(
            Character(user_id=10, discord_name="Tester", name="Migrated", class_name="Classless")
        )
        assert character.id is not None
        store.set_active_character(100, 10, character.id)

        connection = sqlite3.connect(self.db_path)
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.executescript(
                """
                ALTER TABLE active_characters RENAME TO active_characters_valid;
                CREATE TABLE active_characters (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    character_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, user_id),
                    FOREIGN KEY (character_id) REFERENCES characters_class_fk_old(id) ON DELETE CASCADE
                );
                INSERT INTO active_characters (guild_id, user_id, character_id)
                SELECT guild_id, user_id, character_id FROM active_characters_valid;
                DROP TABLE active_characters_valid;
                """
            )
            connection.commit()
        finally:
            connection.close()

        repaired_store = CharacterStore(self.db_path)
        connection = sqlite3.connect(self.db_path)
        try:
            targets = {
                row[2] for row in connection.execute("PRAGMA foreign_key_list(active_characters)").fetchall()
            }
        finally:
            connection.close()

        self.assertEqual(targets, {"characters"})
        self.assertTrue(repaired_store.delete_character(character.id, user_id=10))
        self.assertIsNone(repaired_store.get_character_by_id(character.id))

    def test_startup_adds_powers_and_companions_to_existing_database(self) -> None:
        self._remove_test_db()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path)
        try:
            connection.executescript(
                """
                CREATE TABLE characters (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    discord_name TEXT NOT NULL,
                    name TEXT NOT NULL,
                    class_id INTEGER,
                    class_name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    background TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    agility INTEGER NOT NULL DEFAULT 0,
                    presence INTEGER NOT NULL DEFAULT 0,
                    strength INTEGER NOT NULL DEFAULT 0,
                    toughness INTEGER NOT NULL DEFAULT 0,
                    hp INTEGER NOT NULL DEFAULT 1,
                    max_hp INTEGER NOT NULL DEFAULT 1,
                    omens INTEGER NOT NULL DEFAULT 0,
                    silver INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO characters (user_id, discord_name, name, class_name)
                VALUES (10, 'Tester', 'Legacy Scvm', 'Classless');
                """
            )
            connection.commit()
        finally:
            connection.close()

        store = CharacterStore(self.db_path)
        migrated = store.get_character_by_id(1)

        self.assertIsNotNone(migrated)
        self.assertEqual(migrated.powers, 0)
        self.assertEqual(migrated.companions, [])

        connection = sqlite3.connect(self.db_path)
        try:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(characters)")}
            companion_table = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'character_companions'"
            ).fetchone()
        finally:
            connection.close()

        self.assertIn("powers", columns)
        self.assertIsNotNone(companion_table)


if __name__ == "__main__":
    unittest.main()
