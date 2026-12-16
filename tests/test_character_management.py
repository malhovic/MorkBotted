import sqlite3
import unittest
from pathlib import Path

from morkbotted.character import Character
from morkbotted.resources import set_character_resource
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

    def test_startup_preserves_invalid_legacy_resources_while_allowing_targeted_correction(self) -> None:
        store = CharacterStore(self.db_path)
        legacy = store.upsert(
            Character(
                user_id=12,
                discord_name="Legacy",
                name="Unclamped",
                hp=-5,
                max_hp=-2,
                omens=-3,
                powers=-4,
                silver=-10,
            )
        )
        assert legacy.id is not None

        reopened = CharacterStore(self.db_path)
        preserved = reopened.get_character_by_id(legacy.id)
        self.assertEqual(
            (preserved.hp, preserved.max_hp, preserved.omens, preserved.powers, preserved.silver),
            (-5, -2, -3, -4, -10),
        )

        set_character_resource(preserved, "powers", 1)
        reopened.upsert(preserved)
        corrected = CharacterStore(self.db_path).get_character_by_id(legacy.id)
        self.assertEqual(corrected.powers, 1)
        self.assertEqual((corrected.hp, corrected.max_hp, corrected.omens, corrected.silver), (-5, -2, -3, -10))

    def test_populated_pre_v2_database_migrates_without_data_loss_and_reopens_idempotently(self) -> None:
        self._remove_test_db()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(
                """
                CREATE TABLE classes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER,
                    slug TEXT NOT NULL,
                    name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    description TEXT NOT NULL,
                    starting_silver TEXT,
                    omen_die TEXT,
                    hp_formula TEXT,
                    ability_summary TEXT,
                    equipment_summary TEXT,
                    notes TEXT
                );
                CREATE TABLE class_features (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER,
                    class_id INTEGER,
                    reusable INTEGER NOT NULL DEFAULT 0,
                    category TEXT NOT NULL,
                    roll_label TEXT,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE
                );
                CREATE TABLE class_feature_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    class_id INTEGER NOT NULL,
                    class_feature_id INTEGER NOT NULL,
                    position INTEGER NOT NULL,
                    UNIQUE (class_id, class_feature_id),
                    FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE,
                    FOREIGN KEY (class_feature_id) REFERENCES class_features(id) ON DELETE CASCADE
                );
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
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE SET NULL
                );
                CREATE TABLE character_equipment (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    character_id INTEGER NOT NULL,
                    item_text TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    FOREIGN KEY (character_id) REFERENCES characters(id) ON DELETE CASCADE
                );
                CREATE TABLE character_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    character_id INTEGER NOT NULL,
                    note_text TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    FOREIGN KEY (character_id) REFERENCES characters(id) ON DELETE CASCADE
                );
                CREATE TABLE character_class_features (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    character_id INTEGER NOT NULL,
                    class_feature_id INTEGER NOT NULL,
                    position INTEGER NOT NULL,
                    FOREIGN KEY (character_id) REFERENCES characters(id) ON DELETE CASCADE,
                    FOREIGN KEY (class_feature_id) REFERENCES class_features(id) ON DELETE CASCADE
                );
                CREATE TABLE active_characters (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    character_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, user_id),
                    FOREIGN KEY (character_id) REFERENCES characters(id) ON DELETE CASCADE
                );

                INSERT INTO classes (
                    id, guild_id, slug, name, source, description, omen_die, hp_formula
                ) VALUES (500, 77, 'grave-botanist', 'Grave Botanist', 'Server homebrew',
                    'Cultivates corpse flowers.', 'd2', 'Toughness + d6');
                INSERT INTO class_features (
                    id, guild_id, class_id, reusable, category, roll_label, name, description, position
                ) VALUES (600, 77, 500, 1, 'gift', '1', 'Rootbound',
                    'Speak with roots that fed on the dead.', 1);
                INSERT INTO class_feature_links (id, class_id, class_feature_id, position)
                VALUES (650, 500, 600, 1);
                INSERT INTO characters (
                    id, user_id, discord_name, name, class_id, class_name, background, description,
                    agility, presence, strength, toughness, hp, max_hp, omens, silver
                ) VALUES (700, 42, 'LegacyPlayer', 'Moss', 500, 'Grave Botanist',
                    'Raised under a gallows.', 'Green-fingered and doomed.', 1, 2, -1, 0, 4, 6, 2, 90);
                INSERT INTO character_equipment (id, character_id, item_text, position)
                VALUES (701, 700, 'Portable corpse garden', 1);
                INSERT INTO character_notes (id, character_id, note_text, position)
                VALUES (702, 700, 'Owes the roots a body.', 1);
                INSERT INTO character_class_features (id, character_id, class_feature_id, position)
                VALUES (703, 700, 600, 1);
                INSERT INTO active_characters (guild_id, user_id, character_id)
                VALUES (77, 42, 700);
                """
            )
            connection.commit()
        finally:
            connection.close()

        first_open = CharacterStore(self.db_path)
        character = first_open.get_active_character(77, 42)
        self.assertIsNotNone(character)
        assert character is not None
        self.assertEqual(character.name, "Moss")
        self.assertEqual(character.background, "Raised under a gallows.")
        self.assertEqual(character.equipment, ["Portable corpse garden"])
        self.assertEqual(character.notes, ["Owes the roots a body."])
        self.assertEqual(character.powers, 0)
        self.assertEqual([feature.name for feature in character.selected_class_features()], ["Rootbound"])
        self.assertEqual(first_open.get_active_character(77, 42).id, 700)
        homebrew = first_open.find_class("Grave Botanist", 77)
        self.assertIsNotNone(homebrew)
        self.assertEqual([feature.name for feature in homebrew.features], ["Rootbound"])

        connection = sqlite3.connect(self.db_path)
        try:
            counts_before = {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in (
                    "classes", "class_features", "class_feature_links", "characters",
                    "character_equipment", "character_notes", "character_class_features", "active_characters",
                )
            }
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            connection.close()

        second_open = CharacterStore(self.db_path)
        self.assertEqual(second_open.get_active_character(77, 42).name, "Moss")
        connection = sqlite3.connect(self.db_path)
        try:
            counts_after = {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in counts_before
            }
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            connection.close()
        self.assertEqual(counts_after, counts_before)


if __name__ == "__main__":
    unittest.main()
