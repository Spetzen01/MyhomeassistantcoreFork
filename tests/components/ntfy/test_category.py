"""Tests for ntfy topic categories (GA4).

Map GA3 DoDs and QS to our tests:

-UT for category.py: test_clean_category, test_apply_category,
  test_existing_categories
- Tests for AC1 to AC4:
  - AC1 add a category: test_ac1_*
  - AC2 add topics to a category: test_ac2_*
  - AC3 filter topics by category: test_ac3_*
  - AC4 remove a category: test_ac4_*
- QSA (duplicates and retry): test_qsa_*
- QSB (rename cost): test_qsb_*
- Regression (IA3 transfer, F2): test_topics_with_categories_get_entities
"""

import logging
from typing import Any

import pytest

from homeassistant.components.ntfy.category import (
    apply_category,
    clean_category,
    existing_categories,
    get_category,
)
from homeassistant.components.ntfy.const import (
    CONF_CATEGORY,
    CONF_PRIORITY,
    CONF_TOPIC,
    DOMAIN,
    SECTION_FILTER,
    SUBENTRY_TYPE_TOPIC,
)
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntryState,
    ConfigSubentry,
    ConfigSubentryData,
)
from homeassistant.const import CONF_NAME, CONF_URL, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult, FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er

from tests.common import MockConfigEntry


def _topic(
    topic: str, category: str | None = None, name: str | None = None
) -> ConfigSubentryData:
    """Return subentry data for a topic, optionally in a category."""
    data: dict[str, Any] = {CONF_TOPIC: topic}
    if category:
        data[CONF_CATEGORY] = category
    return ConfigSubentryData(
        data=data,
        subentry_id=f"{topic}_id",
        subentry_type=SUBENTRY_TYPE_TOPIC,
        title=apply_category(name or topic, category),
        unique_id=topic,
    )


async def _setup_entry(
    hass: HomeAssistant, *topics: ConfigSubentryData
) -> MockConfigEntry:
    """Set up an ntfy config entry with the given topic subentries."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_URL: "https://ntfy.sh/", CONF_VERIFY_SSL: True, CONF_USERNAME: None},
        subentries_data=list(topics),
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    return config_entry


async def _open_add_topic_form(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> FlowResult:
    """Open the add topic form of the topic subentry flow."""
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, SUBENTRY_TYPE_TOPIC),
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"next_step_id": "add_topic"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "add_topic"
    return result


async def _add_topic(
    hass: HomeAssistant, config_entry: MockConfigEntry, user_input: dict[str, Any]
) -> FlowResult:
    """Add a topic through the subentry flow and return the final result."""
    result = await _open_add_topic_form(hass, config_entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input={SECTION_FILTER: {}, **user_input}
    )
    await hass.async_block_till_done()
    return result


async def _reconfigure_topic(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    subentry_id: str,
    user_input: dict[str, Any],
) -> FlowResult:
    """Reconfigure a topic through the subentry flow and return the result."""
    result = await config_entry.start_subentry_reconfigure_flow(hass, subentry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input=user_input
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    return result


def _category_options(result: FlowResult) -> list[str]:
    """Return the categories offered in the category dropdown of a form."""
    return result["data_schema"].schema[CONF_CATEGORY].config["options"]


def _subentry(config_entry: MockConfigEntry, topic: str) -> ConfigSubentry:
    """Return the subentry of a topic."""
    return next(
        subentry
        for subentry in config_entry.subentries.values()
        if subentry.data[CONF_TOPIC] == topic
    )


# --------------------------------------------------------------------------
# Unit tests for category.py (pure helper functions, no Home Assistant)
# --------------------------------------------------------------------------


# Unit: input is trimmed, blank input means no category.
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Garden", "Garden"),
        ("  Garden  ", "Garden"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_clean_category(value: str | None, expected: str | None) -> None:
    """Test that categories are trimmed and empty input means no category."""
    assert clean_category(value) == expected


# Unit: the title prefix is added, replaced and removed, never stacked.
@pytest.mark.parametrize(
    ("name", "category", "old_category", "expected"),
    [
        ("mytopic", "Garden", None, "[Garden] mytopic"),
        ("mytopic", None, None, "mytopic"),
        ("[Garden] mytopic", "Security", "Garden", "[Security] mytopic"),
        ("[Garden] mytopic", None, "Garden", "mytopic"),
        ("[Garden] mytopic", "Garden", "Garden", "[Garden] mytopic"),
    ],
)
def test_apply_category(
    name: str, category: str | None, old_category: str | None, expected: str
) -> None:
    """Test the category prefix is added, replaced and removed, never stacked."""
    assert apply_category(name, category, old_category) == expected


# Unit: the dropdown lists each category in use once, sorted.
def test_existing_categories() -> None:
    """Test that the distinct categories in use are listed in sorted order."""
    subentries = {
        str(i): ConfigSubentry(
            data=data,
            subentry_type=SUBENTRY_TYPE_TOPIC,
            title=f"topic{i}",
            unique_id=f"topic{i}",
        )
        for i, data in enumerate(
            [
                {CONF_TOPIC: "a", CONF_CATEGORY: "Security"},
                {CONF_TOPIC: "b", CONF_CATEGORY: "garden"},
                {CONF_TOPIC: "c", CONF_CATEGORY: "Security"},
                {CONF_TOPIC: "d", CONF_CATEGORY: None},
                {CONF_TOPIC: "e", CONF_CATEGORY: "  "},
                {CONF_TOPIC: "f"},
            ]
        )
    }
    assert existing_categories(subentries) == ["garden", "Security"]
    assert get_category(subentries["0"]) == "Security"
    assert get_category(subentries["5"]) is None


# --------------------------------------------------------------------------
# Tests for AC1 to AC4
#
# AC1: Users shall be able to add categories
# --------------------------------------------------------------------------


# AC1: typing a new category while adding a topic creates it.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac1_add_topic_with_new_category(hass: HomeAssistant) -> None:
    """Test that typing a new category when adding a topic creates the category."""
    config_entry = await _setup_entry(hass)

    result = await _open_add_topic_form(hass, config_entry)
    assert _category_options(result) == []

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input={
            CONF_TOPIC: "mytopic",
            CONF_CATEGORY: "  Garden ",
            SECTION_FILTER: {CONF_PRIORITY: ["5"]},
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    subentry = _subentry(config_entry, "mytopic")
    assert subentry.title == "[Garden] mytopic"
    assert subentry.data[CONF_CATEGORY] == "Garden"
    assert subentry.data[CONF_PRIORITY] == ["5"]

    result = await _open_add_topic_form(hass, config_entry)
    assert _category_options(result) == ["Garden"]


# AC1 / EC1.3: a topic without a category is stored exactly as before.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac1_topic_without_category_is_unchanged(hass: HomeAssistant) -> None:
    """Test that a topic can still be added without a category (EC1.3)."""
    config_entry = await _setup_entry(hass)

    result = await _add_topic(hass, config_entry, {CONF_TOPIC: "mytopic"})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    subentry = _subentry(config_entry, "mytopic")
    assert subentry.title == "mytopic"
    # Stored exactly as before categories existed: no category key at all.
    assert subentry.data == {CONF_TOPIC: "mytopic"}

    result = await _open_add_topic_form(hass, config_entry)
    assert _category_options(result) == []


# --------------------------------------------------------------------------
# AC2: Users shall be able to add subscribed topics to categories
# --------------------------------------------------------------------------


# AC2: a new topic joins a category that already exists.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac2_add_topic_to_existing_category(hass: HomeAssistant) -> None:
    """Test that a new topic can join a category that is already in use."""
    config_entry = await _setup_entry(hass, _topic("frontdoor", "Security"))

    result = await _add_topic(
        hass,
        config_entry,
        {CONF_TOPIC: "backdoor", CONF_NAME: "Back door", CONF_CATEGORY: "Security"},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    subentry = _subentry(config_entry, "backdoor")
    assert subentry.title == "[Security] Back door"
    assert subentry.data[CONF_CATEGORY] == "Security"
    assert existing_categories(config_entry.subentries) == ["Security"]


# AC2: an already subscribed topic is put in a category; entities are kept.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac2_reconfigure_subscribed_topic_into_category(
    hass: HomeAssistant, entity_registry: er.EntityRegistry
) -> None:
    """Test that an already subscribed topic can be added to a category."""
    config_entry = await _setup_entry(hass, _topic("mytopic"))
    entity_ids = {
        entity.entity_id
        for entity in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        )
    }

    result = await config_entry.start_subentry_reconfigure_flow(hass, "mytopic_id")
    assert _category_options(result) == []
    await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input={CONF_CATEGORY: "Garden", CONF_PRIORITY: ["4"]}
    )
    await hass.async_block_till_done()

    subentry = config_entry.subentries["mytopic_id"]
    assert subentry.title == "[Garden] mytopic"
    assert subentry.data[CONF_CATEGORY] == "Garden"
    assert subentry.data[CONF_TOPIC] == "mytopic"
    assert subentry.data[CONF_PRIORITY] == ["4"]

    # The topic keeps its entities: categorising does not re-create them.
    assert config_entry.state is ConfigEntryState.LOADED
    assert {
        entity.entity_id
        for entity in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        )
    } == entity_ids


# AC2 / FR5: a topic moves to another category and is taken out again.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac2_move_and_remove_topic_from_category(hass: HomeAssistant) -> None:
    """Test moving a topic to another category and removing it again (FR5)."""
    config_entry = await _setup_entry(
        hass, _topic("mytopic", "Garden"), _topic("other", "Garden")
    )

    await _reconfigure_topic(
        hass, config_entry, "mytopic_id", {CONF_CATEGORY: "Security"}
    )
    subentry = config_entry.subentries["mytopic_id"]
    assert subentry.title == "[Security] mytopic"
    assert subentry.data[CONF_CATEGORY] == "Security"

    await _reconfigure_topic(hass, config_entry, "mytopic_id", {})
    subentry = config_entry.subentries["mytopic_id"]
    assert subentry.title == "mytopic"
    assert CONF_CATEGORY not in subentry.data

    # The other topic in the old category is not affected.
    assert config_entry.subentries["other_id"].title == "[Garden] other"
    assert existing_categories(config_entry.subentries) == ["Garden"]


# --------------------------------------------------------------------------
# AC3: Users shall be able to filter topics by category
#
# The category is a "[Category] " prefix on the topic device name, so the
# search box in the Home Assistant UI filters by it. The UI rendering itself
# is checked manually (frontend); these tests cover the data it shows.
# --------------------------------------------------------------------------


# AC3: filtering on the prefix returns exactly the topics in that category.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac3_filter_topic_devices_by_category(
    hass: HomeAssistant, device_registry: dr.DeviceRegistry
) -> None:
    """Test that topic devices carry the category so the UI search can filter."""
    config_entry = await _setup_entry(
        hass,
        _topic("tomatoes", "Garden"),
        _topic("frontdoor", "Security"),
        _topic("sprinkler", "Garden"),
        _topic("plain"),
    )

    names = {
        device.name
        for device in dr.async_entries_for_config_entry(
            device_registry, config_entry.entry_id
        )
    }
    assert {name for name in names if name.startswith("[Garden] ")} == {
        "[Garden] tomatoes",
        "[Garden] sprinkler",
    }
    assert {name for name in names if name.startswith("[Security] ")} == {
        "[Security] frontdoor"
    }
    assert "plain" in names


# AC3: after a category change the filter shows the new category.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac3_filter_follows_category_change(
    hass: HomeAssistant, device_registry: dr.DeviceRegistry
) -> None:
    """Test that the device name, and so the filter, follows a category change."""
    config_entry = await _setup_entry(hass, _topic("mytopic", "Garden"))

    await _reconfigure_topic(
        hass, config_entry, "mytopic_id", {CONF_CATEGORY: "Security"}
    )

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"{config_entry.entry_id}_mytopic_id"), config_entry.entry_id
    )
    assert device is not None
    assert device.name == "[Security] mytopic"


# --------------------------------------------------------------------------
# AC4: Users shall be able to remove categories
#
# A category exists while at least one topic uses it, so removing it means
# taking its last topic out (reconfigure) or deleting that topic.
# --------------------------------------------------------------------------


# AC4: the category is gone once no topic uses it; its topics are kept.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_ac4_category_removed_when_no_topic_uses_it(
    hass: HomeAssistant,
) -> None:
    """Test that a category disappears once its last topic leaves it."""
    config_entry = await _setup_entry(
        hass,
        _topic("tomatoes", "Garden"),
        _topic("sprinkler", "Garden"),
        _topic("frontdoor", "Security"),
    )

    await _reconfigure_topic(hass, config_entry, "tomatoes_id", {})
    assert existing_categories(config_entry.subentries) == ["Garden", "Security"]

    assert hass.config_entries.async_remove_subentry(config_entry, "sprinkler_id")
    await hass.async_block_till_done()

    result = await _open_add_topic_form(hass, config_entry)
    assert _category_options(result) == ["Security"]
    # Removing the category keeps the topic that was in it.
    assert config_entry.subentries["tomatoes_id"].title == "tomatoes"


# --------------------------------------------------------------------------
# Tests for QSA (duplicates and retry)
#
# QSA: a duplicate category name never creates a second category, and after
# an error the form is shown again so the user can retry.
# --------------------------------------------------------------------------


# QSA: same name in any case or spacing reuses the category (FR6).
@pytest.mark.usefixtures("mock_aiontfy")
@pytest.mark.parametrize("typed", ["Garden", " Garden ", "garden", "GARDEN"])
async def test_qsa_duplicate_category_is_reused(
    hass: HomeAssistant, typed: str
) -> None:
    """Test that typing an existing category name never creates a duplicate."""
    config_entry = await _setup_entry(hass, _topic("tomatoes", "Garden"))

    result = await _add_topic(
        hass, config_entry, {CONF_TOPIC: "sprinkler", CONF_CATEGORY: typed}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert existing_categories(config_entry.subentries) == ["Garden"]
    assert _subentry(config_entry, "sprinkler").title == "[Garden] sprinkler"


# QSA / NFR2.2: after an error the form returns and a retry succeeds.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_qsa_user_can_retry_after_error(hass: HomeAssistant) -> None:
    """Test that after an error the form is shown again and a retry succeeds."""
    config_entry = await _setup_entry(hass)

    result = await _open_add_topic_form(hass, config_entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input={
            CONF_TOPIC: "invalid topic!",
            CONF_CATEGORY: "Garden",
            SECTION_FILTER: {},
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_topic"}
    assert config_entry.subentries == {}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input={
            CONF_TOPIC: "tomatoes",
            CONF_CATEGORY: "Garden",
            SECTION_FILTER: {},
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert _subentry(config_entry, "tomatoes").title == "[Garden] tomatoes"


# --------------------------------------------------------------------------
# Tests for QSB (rename cost)
#
# QSB: a developer adds a rename feature. There is no rename action, so a
# rename means one reconfigure per topic; the test records that cost.
# --------------------------------------------------------------------------


# QSB: rename = one reconfigure per topic; no topic lost, no old prefix left.
@pytest.mark.usefixtures("mock_aiontfy")
async def test_qsb_rename_category_keeps_all_topics(
    hass: HomeAssistant, device_registry: dr.DeviceRegistry
) -> None:
    """Test renaming a category by moving each of its topics to the new name.

    The design has no single rename action: a rename needs one reconfigure per
    topic in the category. The test records that cost and checks that no topic
    is lost and no old prefix is left behind.
    """
    config_entry = await _setup_entry(
        hass,
        _topic("tomatoes", "Garden"),
        _topic("sprinkler", "Garden"),
        _topic("frontdoor", "Security"),
    )

    for subentry_id in ("tomatoes_id", "sprinkler_id"):
        await _reconfigure_topic(
            hass, config_entry, subentry_id, {CONF_CATEGORY: "Yard"}
        )

    assert existing_categories(config_entry.subentries) == ["Security", "Yard"]
    assert {subentry.title for subentry in config_entry.subentries.values()} == {
        "[Yard] tomatoes",
        "[Yard] sprinkler",
        "[Security] frontdoor",
    }
    assert {
        device.name
        for device in dr.async_entries_for_config_entry(
            device_registry, config_entry.entry_id
        )
        if device.name and "] " in device.name
    } == {"[Yard] tomatoes", "[Yard] sprinkler", "[Security] frontdoor"}


# --------------------------------------------------------------------------
# Regression: topics in categories still get their entities (IA3 transfer, F2)
# --------------------------------------------------------------------------


# Regression: every topic gets notify and event entities, no errors logged.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_topics_with_categories_get_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test every topic gets a notify and an event entity, with or without category."""
    config_entry = await _setup_entry(
        hass,
        _topic("tomatoes", "Garden"),
        _topic("plain"),
        _topic("frontdoor", "Security"),
    )

    entities = er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    for subentry_id in ("tomatoes_id", "plain_id", "frontdoor_id"):
        domains = {
            entity.domain
            for entity in entities
            if entity.config_subentry_id == subentry_id
        }
        assert domains == {"notify", "event"}, subentry_id

    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]
