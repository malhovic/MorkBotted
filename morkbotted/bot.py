from __future__ import annotations

import os
import random
import re
import logging
from io import BytesIO
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from morkbotted.character import ABILITY_NAMES, EDITABLE_FIELDS, Character, ClassTemplate, normalize_ability_name
from morkbotted.creation import (
    CharacterCreationError,
    apply_class_selection,
    create_character_from_values,
    parse_int,
)
from morkbotted.generator import generate_random_character, supports_random_generation
from morkbotted.farewell import CLASSES as FAREWELL_CLASSES
from morkbotted.farewell import FAREWELL_EDITABLE_FIELDS
from morkbotted.farewell import STAT_NAMES as FAREWELL_STAT_NAMES
from morkbotted.farewell import (
    add_farewell_gear,
    explain_farewell_character,
    farewell_character_info_choices,
    find_farewell_class,
    format_farewell_class_info,
    generate_farewell_character,
    remove_farewell_gear,
    update_farewell_field,
)
from morkbotted.farewell_storage import FarewellCharacterStore
from morkbotted.features import use_character_feature
from morkbotted.omens import omen_status_text, roll_daily_omens
from morkbotted.numeric import validate_sqlite_integer
from morkbotted.powers import apply_power_action
from morkbotted.resources import adjust_character_resource, set_character_resource
from morkbotted.security import (
    MAX_EQUIPMENT_ITEMS,
    MAX_NOTES,
    escape_discord_text,
    member_has_gm_access,
    safe_export_filename,
    validate_text,
)
from morkbotted.storage import CharacterStore, NonPlayerCharacter, PartyLoot

DICE_PATTERN = re.compile(r"^(?P<count>\d*)d(?P<sides>\d+)(?P<modifier>[+-]\d+)?$", re.IGNORECASE)
DEFAULT_DR = 12
DISCORD_MESSAGE_LIMIT = 2000
ABILITY_ALIAS_SET = {"agi", "pre", "str", "tgh", "tough"}

logger = logging.getLogger(__name__)


def build_character_sheet(character: Character) -> str:
    return "\n".join(character.sheet_lines())


def build_class_summary(class_template: ClassTemplate) -> str:
    lines = [
        f"**{class_template.name}**",
        f"Source: {class_template.source}",
        class_template.description,
    ]
    if class_template.starting_silver:
        lines.append(f"Starting Silver: {class_template.starting_silver}")
    if class_template.omen_die:
        lines.append(f"Omen Die: {class_template.omen_die}")
    if class_template.hp_formula:
        lines.append(f"HP Formula: {class_template.hp_formula}")
    if class_template.ability_summary:
        lines.append(f"Ability Notes: {class_template.ability_summary}")
    if class_template.equipment_summary:
        lines.append(f"Equipment Notes: {class_template.equipment_summary}")
    if class_template.notes:
        lines.append(f"Extra Notes: {class_template.notes}")
    if class_template.features:
        lines.append("Features:")
        for feature in class_template.features:
            prefix = f"[{feature.roll_label}] " if feature.roll_label else ""
            lines.append(f"- {prefix}{feature.name}: {feature.description}")
    return "\n".join(lines)


def format_notes(character: Character) -> str:
    if not character.notes:
        return "No notes recorded."
    return "\n".join(f"{index}. {escape_discord_text(note)}" for index, note in enumerate(character.notes, start=1))


def add_character_note(character: Character, note: str) -> None:
    if len(character.notes) >= MAX_NOTES:
        raise ValueError(f"Characters can have at most {MAX_NOTES} notes.")
    clean_note = validate_text(note, "note", required=True)
    character.notes.append(clean_note)


def update_character_note(character: Character, note_number: int, note: str) -> None:
    clean_note = validate_text(note, "note", required=True)
    if not character.notes:
        raise ValueError("No notes recorded.")
    if note_number < 1 or note_number > len(character.notes):
        raise ValueError(f"Note number must be between 1 and {len(character.notes)}.")
    character.notes[note_number - 1] = clean_note


def remove_character_note(character: Character, note_number: int) -> str:
    if not character.notes:
        raise ValueError("No notes recorded.")
    if note_number < 1 or note_number > len(character.notes):
        raise ValueError(f"Note number must be between 1 and {len(character.notes)}.")
    return character.notes.pop(note_number - 1)


async def send_interaction_text(
    interaction: discord.Interaction,
    content: str,
    *,
    ephemeral: bool = False,
    filename: str = "response.txt",
) -> None:
    if len(content) <= DISCORD_MESSAGE_LIMIT:
        if interaction.response.is_done():
            await interaction.followup.send(content, ephemeral=ephemeral)
        else:
            await interaction.response.send_message(content, ephemeral=ephemeral)
        return

    payload = BytesIO(content.encode("utf-8"))
    discord_file = discord.File(payload, filename=filename)
    notice = "The complete response is attached as a text file. Preview:"
    preview_budget = DISCORD_MESSAGE_LIMIT - len(notice) - 12
    preview = content[:preview_budget].rsplit("\n", 1)[0]
    if not preview:
        preview = content[:preview_budget]
    message = f"{notice}\n```text\n{preview}\n```"
    if interaction.response.is_done():
        await interaction.followup.send(message, file=discord_file, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(message, file=discord_file, ephemeral=ephemeral)


def clamp_ability(value: int) -> int:
    return max(-3, min(6, value))


def roll_dice(expression: str) -> tuple[list[int], int, int]:
    match = DICE_PATTERN.match(expression.strip())
    if not match:
        raise ValueError("Dice notation must look like `d20`, `2d6`, or `3d8+2`.")

    count = int(match.group("count") or "1")
    sides = int(match.group("sides"))
    modifier = int(match.group("modifier") or "0")

    if count < 1 or count > 100:
        raise ValueError("Dice count must be between 1 and 100.")
    if sides < 2 or sides > 1000:
        raise ValueError("Die size must be between 2 and 1000.")

    rolls = [random.randint(1, sides) for _ in range(count)]
    return rolls, modifier, sum(rolls) + modifier


def run_getting_better(character: Character, mode: str, manual_choices: dict[str, str] | None = None) -> list[str]:
    summaries: list[str] = []
    manual_choices = manual_choices or {}

    for ability_name in ABILITY_NAMES:
        current_value = character.get_ability(ability_name)
        if mode == "auto":
            roll = random.randint(1, 6)
            if current_value <= 1:
                proposed_value = current_value - 1 if roll == 1 else current_value + 1
            else:
                proposed_value = current_value + 1 if roll >= current_value else current_value - 1

            new_value = clamp_ability(proposed_value)
            character.set_ability(ability_name, new_value)
            if new_value == current_value:
                summaries.append(
                    f"`{ability_name.title()}` stayed at `{new_value:+d}` from `d6({roll})` because it hit a cap"
                )
            else:
                summaries.append(f"`{ability_name.title()}` {current_value:+d} -> `{new_value:+d}` from `d6({roll})`")
            continue

        direction = manual_choices.get(ability_name, "stay")
        if direction == "up":
            new_value = clamp_ability(current_value + 1)
        elif direction == "down":
            new_value = clamp_ability(current_value - 1)
        else:
            new_value = current_value

        character.set_ability(ability_name, new_value)
        summaries.append(f"`{ability_name.title()}` {current_value:+d} -> `{new_value:+d}`")

    return summaries


def apply_omen_action(character: Character, action: str, amount: int | None = None) -> str:
    normalized = action.lower().strip()
    if normalized in {"", "status", "show", "recall"}:
        return omen_status_text(character)

    if normalized in {"roll", "daily", "newday", "new-day"}:
        rolled = roll_daily_omens(character)
        set_character_resource(character, "omens", rolled)
        return f"**{escape_discord_text(character.name)}** rolls daily omens and gets `{rolled}`. {omen_status_text(character)}"

    if normalized in {"set", "record"}:
        if amount is None:
            raise ValueError("Give the number of omens to record, like `/mork omens set 2`.")
        set_character_resource(character, "omens", amount)
        return f"**{escape_discord_text(character.name)}** now has `{character.omens}` omen(s) recorded. {omen_status_text(character)}"

    raise ValueError("Use `status`, `roll`, or `set`.")


def get_active_character_for_context(
    store: CharacterStore,
    user: discord.abc.User,
    guild_id: int | None,
) -> Character | None:
    if guild_id is not None:
        return store.get_active_character(guild_id, user.id)
    return store.get(user.id)


def require_interaction_guild_id(interaction: discord.Interaction) -> int | None:
    if interaction.guild_id is None:
        return None
    return interaction.guild_id


async def require_gm_access(interaction: discord.Interaction, gm_role_name: str | None) -> bool:
    if not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("Use this in a server so I can check GM access.", ephemeral=True)
        return False
    if member_has_gm_access(interaction.user, gm_role_name):
        return True

    if gm_role_name:
        message = f"You need the `{escape_discord_text(gm_role_name)}` role or Manage Server permission to use GM commands."
    else:
        message = "You need Manage Server permission to use GM commands."
    await interaction.response.send_message(message, ephemeral=True)
    return False


def format_gm_character_list(characters: list[Character]) -> str:
    if not characters:
        return "No active characters are registered for this server."
    lines = ["Active characters in this server:"]
    for character in characters:
        lines.append(
            f"- #{character.id} **{escape_discord_text(character.name)}** ({escape_discord_text(character.class_name)}) "
            f"played by {escape_discord_text(character.discord_name)}: HP `{character.hp}/{character.max_hp}`, "
            f"Omens `{character.omens}`, Powers `{character.powers}`, Silver `{character.silver}`"
        )
    return "\n".join(lines)


def format_party_loot(loot_items: list[PartyLoot]) -> str:
    if not loot_items:
        return "No party loot recorded for this server."
    lines = ["Party loot:"]
    for item in loot_items:
        notes = f" - {escape_discord_text(item.notes)}" if item.notes else ""
        lines.append(f"- #{item.id} {item.quantity}x {escape_discord_text(item.item_text)}{notes}")
    return "\n".join(lines)


def format_npc_list(npcs: list[NonPlayerCharacter]) -> str:
    if not npcs:
        return "No NPCs recorded for this server."
    lines = ["NPCs:"]
    for npc in npcs:
        disposition = f" [{escape_discord_text(npc.disposition)}]" if npc.disposition else ""
        summary = f": {escape_discord_text(npc.description)}" if npc.description else ""
        lines.append(f"- #{npc.id} **{escape_discord_text(npc.name)}**{disposition}{summary}")
    return "\n".join(lines)


def format_npc_detail(npc: NonPlayerCharacter) -> str:
    lines = [f"**{escape_discord_text(npc.name)}** #{npc.id}"]
    if npc.disposition:
        lines.append(f"Disposition: {escape_discord_text(npc.disposition)}")
    if npc.description:
        lines.append(f"Description: {escape_discord_text(npc.description)}")
    if npc.notes:
        lines.append(f"Notes: {escape_discord_text(npc.notes)}")
    return "\n".join(lines)


def optional_edit_value(value: str) -> str | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.casefold() in {"clear", "none", "blank"}:
        return ""
    return cleaned


def build_bot() -> commands.Bot:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    load_dotenv()
    data_dir = Path(os.getenv("DATA_DIR", "data"))
    db_path = Path(os.getenv("DB_PATH", str(data_dir / "morkbotted.db")))
    sync_guild_id = os.getenv("COMMAND_SYNC_GUILD_ID", "").strip()
    gm_role_name = os.getenv("GM_ROLE_NAME", "scvm-gm").strip() or None

    intents = discord.Intents.default()

    def no_prefix(_bot: commands.Bot, _message: discord.Message) -> list[str]:
        return []

    bot = commands.Bot(
        command_prefix=no_prefix,
        intents=intents,
        help_command=None,
        allowed_mentions=discord.AllowedMentions.none(),
    )
    store = CharacterStore(db_path)
    farewell_store = FarewellCharacterStore(db_path)
    slash_synced = False

    arms_group = app_commands.Group(
        name="arms",
        description="Farewell to Arms REDUX character tools.",
    )
    mork_group = app_commands.Group(
        name="mork",
        description="MÖRK BORG character and play tools.",
    )
    mork_gm_group = app_commands.Group(
        name="gm",
        description="MÖRK BORG GM and homebrew tools.",
    )
    mork_group.add_command(mork_gm_group)

    async def class_name_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        current_lower = current.lower()
        matches = [
            app_commands.Choice(name=class_template.name, value=class_template.name)
            for class_template in store.list_classes(interaction.guild_id)
            if not current_lower or current_lower in class_template.name.lower()
        ]
        return matches[:25]

    async def modifier_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        options = ["-3", "-2", "-1", "0", "+1", "+2", "+3", "+4", "+5", "+6"]
        return [
            app_commands.Choice(name=value, value=value)
            for value in options
            if not current or current in value
        ][:25]

    async def ability_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        current_lower = current.lower().strip()
        return [
            app_commands.Choice(name=ability.title(), value=ability)
            for ability in ABILITY_NAMES
            if not current_lower or current_lower in ability
        ][:25]

    async def editable_field_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        current_lower = current.lower().strip()
        return [
            app_commands.Choice(name=field_name, value=field_name)
            for field_name in sorted(EDITABLE_FIELDS)
            if not current_lower or current_lower in field_name
        ][:25]

    async def improvable_field_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        current_lower = current.lower().strip()
        fields = list(ABILITY_NAMES) + ["hp", "max_hp", "omens", "powers", "silver"]
        return [
            app_commands.Choice(name=field_name, value=field_name)
            for field_name in fields
            if not current_lower or current_lower in field_name
        ][:25]

    async def hp_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        options = [str(value) for value in range(1, 21)]
        return [
            app_commands.Choice(name=value, value=value)
            for value in options
            if not current or value.startswith(current)
        ][:25]

    async def omens_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        options = [str(value) for value in range(0, 7)]
        return [
            app_commands.Choice(name=value, value=value)
            for value in options
            if not current or value.startswith(current)
        ][:25]

    async def silver_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        options = ["0", "10", "20", "30", "40", "50", "60", "70", "80", "90", "100", "120", "150", "180", "200"]
        return [
            app_commands.Choice(name=value, value=value)
            for value in options
            if not current or value.startswith(current)
        ][:25]

    async def class_feature_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        class_name = str(getattr(interaction.namespace, "class_name", "") or "")
        class_template = store.find_class(class_name, interaction.guild_id)
        if class_template is None or not class_template.features:
            return []

        current_lower = current.lower().strip()
        choices: list[app_commands.Choice[str]] = []
        for feature in class_template.features:
            category = feature.category.replace("_", " ")
            roll_text = f"[{feature.roll_label}] " if feature.roll_label else ""
            name = f"{roll_text}{feature.name} ({category})"
            value = f"{category}: {feature.name}"
            searchable = f"{name} {value} {feature.description}".lower()
            if current_lower and current_lower not in searchable:
                continue
            choices.append(app_commands.Choice(name=name[:100], value=value[:100]))
        return choices[:25]

    async def selected_feature_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            return []
        current_lower = current.casefold().strip()
        choices = []
        for feature in character.selected_class_features():
            label = f"[{feature.roll_label}] {feature.name}" if feature.roll_label else feature.name
            searchable = f"{label} {feature.description}".casefold()
            if current_lower and current_lower not in searchable:
                continue
            choices.append(app_commands.Choice(name=label[:100], value=feature.name[:100]))
        return choices[:25]

    async def homebrew_class_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild_id is None:
            return []
        current_lower = current.lower().strip()
        choices = []
        for class_template in store.list_homebrew_classes(interaction.guild_id):
            label = f"#{class_template.id} {class_template.name}"
            if current_lower and current_lower not in label.lower():
                continue
            choices.append(app_commands.Choice(name=label[:100], value=str(class_template.id)))
        return choices[:25]

    async def homebrew_feature_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild_id is None:
            return []
        current_lower = current.lower().strip()
        choices = []
        for feature in store.list_homebrew_features(interaction.guild_id):
            category = feature.category.replace("_", " ")
            roll_text = f" [{feature.roll_label}]" if feature.roll_label else ""
            label = f"#{feature.id}{roll_text} {feature.name} ({category})"
            searchable = f"{label} {feature.description}".lower()
            if current_lower and current_lower not in searchable:
                continue
            choices.append(app_commands.Choice(name=label[:100], value=str(feature.id)))
        return choices[:25]

    async def character_name_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        current_lower = current.lower()
        matches = []
        for character in store.list_characters(interaction.user.id, include_archived=True):
            label = f"{character.name} [{character.status}] #{character.id}"
            if current_lower and current_lower not in label.lower():
                continue
            matches.append(app_commands.Choice(name=label[:100], value=str(character.id)))
        return matches[:25]

    async def farewell_class_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        current_lower = current.casefold().strip()
        return [
            app_commands.Choice(name=class_template.name, value=class_template.slug)
            for class_template in FAREWELL_CLASSES
            if not current_lower or current_lower in class_template.name.casefold()
        ][:25]

    async def farewell_character_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        current_lower = current.casefold().strip()
        choices = []
        for character in farewell_store.list(interaction.user.id):
            label = f"{character.name} ({character.class_name}) #{character.id}"
            if current_lower and current_lower not in label.casefold():
                continue
            choices.append(app_commands.Choice(name=label[:100], value=str(character.id)))
        return choices[:25]

    async def farewell_field_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        del interaction
        current_lower = current.casefold().strip()
        return [
            app_commands.Choice(name=field_name.replace("_", " ").title(), value=field_name)
            for field_name in FAREWELL_EDITABLE_FIELDS
            if not current_lower or current_lower in field_name.replace("_", " ")
        ][:25]

    async def farewell_info_autocomplete(
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            return []
        current_lower = current.casefold().strip()
        choices = []
        for label, value in farewell_character_info_choices(character):
            searchable = f"{label} {value}".casefold()
            if current_lower and current_lower not in searchable:
                continue
            choices.append(app_commands.Choice(name=label[:100], value=value[:100]))
        return choices[:25]

    @bot.event
    async def on_ready() -> None:
        nonlocal slash_synced
        if not slash_synced:
            if sync_guild_id:
                guild_object = discord.Object(id=int(sync_guild_id))
                bot.tree.copy_global_to(guild=guild_object)
                synced_commands = await bot.tree.sync(guild=guild_object)
                print(f"Synced {len(synced_commands)} slash command(s) to guild {sync_guild_id}.")
            synced_commands = await bot.tree.sync()
            print(f"Synced {len(synced_commands)} global slash command(s).")
            slash_synced = True
        print(f"Logged in as {bot.user} and ready to spread misery.")

    @bot.tree.command(name="ping", description="Check whether the bot is online and responding.")
    async def slash_ping(interaction: discord.Interaction) -> None:
        latency_ms = round(bot.latency * 1000)
        await interaction.response.send_message(f"Pong. Gateway latency: `{latency_ms}ms`", ephemeral=True)

    @bot.tree.command(name="helpmb", description="Show MorkBotted slash command help.")
    async def slash_helpmb(interaction: discord.Interaction) -> None:
        lines = [
            "MorkBotted uses slash commands only.",
            "**MORK BORG — `/mork`**",
            "`/mork create` build or import a character with helper fields",
            "`/mork scvmbirth` generate a ready-to-play random character",
            "`/mork sheet`, `/mork roster`, `/mork switch`, `/mork archive`, and `/mork delete` manage that roster",
            "`/mork class-info` explains a stored class; `/mork classes` lists them",
            "`/mork roll` rolls dice or tests an active character's ability",
            "`/mork omens`, `/mork powers`, and `/mork getting-better` handle daily resources and advancement",
            "`/mork feature-use` resolves supported selected class-feature rolls",
            "`/mork gm` contains server party, NPC, loot, and homebrew tools",
            "",
            "**Farewell to Arms REDUX — `/arms`**",
            "`/arms enlist` generate a separate Farewell to Arms REDUX grvnt",
            "`/arms class-info` explains a class; `/arms info` explains anything on your active sheet",
            "`/arms sheet`, `/arms roster`, `/arms switch`, `/arms set`, and `/arms delete` manage that roster",
        ]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @mork_group.command(name="classes", description="List the class templates stored in the bot database.")
    async def slash_classes(interaction: discord.Interaction) -> None:
        class_names = [class_template.name for class_template in store.list_classes(interaction.guild_id)]
        await interaction.response.send_message(
            "Available classes:\n" + "\n".join(f"- {name}" for name in class_names),
            ephemeral=True,
        )

    @mork_group.command(name="class-info", description="Show details for one stored class.")
    @app_commands.describe(class_name="Stored class name")
    @app_commands.autocomplete(class_name=class_name_autocomplete)
    async def slash_classinfo(interaction: discord.Interaction, class_name: str) -> None:
        class_template = store.find_class(class_name, interaction.guild_id)
        if class_template is None:
            await interaction.response.send_message(
                f"No stored class named `{escape_discord_text(class_name)}`. Try `/mork classes` first.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(build_class_summary(class_template), ephemeral=True)

    @mork_group.command(name="roster", description="List your saved characters and their status.")
    async def slash_characters(interaction: discord.Interaction) -> None:
        characters = store.list_characters(interaction.user.id, include_archived=True)
        if not characters:
            await interaction.response.send_message("You do not have any saved characters yet. Start with `/mork create`.", ephemeral=True)
            return
        active_id = None
        if interaction.guild_id is not None:
            active_character = store.get_active_character(interaction.guild_id, interaction.user.id)
            active_id = active_character.id if active_character else None
        lines = []
        for character in characters:
            active_marker = " <- active here" if active_id == character.id else ""
            lines.append(
                f"- #{character.id} **{escape_discord_text(character.name)}** "
                f"[{escape_discord_text(character.status)}] ({escape_discord_text(character.class_name)}){active_marker}"
            )
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @mork_group.command(name="switch", description="Set your active character for this server.")
    @app_commands.describe(character="Character name or id")
    @app_commands.autocomplete(character=character_name_autocomplete)
    async def slash_character_switch(interaction: discord.Interaction, character: str) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message("Use this in a server so I can store your active character for that server.", ephemeral=True)
            return
        selected = store.find_character(interaction.user.id, character, include_archived=False, guild_id=interaction.guild_id)
        if selected is None:
            await interaction.response.send_message("I couldn't find an active character matching that selection.", ephemeral=True)
            return
        if selected.id is None:
            await interaction.response.send_message("That character is missing an internal id and cannot be activated.", ephemeral=True)
            return
        store.set_active_character(interaction.guild_id, interaction.user.id, selected.id)
        await interaction.response.send_message(
            f"Active character for this server is now **{escape_discord_text(selected.name)}**.",
            ephemeral=True,
        )

    @mork_group.command(name="archive", description="Mark one of your characters as archived, dead, or NPC.")
    @app_commands.describe(character="Character name or id", status="New stored status")
    @app_commands.autocomplete(character=character_name_autocomplete)
    @app_commands.choices(
        status=[
            app_commands.Choice(name="Archived", value="archived"),
            app_commands.Choice(name="Dead", value="dead"),
            app_commands.Choice(name="NPC", value="npc"),
            app_commands.Choice(name="Active", value="active"),
        ]
    )
    async def slash_character_archive(
        interaction: discord.Interaction,
        character: str,
        status: str,
    ) -> None:
        selected = store.find_character(interaction.user.id, character, include_archived=True, guild_id=interaction.guild_id)
        if selected is None or selected.id is None:
            await interaction.response.send_message("I couldn't find a character matching that selection.", ephemeral=True)
            return
        updated = store.set_character_status(selected.id, status)
        if updated is None:
            await interaction.response.send_message("I couldn't update that character.", ephemeral=True)
            return
        if interaction.guild_id is not None and status in {"archived", "dead", "npc"}:
            active_character = store.get_active_character(interaction.guild_id, interaction.user.id)
            if active_character and active_character.id == updated.id:
                replacement = next((item for item in store.list_characters(interaction.user.id) if item.id != updated.id), None)
                if replacement and replacement.id is not None:
                    store.set_active_character(interaction.guild_id, interaction.user.id, replacement.id)
                else:
                    store.clear_active_character(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(
            f"Character **{escape_discord_text(updated.name)}** is now marked `{escape_discord_text(updated.status)}`.",
            ephemeral=True,
        )

    @mork_group.command(name="delete", description="Permanently delete one of your saved characters.")
    @app_commands.describe(character="Character name or id")
    @app_commands.autocomplete(character=character_name_autocomplete)
    async def slash_character_delete(interaction: discord.Interaction, character: str) -> None:
        selected = store.find_character(interaction.user.id, character, include_archived=True, guild_id=interaction.guild_id)
        if selected is None or selected.id is None:
            await interaction.response.send_message("I couldn't find a character matching that selection.", ephemeral=True)
            return
        deleted = store.delete_character(selected.id, interaction.user.id)
        if not deleted:
            await interaction.response.send_message("I couldn't delete that character.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Deleted character **{escape_discord_text(selected.name)}**.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="characters", description="List active characters for this server only.")
    @app_commands.guild_only()
    async def slash_gm_characters(interaction: discord.Interaction) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope the party list correctly.", ephemeral=True)
            return
        await interaction.response.send_message(
            format_gm_character_list(store.list_active_characters_for_guild(guild_id)),
            ephemeral=True,
        )

    @mork_gm_group.command(name="party-loot", description="List party loot for this server.")
    @app_commands.guild_only()
    async def slash_gm_party_loot(interaction: discord.Interaction) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope the loot correctly.", ephemeral=True)
            return
        await send_interaction_text(
            interaction,
            format_party_loot(store.list_party_loot(guild_id)),
            ephemeral=True,
            filename="party_loot.txt",
        )

    @mork_gm_group.command(name="loot-add", description="Add shared party loot for this server.")
    @app_commands.guild_only()
    @app_commands.describe(item="Loot item", quantity="How many", notes="Optional GM-facing notes")
    async def slash_gm_party_loot_add(
        interaction: discord.Interaction,
        item: str,
        quantity: int = 1,
        notes: str = "",
    ) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope the loot correctly.", ephemeral=True)
            return
        try:
            clean_item = validate_text(item, "loot_item", required=True)
            clean_notes = validate_text(notes, "loot_notes")
            loot = store.add_party_loot(guild_id, clean_item, quantity, clean_notes)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Added party loot #{loot.id}: {loot.quantity}x {escape_discord_text(loot.item_text)}",
            ephemeral=True,
        )

    @mork_gm_group.command(name="loot-remove", description="Remove shared party loot by id.")
    @app_commands.guild_only()
    @app_commands.describe(loot_id="Loot id from `/mork gm party-loot`")
    async def slash_gm_party_loot_remove(interaction: discord.Interaction, loot_id: int) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope the loot correctly.", ephemeral=True)
            return
        removed = store.remove_party_loot(guild_id, loot_id)
        if removed is None:
            await interaction.response.send_message(f"No party loot #{loot_id} exists in this server.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Removed party loot #{removed.id}: {removed.quantity}x {escape_discord_text(removed.item_text)}",
            ephemeral=True,
        )

    @mork_gm_group.command(name="npcs", description="List NPCs for this server.")
    @app_commands.guild_only()
    async def slash_gm_npcs(interaction: discord.Interaction) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope NPCs correctly.", ephemeral=True)
            return
        await send_interaction_text(
            interaction,
            format_npc_list(store.list_npcs(guild_id)),
            ephemeral=True,
            filename="npcs.txt",
        )

    @mork_gm_group.command(name="npc", description="Show one NPC for this server.")
    @app_commands.guild_only()
    @app_commands.describe(npc_id="NPC id from `/mork gm npcs`")
    async def slash_gm_npc(interaction: discord.Interaction, npc_id: int) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope NPCs correctly.", ephemeral=True)
            return
        npc = store.get_npc(guild_id, npc_id)
        if npc is None:
            await interaction.response.send_message(f"No NPC #{npc_id} exists in this server.", ephemeral=True)
            return
        await interaction.response.send_message(format_npc_detail(npc), ephemeral=True)

    @mork_gm_group.command(name="npc-create", description="Create an NPC for this server.")
    @app_commands.guild_only()
    @app_commands.describe(
        name="NPC name",
        description="What the players can know or notice",
        disposition="Hostile, wary, helpful, doomed, etc.",
        notes="Private GM notes",
    )
    async def slash_gm_npc_create(
        interaction: discord.Interaction,
        name: str,
        description: str = "",
        disposition: str = "",
        notes: str = "",
    ) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope NPCs correctly.", ephemeral=True)
            return
        try:
            npc = store.create_npc(
                guild_id,
                name=validate_text(name, "npc_name", required=True),
                description=validate_text(description, "npc_description"),
                disposition=validate_text(disposition, "npc_disposition"),
                notes=validate_text(notes, "npc_notes"),
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Created NPC #{npc.id}: **{escape_discord_text(npc.name)}**",
            ephemeral=True,
        )

    @mork_gm_group.command(name="classes", description="List this server's homebrew classes.")
    @app_commands.guild_only()
    async def slash_gm_classes(interaction: discord.Interaction) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew classes correctly.", ephemeral=True)
            return
        classes = store.list_homebrew_classes(guild_id)
        if not classes:
            await interaction.response.send_message("No homebrew classes recorded for this server.", ephemeral=True)
            return
        lines = ["Server homebrew classes:"]
        for class_template in classes:
            feature_count = len(class_template.features)
            feature_text = f" - {feature_count} linked feature(s)" if feature_count else ""
            lines.append(f"- #{class_template.id} **{escape_discord_text(class_template.name)}**{feature_text}")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @mork_gm_group.command(name="class-create", description="Create a server homebrew class.")
    @app_commands.guild_only()
    @app_commands.describe(
        name="The class name players will pick, such as Grave Botanist",
        description="Short plain-language class summary shown on sheets",
        source="Where this came from, such as GM homebrew or a zine name",
        hp_formula="Starting HP rule, such as Toughness + d6",
        omen_die="Daily omen die or rule, such as d2 or d4",
        ability_summary="Ability changes or reminders, such as Presence +2",
        equipment_summary="Starting gear or equipment notes",
        notes="Any extra class rules or reminders",
    )
    async def slash_gm_class_create(
        interaction: discord.Interaction,
        name: str,
        description: str,
        source: str = "Server homebrew",
        hp_formula: str = "",
        omen_die: str = "",
        ability_summary: str = "",
        equipment_summary: str = "",
        notes: str = "",
    ) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew classes correctly.", ephemeral=True)
            return
        try:
            class_template = store.create_homebrew_class(
                guild_id,
                name=name,
                description=description,
                source=source,
                hp_formula=hp_formula,
                omen_die=omen_die,
                ability_summary=ability_summary,
                equipment_summary=equipment_summary,
                notes=notes,
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Created server class **{escape_discord_text(class_template.name)}**. Players can now find it in class autocomplete.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="class-edit", description="Edit one server homebrew class.")
    @app_commands.guild_only()
    @app_commands.describe(
        class_name="Pick the homebrew class to change",
        name="New class name; leave blank to keep it",
        description="New class summary; leave blank to keep it",
        source="New source label; type clear to erase",
        hp_formula="New HP rule; type clear to erase",
        omen_die="New omen rule; type clear to erase",
        ability_summary="New ability notes; type clear to erase",
        equipment_summary="New equipment notes; type clear to erase",
        notes="New extra notes; type clear to erase",
    )
    @app_commands.autocomplete(class_name=homebrew_class_autocomplete)
    async def slash_gm_class_edit(
        interaction: discord.Interaction,
        class_name: str,
        name: str = "",
        description: str = "",
        source: str = "",
        hp_formula: str = "",
        omen_die: str = "",
        ability_summary: str = "",
        equipment_summary: str = "",
        notes: str = "",
    ) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew classes correctly.", ephemeral=True)
            return
        try:
            class_template = store.update_homebrew_class(
                guild_id,
                class_name,
                name=optional_edit_value(name),
                description=optional_edit_value(description),
                source=optional_edit_value(source),
                hp_formula=optional_edit_value(hp_formula),
                omen_die=optional_edit_value(omen_die),
                ability_summary=optional_edit_value(ability_summary),
                equipment_summary=optional_edit_value(equipment_summary),
                notes=optional_edit_value(notes),
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Updated server class **{escape_discord_text(class_template.name)}**.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="class-delete", description="Delete one server homebrew class.")
    @app_commands.guild_only()
    @app_commands.describe(class_name="Pick the homebrew class to delete")
    @app_commands.autocomplete(class_name=homebrew_class_autocomplete)
    async def slash_gm_class_delete(interaction: discord.Interaction, class_name: str) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew classes correctly.", ephemeral=True)
            return
        deleted = store.delete_homebrew_class(guild_id, class_name)
        if deleted is None:
            await interaction.response.send_message("No homebrew class in this server matches that name or id.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Deleted server class **{escape_discord_text(deleted.name)}**. Existing characters keep the class name text, but the template link is removed.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="feature-create", description="Create a reusable server homebrew class feature.")
    @app_commands.guild_only()
    @app_commands.describe(
        name="Feature name players will see, such as Rootbound",
        description="What the feature does in play",
        category="Feature group, such as gift, relic, beast form, or specialty",
        roll_label="Optional table result, such as 1 or 2-3",
    )
    async def slash_gm_feature_create(
        interaction: discord.Interaction,
        name: str,
        description: str,
        category: str = "feature",
        roll_label: str = "",
    ) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew features correctly.", ephemeral=True)
            return
        try:
            feature = store.create_homebrew_feature(
                guild_id,
                category=category,
                name=name,
                description=description,
                roll_label=roll_label,
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Created server feature #{feature.id}: **{escape_discord_text(feature.name)}**. Link it with `/mork gm feature-link`.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="feature-edit", description="Edit one reusable server feature.")
    @app_commands.guild_only()
    @app_commands.describe(
        feature="Pick the reusable feature to change",
        name="New feature name; leave blank to keep it",
        description="New rules text; leave blank to keep it",
        category="New group, such as gift or relic; leave blank to keep it",
        roll_label="New table result; type clear to erase",
    )
    @app_commands.autocomplete(feature=homebrew_feature_autocomplete)
    async def slash_gm_feature_edit(
        interaction: discord.Interaction,
        feature: str,
        name: str = "",
        description: str = "",
        category: str = "",
        roll_label: str = "",
    ) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew features correctly.", ephemeral=True)
            return
        try:
            updated = store.update_homebrew_feature(
                guild_id,
                feature,
                name=optional_edit_value(name),
                description=optional_edit_value(description),
                category=optional_edit_value(category),
                roll_label=optional_edit_value(roll_label),
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Updated server feature #{updated.id}: **{escape_discord_text(updated.name)}**.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="feature-delete", description="Delete one reusable server feature.")
    @app_commands.guild_only()
    @app_commands.describe(feature="Pick the reusable feature to delete")
    @app_commands.autocomplete(feature=homebrew_feature_autocomplete)
    async def slash_gm_feature_delete(interaction: discord.Interaction, feature: str) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew features correctly.", ephemeral=True)
            return
        deleted = store.delete_homebrew_feature(guild_id, feature)
        if deleted is None:
            await interaction.response.send_message("No homebrew feature in this server matches that name or id.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Deleted server feature #{deleted.id}: **{escape_discord_text(deleted.name)}**. It is removed from linked classes and character selections.",
            ephemeral=True,
        )

    @mork_gm_group.command(name="features", description="List reusable homebrew features for this server.")
    @app_commands.guild_only()
    async def slash_gm_features(interaction: discord.Interaction) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew features correctly.", ephemeral=True)
            return
        features = store.list_homebrew_features(guild_id)
        if not features:
            await interaction.response.send_message("No reusable homebrew features recorded for this server.", ephemeral=True)
            return
        lines = ["Reusable homebrew features:"]
        for feature in features:
            roll_text = f" [{escape_discord_text(feature.roll_label)}]" if feature.roll_label else ""
            lines.append(
                f"- #{feature.id}{roll_text} **{escape_discord_text(feature.name)}** "
                f"({escape_discord_text(feature.category.replace('_', ' '))})"
            )
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @mork_gm_group.command(name="feature-link", description="Attach a reusable server feature to a class.")
    @app_commands.guild_only()
    @app_commands.describe(
        feature="Pick the reusable feature to add to a class",
        class_name="Pick the class that should offer this feature",
    )
    @app_commands.autocomplete(feature=homebrew_feature_autocomplete, class_name=class_name_autocomplete)
    async def slash_gm_feature_link(interaction: discord.Interaction, feature: str, class_name: str) -> None:
        if not await require_gm_access(interaction, gm_role_name):
            return
        guild_id = require_interaction_guild_id(interaction)
        if guild_id is None:
            await interaction.response.send_message("Use this in a server so I can scope homebrew features correctly.", ephemeral=True)
            return
        try:
            class_template = store.link_feature_to_class(guild_id, feature, class_name)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Linked that feature to **{escape_discord_text(class_template.name)}**. Players will see it in feature autocomplete for this server.",
            ephemeral=True,
        )

    @mork_group.command(name="scvmbirth", description="Generate a ready-to-play random character.")
    @app_commands.describe(
        class_name="Optional class to force instead of rolling from the catalog",
        name="Optional character name; leave blank to generate one",
    )
    @app_commands.autocomplete(class_name=class_name_autocomplete)
    async def slash_scvmbirth(
        interaction: discord.Interaction,
        class_name: str | None = None,
        name: str | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        if class_name:
            class_template = store.find_class(class_name, interaction.guild_id)
            if class_template is None:
                await interaction.followup.send(
                    f"No stored class named `{escape_discord_text(class_name)}`. Try `/mork classes` first.",
                    ephemeral=True,
                )
                return
            if not supports_random_generation(class_template):
                await interaction.followup.send(
                    f"**{escape_discord_text(class_template.name)}** does not have structured scvmbirth rules yet. "
                    "Use `/mork create` to build a character from that template.",
                    ephemeral=True,
                )
                return
        else:
            classes = [
                class_template
                for class_template in store.list_classes(interaction.guild_id)
                if supports_random_generation(class_template)
            ]
            if not classes:
                await interaction.followup.send(
                    "No stored classes are available yet, so I can't generate a character.",
                    ephemeral=True,
                )
                return
            class_template = random.choice(classes)

        try:
            clean_name = validate_text(name, "name") if name else ""
            character = generate_random_character(
                class_template=class_template,
                user_id=interaction.user.id,
                discord_name=interaction.user.display_name,
                name=clean_name,
            )
            character = store.upsert(character, interaction.guild_id)
        except ValueError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        if interaction.guild_id is not None and character.id is not None:
            store.set_active_character(interaction.guild_id, interaction.user.id, character.id)
        await send_interaction_text(
            interaction,
            f"Scvm birthed.\n{build_character_sheet(character)}",
            ephemeral=True,
            filename="scvmbirth.txt",
        )

    @mork_group.command(name="sheet", description="Show your saved character sheet.")
    async def slash_sheet(interaction: discord.Interaction) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        await send_interaction_text(
            interaction,
            build_character_sheet(character),
            ephemeral=True,
            filename=safe_export_filename(character.id, character.name),
        )

    @mork_group.command(name="export", description="Export your saved character sheet as a text file.")
    async def slash_export(interaction: discord.Interaction) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        payload = BytesIO(character.export_text().encode("utf-8"))
        await interaction.response.send_message(
            content=f"Export for **{escape_discord_text(character.name)}**",
            file=discord.File(payload, filename=safe_export_filename(character.id, character.name)),
            ephemeral=True,
        )

    @mork_group.command(name="roll", description="Roll dice or roll one of your character abilities.")
    @app_commands.describe(target="Dice expression like 2d6+1 or an ability like presence", dr="Difficulty rating")
    async def slash_roll(interaction: discord.Interaction, target: str, dr: int = DEFAULT_DR) -> None:
        lowered = target.lower().strip()
        if lowered in ABILITY_NAMES or lowered in ABILITY_ALIAS_SET:
            character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
            if character is None:
                await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
                return
            ability_name = normalize_ability_name(lowered)
            modifier = character.get_ability(ability_name)
            die = random.randint(1, 20)
            total = die + modifier
            outcome = "Success" if total >= dr else "Failure"
            await interaction.response.send_message(
                f"**{escape_discord_text(character.name)}** rolls `{ability_name.title()}`: "
                f"`d20({die}) {modifier:+d} = {total}` vs DR `{dr}` -> **{outcome}**"
            )
            return

        try:
            rolls, modifier, total = roll_dice(lowered)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        modifier_text = f" {modifier:+d}" if modifier else ""
        await interaction.response.send_message(f"Rolled `{target}` -> {rolls}{modifier_text} = **{total}**")

    @mork_group.command(name="create", description="Create a new character and make it active in this server.")
    @app_commands.describe(
        name="Character name",
        class_name="Stored class name or custom class label",
        agility="Agility modifier like -1 or +2",
        presence="Presence modifier like -1 or +2",
        strength="Strength modifier like -1 or +2",
        toughness="Toughness modifier like -1 or +2",
        hp="Current HP",
        max_hp="Maximum HP",
        omens="Current Omens",
        powers="Current daily Power uses",
        silver="Current silver",
        background="Short background",
        description="Short character description",
        equipment="Comma-separated equipment",
        class_feature="Optional class feature, like beast form: Flayed and Dripping Wolf",
        notes="Comma-separated notes",
    )
    @app_commands.autocomplete(
        class_name=class_name_autocomplete,
        agility=modifier_autocomplete,
        presence=modifier_autocomplete,
        strength=modifier_autocomplete,
        toughness=modifier_autocomplete,
        hp=hp_autocomplete,
        max_hp=hp_autocomplete,
        omens=omens_autocomplete,
        powers=omens_autocomplete,
        silver=silver_autocomplete,
        class_feature=class_feature_autocomplete,
    )
    async def slash_create(
        interaction: discord.Interaction,
        name: str,
        class_name: str,
        agility: str,
        presence: str,
        strength: str,
        toughness: str,
        hp: str,
        max_hp: str,
        omens: str,
        silver: str,
        background: str = "",
        description: str = "",
        equipment: str = "",
        class_feature: str = "",
        notes: str = "",
        powers: str = "0",
    ) -> None:
        try:
            character = create_character_from_values(
                store,
                user_id=interaction.user.id,
                discord_name=interaction.user.display_name,
                name=name,
                class_name=class_name,
                background=background,
                description=description,
                agility=agility,
                presence=presence,
                strength=strength,
                toughness=toughness,
                hp=hp,
                max_hp=max_hp,
                omens=omens,
                powers=powers,
                silver=silver,
                equipment=equipment,
                notes=notes,
                class_feature=class_feature,
                guild_id=interaction.guild_id,
            )
        except CharacterCreationError as error:
            await interaction.response.send_message(f"I couldn't save that character. {error}", ephemeral=True)
            return
        if interaction.guild_id is not None and character.id is not None:
            store.set_active_character(interaction.guild_id, interaction.user.id, character.id)
        await send_interaction_text(
            interaction,
            f"Character saved.\n{build_character_sheet(character)}",
            ephemeral=True,
            filename=safe_export_filename(character.id, character.name),
        )

    @mork_group.command(name="set-stat", description="Set one of your ability modifiers.")
    @app_commands.describe(ability="Ability name", value="Modifier like -1, 0, or +2")
    @app_commands.autocomplete(ability=ability_autocomplete, value=modifier_autocomplete)
    async def slash_setstat(interaction: discord.Interaction, ability: str, value: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        try:
            normalized = normalize_ability_name(ability)
            parsed_value = parse_int(value)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        character.discord_name = interaction.user.display_name
        character.set_ability(normalized, parsed_value)
        store.upsert(character)
        await interaction.response.send_message(
            f"{normalized.title()} set to `{parsed_value:+d}` for **{escape_discord_text(character.name)}**.",
            ephemeral=True,
        )

    @mork_group.command(name="omens", description="Show, roll, or record your current daily Omens.")
    @app_commands.describe(action="Show current omens, roll today's omens, or record a manual count", amount="Required when action is set")
    @app_commands.choices(
        action=[
            app_commands.Choice(name="Status", value="status"),
            app_commands.Choice(name="Roll daily omens", value="roll"),
            app_commands.Choice(name="Set current omens", value="set"),
        ]
    )
    async def slash_omens(interaction: discord.Interaction, action: str = "status", amount: int | None = None) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return

        try:
            message = apply_omen_action(character, action, amount)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return

        character.discord_name = interaction.user.display_name
        if action.lower().strip() in {"roll", "daily", "newday", "new-day", "set", "record"}:
            store.upsert(character)
        await interaction.response.send_message(message, ephemeral=True)

    @mork_group.command(name="powers", description="Show, roll, or record daily Power uses.")
    @app_commands.describe(
        action="Show current uses, roll Presence + d4 for the day, or record a manual count",
        amount="Required when action is set",
    )
    @app_commands.choices(
        action=[
            app_commands.Choice(name="Status", value="status"),
            app_commands.Choice(name="Roll daily Powers", value="roll"),
            app_commands.Choice(name="Set current Powers", value="set"),
        ]
    )
    async def slash_powers(
        interaction: discord.Interaction,
        action: str = "status",
        amount: int | None = None,
    ) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        try:
            message = apply_power_action(character, action, amount)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        if action.casefold().strip() in {"roll", "daily", "newday", "new-day", "set", "record"}:
            character.discord_name = interaction.user.display_name
            store.upsert(character)
        await interaction.response.send_message(message, ephemeral=True)

    @mork_group.command(name="feature-use", description="Show or roll an active character's selected class feature.")
    @app_commands.describe(feature="Selected class feature to use")
    @app_commands.autocomplete(feature=selected_feature_autocomplete)
    async def slash_feature_use(interaction: discord.Interaction, feature: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        try:
            message = use_character_feature(character, feature)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(message, ephemeral=True)

    @mork_group.command(name="set-field", description="Update one saved character field.")
    @app_commands.describe(field_name="Field such as hp, background, or class_name", value="New value")
    @app_commands.autocomplete(field_name=editable_field_autocomplete)
    async def slash_setfield(interaction: discord.Interaction, field_name: str, value: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        normalized = field_name.lower().strip()
        if normalized not in EDITABLE_FIELDS:
            choices = ", ".join(sorted(EDITABLE_FIELDS))
            await interaction.response.send_message(
                f"Unknown field '{field_name}'. Use one of: {choices}.",
                ephemeral=True,
            )
            return

        try:
            character.discord_name = interaction.user.display_name
            if normalized in {"hp", "max_hp", "omens", "powers", "silver"}:
                set_character_resource(character, normalized, parse_int(value))
            elif normalized == "class_name":
                apply_class_selection(store, character, validate_text(value, "class_name"), interaction.guild_id)
            else:
                setattr(character, normalized, validate_text(value, normalized))
            store.upsert(character)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return

        await interaction.response.send_message(
            f"{normalized} updated for **{escape_discord_text(character.name)}**.",
            ephemeral=True,
        )

    @mork_group.command(name="improve", description="Adjust a saved stat or tracked field by a delta.")
    @app_commands.describe(field_name="Ability, hp, max_hp, omens, or silver", delta="Adjustment like +1 or -2")
    @app_commands.autocomplete(field_name=improvable_field_autocomplete)
    async def slash_improve(interaction: discord.Interaction, field_name: str, delta: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        normalized = field_name.lower().strip()
        try:
            amount = parse_int(delta)
            if normalized in ABILITY_NAMES:
                new_value = validate_sqlite_integer(character.get_ability(normalized) + amount)
                character.set_ability(normalized, new_value)
            elif normalized in {"hp", "max_hp", "omens", "powers", "silver"}:
                new_value = adjust_character_resource(character, normalized, amount)
            else:
                allowed = ", ".join(list(ABILITY_NAMES) + ["hp", "max_hp", "omens", "powers", "silver"])
                await interaction.response.send_message(
                    f"Unknown improvement field '{field_name}'. Use one of: {allowed}.",
                    ephemeral=True,
                )
                return
        except ValueError as error:
            message = str(error)
            if "invalid literal" in message:
                message = "The delta must be a whole number like `+1` or `-2`."
            await interaction.response.send_message(message, ephemeral=True)
            return

        character.discord_name = interaction.user.display_name
        store.upsert(character)
        await interaction.response.send_message(
            f"{normalized} adjusted by `{amount:+d}`. New value for **{escape_discord_text(character.name)}**: `{new_value:+d}`",
            ephemeral=True,
        )

    @mork_group.command(name="add-item", description="Add one item to your equipment list.")
    async def slash_additem(interaction: discord.Interaction, item: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        character.discord_name = interaction.user.display_name
        if len(character.equipment) >= MAX_EQUIPMENT_ITEMS:
            await interaction.response.send_message(
                f"Characters can have at most {MAX_EQUIPMENT_ITEMS} equipment entries.",
                ephemeral=True,
            )
            return
        try:
            clean_item = validate_text(item, "equipment", required=True)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        character.equipment.append(clean_item)
        store.upsert(character)
        await interaction.response.send_message(
            f"Added `{escape_discord_text(clean_item)}` to **{escape_discord_text(character.name)}**.",
            ephemeral=True,
        )

    @mork_group.command(name="remove-item", description="Remove one item from your equipment list.")
    async def slash_removeitem(interaction: discord.Interaction, item: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        target = item.strip()
        try:
            character.equipment.remove(target)
        except ValueError:
            await interaction.response.send_message(
                f"`{escape_discord_text(target)}` was not found on your equipment list.",
                ephemeral=True,
            )
            return
        store.upsert(character)
        await interaction.response.send_message(
            f"Removed `{escape_discord_text(target)}` from **{escape_discord_text(character.name)}**.",
            ephemeral=True,
        )

    @mork_group.command(name="add-note", description="Add one note to your character.")
    async def slash_addnote(interaction: discord.Interaction, note: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        try:
            add_character_note(character, note)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        character.discord_name = interaction.user.display_name
        store.upsert(character)
        await interaction.response.send_message(
            f"Added note to **{escape_discord_text(character.name)}**.\n{format_notes(character)}",
            ephemeral=True,
        )

    @mork_group.command(name="notes", description="List your character notes with note numbers.")
    async def slash_notes(interaction: discord.Interaction) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Notes for **{escape_discord_text(character.name)}**:\n{format_notes(character)}",
            ephemeral=True,
        )

    @mork_group.command(name="edit-note", description="Replace one numbered character note.")
    @app_commands.describe(note_number="Number from `/mork notes`", note="Replacement note text")
    async def slash_editnote(interaction: discord.Interaction, note_number: int, note: str) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        try:
            update_character_note(character, note_number, note)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        character.discord_name = interaction.user.display_name
        store.upsert(character)
        await interaction.response.send_message(
            f"Updated note `{note_number}` for **{escape_discord_text(character.name)}**.\n{format_notes(character)}",
            ephemeral=True,
        )

    @mork_group.command(name="remove-note", description="Remove one numbered character note.")
    @app_commands.describe(note_number="Number from `/mork notes`")
    async def slash_removenote(interaction: discord.Interaction, note_number: int) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return
        try:
            removed_note = remove_character_note(character, note_number)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        character.discord_name = interaction.user.display_name
        store.upsert(character)
        await interaction.response.send_message(
            f"Removed note `{note_number}` from **{escape_discord_text(character.name)}**: "
            f"{escape_discord_text(removed_note)}\n{format_notes(character)}",
            ephemeral=True,
        )

    @mork_group.command(name="getting-better", description="Apply post-session stat changes.")
    @app_commands.describe(
        mode="Automatic rolls or manual stat choices",
        agility="Manual Agility result",
        presence="Manual Presence result",
        strength="Manual Strength result",
        toughness="Manual Toughness result",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Automatic", value="auto"),
            app_commands.Choice(name="Manual", value="manual"),
        ],
        agility=[
            app_commands.Choice(name="Up", value="up"),
            app_commands.Choice(name="Down", value="down"),
            app_commands.Choice(name="Stay", value="stay"),
        ],
        presence=[
            app_commands.Choice(name="Up", value="up"),
            app_commands.Choice(name="Down", value="down"),
            app_commands.Choice(name="Stay", value="stay"),
        ],
        strength=[
            app_commands.Choice(name="Up", value="up"),
            app_commands.Choice(name="Down", value="down"),
            app_commands.Choice(name="Stay", value="stay"),
        ],
        toughness=[
            app_commands.Choice(name="Up", value="up"),
            app_commands.Choice(name="Down", value="down"),
            app_commands.Choice(name="Stay", value="stay"),
        ],
    )
    async def slash_gettingbetter(
        interaction: discord.Interaction,
        mode: str,
        agility: str | None = None,
        presence: str | None = None,
        strength: str | None = None,
        toughness: str | None = None,
    ) -> None:
        character = get_active_character_for_context(store, interaction.user, interaction.guild_id)
        if character is None:
            await interaction.response.send_message("No active character found here. Use `/mork create` or `/mork switch`.", ephemeral=True)
            return

        manual_choices = None
        if mode == "manual":
            manual_choices = {
                "agility": agility or "stay",
                "presence": presence or "stay",
                "strength": strength or "stay",
                "toughness": toughness or "stay",
            }

        summaries = run_getting_better(character, mode, manual_choices)
        character.discord_name = interaction.user.display_name
        store.upsert(character)
        await send_interaction_text(
            interaction,
            f"**{escape_discord_text(character.name)}** has gotten better.\n"
            + "\n".join(summaries)
            + "\n\n"
            + build_character_sheet(character),
            ephemeral=True,
            filename=safe_export_filename(character.id, character.name),
        )

    @arms_group.command(name="enlist", description="Generate and save a complete Farewell to Arms grvnt.")
    @app_commands.describe(
        class_name="Optional class; leave blank to roll one of all 12 classes",
        name="Optional nickname; leave blank to roll on the nickname table",
    )
    @app_commands.autocomplete(class_name=farewell_class_autocomplete)
    async def farewell_enlist(
        interaction: discord.Interaction,
        class_name: str | None = None,
        name: str = "",
    ) -> None:
        class_template = find_farewell_class(class_name)
        if class_name and class_template is None:
            await interaction.response.send_message(
                f"No Farewell to Arms class named `{escape_discord_text(class_name)}`. Try `/arms classes`.",
                ephemeral=True,
            )
            return
        character = generate_farewell_character(
            user_id=interaction.user.id,
            discord_name=interaction.user.display_name,
            class_template=class_template,
            name=validate_text(name, "farewell_name") if name else "",
        )
        farewell_store.save(character)
        if interaction.guild_id is not None and character.id is not None:
            farewell_store.set_active(interaction.guild_id, interaction.user.id, character.id)
        await send_interaction_text(
            interaction,
            "Grvnt enlisted. War is never to be glorified.\n" + "\n".join(character.sheet_lines()),
            ephemeral=True,
            filename="farewell_grvnt.txt",
        )

    @arms_group.command(name="classes", description="List the 12 Farewell to Arms REDUX classes.")
    async def farewell_classes(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            "Farewell to Arms REDUX classes:\n" + "\n".join(f"- {item.name}" for item in FAREWELL_CLASSES),
            ephemeral=True,
        )

    @arms_group.command(name="class-info", description="Show enlistment rules and specialties for one class.")
    @app_commands.describe(class_name="Farewell to Arms class")
    @app_commands.autocomplete(class_name=farewell_class_autocomplete)
    async def farewell_class_info(interaction: discord.Interaction, class_name: str) -> None:
        class_template = find_farewell_class(class_name)
        if class_template is None:
            await interaction.response.send_message(
                f"No Farewell to Arms class named `{escape_discord_text(class_name)}`. Try `/arms classes`.",
                ephemeral=True,
            )
            return
        await send_interaction_text(
            interaction,
            format_farewell_class_info(class_template),
            ephemeral=True,
            filename=f"{class_template.slug}-reference.txt",
        )

    @arms_group.command(name="info", description="Explain a class, item, rule, or trait on your active grvnt.")
    @app_commands.describe(subject="Part of the active character sheet to explain")
    @app_commands.autocomplete(subject=farewell_info_autocomplete)
    async def farewell_info(interaction: discord.Interaction, subject: str) -> None:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            await interaction.response.send_message(
                "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
            )
            return
        try:
            content = explain_farewell_character(character, subject)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await send_interaction_text(
            interaction,
            content,
            ephemeral=True,
            filename=f"farewell-reference-{character.id}.txt",
        )

    @arms_group.command(name="sheet", description="Show your active Farewell to Arms grvnt.")
    async def farewell_sheet(interaction: discord.Interaction) -> None:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            await interaction.response.send_message(
                "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
            )
            return
        await send_interaction_text(
            interaction,
            "\n".join(character.sheet_lines()),
            ephemeral=True,
            filename="farewell_sheet.txt",
        )

    @arms_group.command(name="roster", description="List your Farewell to Arms grvnts.")
    async def farewell_roster(interaction: discord.Interaction) -> None:
        characters = farewell_store.list(interaction.user.id)
        if not characters:
            await interaction.response.send_message(
                "You have no Farewell to Arms grvnts. Start with `/arms enlist`.", ephemeral=True
            )
            return
        active = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        lines = ["Your Farewell to Arms roster:"]
        for character in characters:
            marker = " <- active here" if active and character.id == active.id else ""
            lines.append(
                f"- #{character.id} **{escape_discord_text(character.name)}** "
                f"({escape_discord_text(character.class_name)}){marker}"
            )
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @arms_group.command(name="switch", description="Set your active Farewell to Arms grvnt for this server.")
    @app_commands.describe(character="Farewell to Arms grvnt name or id")
    @app_commands.autocomplete(character=farewell_character_autocomplete)
    async def farewell_switch(interaction: discord.Interaction, character: str) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "Use this in a server so I can keep a separate active grvnt there.", ephemeral=True
            )
            return
        selected = farewell_store.find(interaction.user.id, character)
        if selected is None or selected.id is None:
            await interaction.response.send_message("I could not find that grvnt in your roster.", ephemeral=True)
            return
        farewell_store.set_active(interaction.guild_id, interaction.user.id, selected.id)
        await interaction.response.send_message(
            f"Active Farewell to Arms grvnt is now **{escape_discord_text(selected.name)}**.", ephemeral=True
        )

    @arms_group.command(name="export", description="Download your active Farewell to Arms sheet.")
    async def farewell_export(interaction: discord.Interaction) -> None:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            await interaction.response.send_message(
                "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
            )
            return
        payload = BytesIO(character.export_text().encode("utf-8"))
        await interaction.response.send_message(
            content=f"Farewell to Arms export for **{escape_discord_text(character.name)}**",
            file=discord.File(payload, filename=f"farewell-grvnt-{character.id}.txt"),
            ephemeral=True,
        )

    @arms_group.command(name="set", description="Update a field on your active Farewell to Arms grvnt.")
    @app_commands.describe(field="Field to update", value="New field value")
    @app_commands.autocomplete(field=farewell_field_autocomplete)
    async def farewell_set(interaction: discord.Interaction, field: str, value: str) -> None:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            await interaction.response.send_message(
                "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
            )
            return
        try:
            summary = update_farewell_field(character, field, value)
            character.discord_name = interaction.user.display_name
            farewell_store.update(character)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"{summary}\n" + "\n".join(character.sheet_lines()), ephemeral=True
        )

    @arms_group.command(name="gear-add", description="Add SHIT or equipment to your active grvnt.")
    @app_commands.describe(item="Item to add")
    async def farewell_gear_add(interaction: discord.Interaction, item: str) -> None:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            await interaction.response.send_message(
                "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
            )
            return
        try:
            added = add_farewell_gear(character, item)
            character.discord_name = interaction.user.display_name
            farewell_store.update(character)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Added **{escape_discord_text(added)}** to **{escape_discord_text(character.name)}**.",
            ephemeral=True,
        )

    @arms_group.command(name="gear-remove", description="Remove numbered SHIT from your active grvnt.")
    @app_commands.describe(item_number="Item number shown on `/arms sheet`")
    async def farewell_gear_remove(interaction: discord.Interaction, item_number: int) -> None:
        character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
        if character is None:
            await interaction.response.send_message(
                "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
            )
            return
        try:
            removed = remove_farewell_gear(character, item_number)
            character.discord_name = interaction.user.display_name
            farewell_store.update(character)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Removed **{escape_discord_text(removed)}** from **{escape_discord_text(character.name)}**.",
            ephemeral=True,
        )

    @arms_group.command(name="delete", description="Permanently delete one of your Farewell to Arms grvnts.")
    @app_commands.describe(character="Farewell to Arms grvnt to delete")
    @app_commands.autocomplete(character=farewell_character_autocomplete)
    async def farewell_delete(interaction: discord.Interaction, character: str) -> None:
        selected = farewell_store.find(interaction.user.id, character)
        if selected is None or selected.id is None:
            await interaction.response.send_message("I could not find that grvnt in your roster.", ephemeral=True)
            return
        if not farewell_store.delete(selected.id, interaction.user.id):
            await interaction.response.send_message("I could not delete that grvnt.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Deleted Farewell to Arms grvnt **{escape_discord_text(selected.name)}**.", ephemeral=True
        )

    @arms_group.command(name="roll", description="Roll dice or test an active grvnt's stat.")
    @app_commands.describe(target="Dice like 2d6+1 or agility, presence, strength, toughness", dr="Difficulty rating")
    async def farewell_roll(interaction: discord.Interaction, target: str, dr: int = DEFAULT_DR) -> None:
        lowered = target.casefold().strip()
        if lowered in FAREWELL_STAT_NAMES:
            character = farewell_store.get_active(interaction.guild_id, interaction.user.id)
            if character is None:
                await interaction.response.send_message(
                    "No Farewell to Arms grvnt found here. Start with `/arms enlist`.", ephemeral=True
                )
                return
            modifier = getattr(character, lowered)
            die = random.randint(1, 20)
            total = die + modifier
            outcome = "Success" if total >= dr else "Failure"
            await interaction.response.send_message(
                f"**{escape_discord_text(character.name)}** tests `{lowered.title()}`: "
                f"`d20({die}) {modifier:+d} = {total}` vs DR `{dr}` -> **{outcome}**"
            )
            return
        try:
            rolls, modifier, total = roll_dice(lowered)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        modifier_text = f" {modifier:+d}" if modifier else ""
        await interaction.response.send_message(f"Rolled `{target}` -> {rolls}{modifier_text} = **{total}**")

    bot.tree.add_command(mork_group)
    bot.tree.add_command(arms_group)

    @bot.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        command_name = interaction.command.qualified_name if interaction.command else "unknown"
        logger.exception("Slash command '%s' failed", command_name, exc_info=error)

        message = "That slash command failed. Check the bot console for the traceback."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


    return bot


def main() -> None:
    bot = build_bot()
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN is missing. Copy .env.example to .env and add your bot token.")
    bot.run(token)
