"""GA4 Category Feature Integration tests.

The tests in this file check that the category feature works together with the
rest of the integration and with Home Assistant itself.

Parts of the system that are real in every test:
- config flow and topic subentry flows (add, generate, reconfigure)
- the config entry, its subentries and the reload on a subentry change
- the entity registry and the device registry
- the notify platform and the ntfy.publish entity action
- diagnostics

The only mocked part is the aiontfy client (``mock_aiontfy``).
"""

from typing import Any
from unittest.mock import AsyncMock

import pytest

from homeassistant.components.ntfy.category import apply_category
from homeassistant.components.ntfy.const import (
    CONF_CATEGORY,
    CONF_TOPIC,
    DOMAIN,
    SECTION_AUTH,
    SECTION_FILTER,
    SUBENTRY_TYPE_TOPIC,
)
from homeassistant.components.ntfy.diagnostics import async_get_config_entry_diagnostics
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntryState,
    ConfigSubentry,
    ConfigSubentryData,
)
from homeassistant.const import CONF_URL, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult, FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er

from tests.common import MockConfigEntry

SECURITY_ID = "door-alerts_id"
GARDEN_ID = "sprinkler_id"
LEGACY_ID = "legacy_id"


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


async def _setup_default_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Set up an entry with two categorised topics and one legacy topic."""
    return await _setup_entry(
        hass,
        _topic("door-alerts", "Security"),
        _topic("sprinkler", "Garden"),
        _topic("legacy"),
    )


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


def _notify_entity_id(
    entity_registry: er.EntityRegistry,
    config_entry: MockConfigEntry,
    subentry_id: str,
) -> str:
    """Return the entity id of the notify entity of a topic."""
    entity_id = entity_registry.async_get_entity_id(
        "notify", DOMAIN, f"{config_entry.entry_id}_{subentry_id}_publish"
    )
    assert entity_id is not None
    return entity_id


def _topic_device(
    device_registry: dr.DeviceRegistry,
    config_entry: MockConfigEntry,
    subentry_id: str,
) -> dr.DeviceEntry:
    """Return the device of a topic."""
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"{config_entry.entry_id}_{subentry_id}"), config_entry.entry_id
    )
    assert device is not None
    return device


# --------------------------------------------------------------------------
# Flow to entry: the config flow, the config entry and its subentries
# --------------------------------------------------------------------------


# Integration: user config flow + chained subentry flow + config entry.
# Verified by creating a real entry through the flow, following next_flow into
# the topic flow, and reading the stored subentry from the entry.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_full_flow_creates_entry_and_categorised_topic(
    hass: HomeAssistant,
) -> None:
    """Test that account setup leads into the topic flow where a category is set."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_URL: "https://ntfy.sh/", CONF_VERIFY_SSL: True, SECTION_AUTH: {}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    config_entry = result["result"]

    # The main flow chains into the subentry flow for the first topic.
    _flow_type, subentry_flow_id = result["next_flow"]
    form = await hass.config_entries.subentries.async_configure(
        subentry_flow_id, {"next_step_id": "add_topic"}
    )
    assert form["step_id"] == "add_topic"
    # A fresh entry has no categories yet, but custom values are allowed.
    assert _category_options(form) == []

    result = await hass.config_entries.subentries.async_configure(
        subentry_flow_id,
        user_input={
            CONF_TOPIC: "door-alerts",
            CONF_CATEGORY: "Security",
            SECTION_FILTER: {},
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "[Security] door-alerts"
    (subentry,) = config_entry.subentries.values()
    assert subentry.data[CONF_TOPIC] == "door-alerts"
    assert subentry.data[CONF_CATEGORY] == "Security"


# Integration: subentry flow + category helpers + config entry.
# Verified by no category being stored for blank input.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
@pytest.mark.parametrize("blank", ["", "   "])
async def test_add_topic_blank_category_is_treated_as_none(
    hass: HomeAssistant, blank: str
) -> None:
    """Test that an empty or whitespace-only category is not stored."""
    config_entry = await _setup_default_entry(hass)

    result = await _add_topic(
        hass, config_entry, {CONF_TOPIC: "blank-cat", CONF_CATEGORY: blank}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "blank-cat"
    assert CONF_CATEGORY not in _subentry(config_entry, "blank-cat").data


# Integration: the generate topic path joins the same category-aware form.
# Verified by the step id and the dropdown options of the resulting form.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_generate_topic_form_also_offers_categories(
    hass: HomeAssistant,
) -> None:
    """Test that the generate topic path uses the same category-aware form."""
    config_entry = await _setup_default_entry(hass)

    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, SUBENTRY_TYPE_TOPIC),
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"next_step_id": "generate_topic"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "add_topic"
    assert _category_options(result) == ["Garden", "Security"]


# Integration: unique id check of the flow against the existing subentries.
# Verified by the abort reason, with the category not influencing the check.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_add_duplicate_topic_with_category_aborts(hass: HomeAssistant) -> None:
    """Test that an existing topic cannot be re-added under another category."""
    config_entry = await _setup_default_entry(hass)

    result = await _add_topic(
        hass, config_entry, {CONF_TOPIC: "door-alerts", CONF_CATEGORY: "Garden"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# --------------------------------------------------------------------------
# Reconfigure: the reconfigure flow and the subentry update
# --------------------------------------------------------------------------


# Integration: reconfigure flow reads the other subentries of the entry.
# Verified by the stored spelling being the existing one.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_reconfigure_reuses_existing_category_spelling(
    hass: HomeAssistant,
) -> None:
    """Test that typing 'garden' reuses the stored spelling 'Garden'."""
    config_entry = await _setup_default_entry(hass)

    await _reconfigure_topic(hass, config_entry, LEGACY_ID, {CONF_CATEGORY: "garden"})

    assert config_entry.subentries[LEGACY_ID].data[CONF_CATEGORY] == "Garden"


# Integration: reconfigure flow + category helpers + subentry update.
# Verified by the title keeping a single prefix after an unchanged save.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_reconfigure_with_same_category_does_not_double_prefix(
    hass: HomeAssistant,
) -> None:
    """Test that saving without changing the category keeps a single prefix."""
    config_entry = await _setup_default_entry(hass)

    await _reconfigure_topic(
        hass, config_entry, SECURITY_ID, {CONF_CATEGORY: "Security"}
    )

    assert config_entry.subentries[SECURITY_ID].title == "[Security] door-alerts"


# --------------------------------------------------------------------------
# Entities: the subentry flow, the entity platform and the registries
# --------------------------------------------------------------------------


# Integration: subentry flow + entry reload + notify platform + registries.
# Verified by a topic added at runtime receiving its entity and device.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_new_topic_added_through_flow_gets_entity(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Test that a topic added via the flow is set up with its category."""
    config_entry = await _setup_default_entry(hass)

    result = await _add_topic(
        hass, config_entry, {CONF_TOPIC: "smoke", CONF_CATEGORY: "Safety"}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    subentry_id = _subentry(config_entry, "smoke").subentry_id
    device = _topic_device(device_registry, config_entry, subentry_id)
    assert device.name == "[Safety] smoke"
    entity_id = _notify_entity_id(entity_registry, config_entry, subentry_id)
    assert hass.states.get(entity_id) is not None


# --------------------------------------------------------------------------
# Notify: the service layer, the notify entity and the aiontfy client
#
# The category lives in the title only. It must never leak into what is sent
# to the ntfy server, or messages would go to a topic nobody subscribed to.
# --------------------------------------------------------------------------


# Integration: notify.send_message service + notify entity + aiontfy client.
# Verified by the message handed to the client having the raw topic name.
@pytest.mark.usefixtures("mock_update_checker")
async def test_send_message_uses_raw_topic_not_category(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_aiontfy: AsyncMock,
) -> None:
    """Test that sending to a categorised topic publishes to the real topic."""
    config_entry = await _setup_default_entry(hass)
    entity_id = _notify_entity_id(entity_registry, config_entry, SECURITY_ID)

    await hass.services.async_call(
        "notify",
        "send_message",
        {"entity_id": entity_id, "message": "Door opened", "title": "Alert"},
        blocking=True,
    )

    mock_aiontfy.publish.assert_awaited_once()
    message = mock_aiontfy.publish.await_args.args[0]
    assert message.topic == "door-alerts"
    assert message.message == "Door opened"
    assert message.title == "Alert"


# Integration: ntfy.publish entity action + notify entity + aiontfy client.
# Verified by the raw topic reaching the client with the extra action fields.
@pytest.mark.usefixtures("mock_update_checker")
async def test_publish_action_uses_raw_topic_not_category(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_aiontfy: AsyncMock,
) -> None:
    """Test that the ntfy.publish action also targets the raw topic."""
    config_entry = await _setup_default_entry(hass)
    entity_id = _notify_entity_id(entity_registry, config_entry, GARDEN_ID)

    await hass.services.async_call(
        DOMAIN,
        "publish",
        {"entity_id": entity_id, "message": "Watering started", "priority": 4},
        blocking=True,
    )

    message = mock_aiontfy.publish.await_args.args[0]
    assert message.topic == "sprinkler"
    assert message.message == "Watering started"


# Integration: notify service + notify entity + aiontfy client (regression).
# Verified by a topic without category publishing exactly as before.
@pytest.mark.usefixtures("mock_update_checker")
async def test_send_message_to_legacy_topic_still_works(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_aiontfy: AsyncMock,
) -> None:
    """Test that uncategorised topics publish as before."""
    config_entry = await _setup_default_entry(hass)
    entity_id = _notify_entity_id(entity_registry, config_entry, LEGACY_ID)

    await hass.services.async_call(
        "notify",
        "send_message",
        {"entity_id": entity_id, "message": "hello"},
        blocking=True,
    )

    assert mock_aiontfy.publish.await_args.args[0].topic == "legacy"


# --------------------------------------------------------------------------
# Persistence and diagnostics: reload, config entry and diagnostics
# --------------------------------------------------------------------------


# Integration: entry unload and setup + entity platform + registries.
# Verified by the stored category and the device name surviving a reload.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_categories_survive_reload(
    hass: HomeAssistant, device_registry: dr.DeviceRegistry
) -> None:
    """Test that categories and device names are intact after a reload."""
    config_entry = await _setup_default_entry(hass)

    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.subentries[SECURITY_ID].data[CONF_CATEGORY] == "Security"
    device = _topic_device(device_registry, config_entry, GARDEN_ID)
    assert device.name == "[Garden] sprinkler"


# Integration: diagnostics platform + config entry subentries.
# Verified by the category appearing in the diagnostics of each topic.
@pytest.mark.usefixtures("mock_aiontfy", "mock_update_checker")
async def test_diagnostics_include_category(hass: HomeAssistant) -> None:
    """Test that diagnostics expose the stored category of each topic."""
    config_entry = await _setup_default_entry(hass)

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)

    topics = diagnostics["topics"]
    assert topics[SECURITY_ID].data[CONF_CATEGORY] == "Security"
    assert topics[GARDEN_ID].data[CONF_CATEGORY] == "Garden"
    assert CONF_CATEGORY not in topics[LEGACY_ID].data
