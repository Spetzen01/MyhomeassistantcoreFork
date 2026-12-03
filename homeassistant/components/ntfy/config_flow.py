"""Config flow for the ntfy integration."""

from collections.abc import Mapping
import logging
import random
import re
import string
from typing import TYPE_CHECKING, Any, override

from aiontfy import Ntfy
from aiontfy.exceptions import (
    NtfyException,
    NtfyHTTPError,
    NtfyUnauthorizedAuthenticationError,
)
import probatio
from yarl import URL

from homeassistant import data_entry_flow
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    FlowType,
    OptionsFlow, #GA4 
    SubentryFlowContext,
    SubentryFlowResult,
)
from homeassistant.const import (
    ATTR_CREDENTIALS,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_TOKEN,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_CATEGORIES,
    CONF_CATEGORY,  ### GA3 Vertical slice ###
    CONF_MESSAGE,
    CONF_PRIORITY,
    CONF_TAGS,
    CONF_TITLE,
    CONF_TOPIC,
    DEFAULT_URL,
    DOMAIN,
    SECTION_AUTH,
    SECTION_FILTER,
    SUBENTRY_TYPE_TOPIC,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL, default=DEFAULT_URL): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.URL,
                autocomplete="url",
            ),
        ),
        probatio.Required(CONF_VERIFY_SSL, default=True): bool,
        probatio.Required(SECTION_AUTH): data_entry_flow.section(
            probatio.Schema(
                {
                    probatio.Optional(CONF_USERNAME): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.TEXT,
                            autocomplete="username",
                        ),
                    ),
                    probatio.Optional(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="current-password",
                        ),
                    ),
                }
            ),
            {"collapsed": True},
        ),
    }
)

STEP_REAUTH_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Exclusive(CONF_PASSWORD, ATTR_CREDENTIALS): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD,
                autocomplete="current-password",
            ),
        ),
        probatio.Exclusive(CONF_TOKEN, ATTR_CREDENTIALS): str,
    }
)

STEP_RECONFIGURE_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Exclusive(CONF_USERNAME, ATTR_CREDENTIALS): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.TEXT,
                autocomplete="username",
            ),
        ),
        probatio.Optional(CONF_PASSWORD, default=""): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD,
                autocomplete="current-password",
            ),
        ),
        probatio.Exclusive(CONF_TOKEN, ATTR_CREDENTIALS): str,
    }
)

TOPIC_FILTER_SCHEMA = probatio.Schema(
    {
        probatio.Optional(CONF_PRIORITY): SelectSelector(
            SelectSelectorConfig(
                multiple=True,
                options=["5", "4", "3", "2", "1"],
                mode=SelectSelectorMode.DROPDOWN,
                translation_key="priority",
            )
        ),
        probatio.Optional(CONF_TAGS): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.TEXT,
                multiple=True,
            ),
        ),
        probatio.Optional(CONF_TITLE): str,
        probatio.Optional(CONF_MESSAGE): str,
    }
)


STEP_USER_TOPIC_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_TOPIC): str,
        # Name field is no longer allowed in config flow schemas
        # pylint: disable-next=home-assistant-config-flow-name-field
        probatio.Optional(CONF_NAME): str,
        probatio.Required(SECTION_FILTER): data_entry_flow.section(
            TOPIC_FILTER_SCHEMA,
            {"collapsed": True},
        ),
    }
)

RE_TOPIC = re.compile("^[-_a-zA-Z0-9]{1,64}$")


class NtfyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ntfy."""

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return subentries supported by this integration."""
        return {SUBENTRY_TYPE_TOPIC: TopicSubentryFlowHandler}

    #GA4 Slice
    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow for managing categories."""
        return NtfyOptionsFlowHandler()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            url = URL(user_input[CONF_URL])
            username = user_input[SECTION_AUTH].get(CONF_USERNAME)
            self._async_abort_entries_match(
                {
                    CONF_URL: url.human_repr(),
                    CONF_USERNAME: username,
                }
            )
            session = async_get_clientsession(self.hass, user_input[CONF_VERIFY_SSL])
            if username:
                ntfy = Ntfy(
                    user_input[CONF_URL],
                    session,
                    username,
                    user_input[SECTION_AUTH].get(CONF_PASSWORD, ""),
                )
            else:
                ntfy = Ntfy(user_input[CONF_URL], session)

            try:
                account = await ntfy.account()
                token = (
                    (await ntfy.generate_token("Home Assistant")).token
                    if account.username != "*"
                    else None
                )
            except NtfyUnauthorizedAuthenticationError:
                errors["base"] = "invalid_auth"
            except NtfyHTTPError as e:
                _LOGGER.debug("Error %s: %s [%s]", e.code, e.error, e.link)
                errors["base"] = "cannot_connect"
            except NtfyException:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if TYPE_CHECKING:
                    assert url.host
                return self.async_create_entry(
                    title=url.host,
                    data={
                        CONF_URL: url.human_repr(),
                        CONF_USERNAME: username,
                        CONF_TOKEN: token,
                        CONF_VERIFY_SSL: user_input[CONF_VERIFY_SSL],
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=STEP_USER_DATA_SCHEMA, suggested_values=user_input
            ),
            errors=errors,
        )

    @override
    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """Start subentry flow after creating main entry."""
        subentry_result = await self.hass.config_entries.subentries.async_init(
            (result["result"].entry_id, SUBENTRY_TYPE_TOPIC),
            context=SubentryFlowContext(source=SOURCE_USER),
        )
        result["next_flow"] = (
            FlowType.CONFIG_SUBENTRIES_FLOW,
            subentry_result["flow_id"],
        )
        return result

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Perform reauth upon an API authentication error."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm reauthentication dialog."""
        errors: dict[str, str] = {}

        entry = self._get_reauth_entry()

        if user_input is not None:
            session = async_get_clientsession(self.hass)
            if token := user_input.get(CONF_TOKEN):
                ntfy = Ntfy(
                    entry.data[CONF_URL],
                    session,
                    token=user_input[CONF_TOKEN],
                )
            else:
                ntfy = Ntfy(
                    entry.data[CONF_URL],
                    session,
                    username=entry.data[CONF_USERNAME],
                    password=user_input[CONF_PASSWORD],
                )

            try:
                account = await ntfy.account()
                token = (
                    (await ntfy.generate_token("Home Assistant")).token
                    if not user_input.get(CONF_TOKEN)
                    else user_input[CONF_TOKEN]
                )
            except NtfyUnauthorizedAuthenticationError:
                errors["base"] = "invalid_auth"
            except NtfyHTTPError as e:
                _LOGGER.debug("Error %s: %s [%s]", e.code, e.error, e.link)
                errors["base"] = "cannot_connect"
            except NtfyException:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if entry.data[CONF_USERNAME] != account.username:
                    return self.async_abort(
                        reason="account_mismatch",
                        description_placeholders={
                            CONF_USERNAME: entry.data[CONF_USERNAME],
                            "wrong_username": account.username,
                        },
                    )
                return self.async_update_and_abort(
                    entry,
                    data_updates={CONF_TOKEN: token},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=STEP_REAUTH_DATA_SCHEMA, suggested_values=user_input
            ),
            errors=errors,
            description_placeholders={CONF_USERNAME: entry.data[CONF_USERNAME]},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfigure flow for ntfy."""
        errors: dict[str, str] = {}

        entry = self._get_reconfigure_entry()

        if user_input is not None:
            session = async_get_clientsession(self.hass)
            if token := user_input.get(CONF_TOKEN):
                ntfy = Ntfy(
                    entry.data[CONF_URL],
                    session,
                    token=user_input[CONF_TOKEN],
                )
            else:
                ntfy = Ntfy(
                    entry.data[CONF_URL],
                    session,
                    username=user_input.get(CONF_USERNAME, entry.data[CONF_USERNAME]),
                    password=user_input[CONF_PASSWORD],
                )

            try:
                account = await ntfy.account()
                if not token:
                    token = (await ntfy.generate_token("Home Assistant")).token
            except NtfyUnauthorizedAuthenticationError:
                errors["base"] = "invalid_auth"
            except NtfyHTTPError as e:
                _LOGGER.debug("Error %s: %s [%s]", e.code, e.error, e.link)
                errors["base"] = "cannot_connect"
            except NtfyException:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if entry.data[CONF_USERNAME]:
                    if entry.data[CONF_USERNAME] != account.username:
                        return self.async_abort(
                            reason="account_mismatch",
                            description_placeholders={
                                CONF_USERNAME: entry.data[CONF_USERNAME],
                                "wrong_username": account.username,
                            },
                        )

                    return self.async_update_and_abort(
                        entry,
                        data_updates={CONF_TOKEN: token},
                    )
                self._async_abort_entries_match(
                    {
                        CONF_URL: entry.data[CONF_URL],
                        CONF_USERNAME: account.username,
                    }
                )
                return self.async_update_and_abort(
                    entry,
                    data_updates={
                        CONF_USERNAME: account.username,
                        CONF_TOKEN: token,
                    },
                )
        if entry.data[CONF_USERNAME]:
            return self.async_show_form(
                step_id="reconfigure_user",
                data_schema=self.add_suggested_values_to_schema(
                    data_schema=STEP_REAUTH_DATA_SCHEMA,
                    suggested_values=user_input,
                ),
                errors=errors,
                description_placeholders={
                    CONF_NAME: entry.title,
                    CONF_USERNAME: entry.data[CONF_USERNAME],
                },
            )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=STEP_RECONFIGURE_DATA_SCHEMA,
                suggested_values=user_input,
            ),
            errors=errors,
            description_placeholders={CONF_NAME: entry.title},
        )

    async def async_step_reconfigure_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfigure flow for authenticated ntfy entry."""

        return await self.async_step_reconfigure(user_input)


class TopicSubentryFlowHandler(ConfigSubentryFlow):
    """Handle subentry flow for adding and modifying a topic."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """User flow to add a new topic."""

        return self.async_show_menu(
            step_id="user",
            menu_options=["add_topic", "generate_topic"],
        )

    async def async_step_generate_topic(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """User flow to add a new topic."""
        topic = "".join(
            random.choices(
                string.ascii_lowercase + string.ascii_uppercase + string.digits,
                k=16,
            )
        )
        return self.async_show_form(
            step_id="add_topic",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=self._build_topic_schema(include_topic_fields=True), #GA4 ------------------
                suggested_values={CONF_TOPIC: topic},
            ),
        )

    async def async_step_add_topic(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """User flow to add a new topic."""
        config_entry = self._get_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            if not RE_TOPIC.match(user_input[CONF_TOPIC]):
                errors["base"] = "invalid_topic"
            else:
                for existing_subentry in config_entry.subentries.values():
                    if existing_subentry.unique_id == user_input[CONF_TOPIC]:
                        return self.async_abort(reason="already_configured")

                selected_cats = user_input.get(CONF_CATEGORIES, [])
                self._register_new_categories(selected_cats)
                return self.async_create_entry(
                    title=_format_topic_title(
                        user_input[CONF_TOPIC],
                        user_input.get(CONF_NAME),
                        selected_cats,
                    ),
                    data={
                        CONF_TOPIC: user_input[CONF_TOPIC],
                        CONF_NAME: user_input.get(CONF_NAME),
                        CONF_CATEGORIES: selected_cats,
                        **user_input[SECTION_FILTER],
                    },
                    unique_id=user_input[CONF_TOPIC],
                )

        return self.async_show_form(
            step_id="add_topic",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=self._build_topic_schema(include_topic_fields=True),
                suggested_values=user_input,
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Reconfigure flow to modify an existing topic."""
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        subentry_data = entry.subentries[subentry.subentry_id].data

        if user_input is not None:
            selected_cats = user_input.get(CONF_CATEGORIES, [])
            self._register_new_categories(selected_cats)
            return self.async_update_and_abort(
                entry,
                subentry,
                title=_format_topic_title(
                    subentry_data[CONF_TOPIC],
                    subentry_data.get(CONF_NAME),
                    selected_cats,
                ),
                data_updates={**subentry_data, **user_input},
            )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=self._build_topic_schema(include_topic_fields=False),
                suggested_values=subentry_data,
            ),
            description_placeholders={CONF_TOPIC: subentry_data[CONF_TOPIC]},
        )
    
    def _build_topic_schema(self, include_topic_fields: bool) -> probatio.Schema:
        """Build topic schema with searchable category selector."""
        entry = self._get_entry()
        existing_categories = sorted(entry.options.get(CONF_CATEGORIES, []))

        category_field = {
            probatio.Optional(CONF_CATEGORIES, default=[]): SelectSelector(
                SelectSelectorConfig(
                    options=existing_categories,
                    multiple=True,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
        }

        if not include_topic_fields:
            return probatio.Schema(
                {**category_field, **TOPIC_FILTER_SCHEMA.schema}
            )

        return probatio.Schema(
            {
                probatio.Required(CONF_TOPIC): str,
                # pylint: disable-next=home-assistant-config-flow-name-field
                probatio.Optional(CONF_NAME): str,
                **category_field,
                probatio.Required(SECTION_FILTER): data_entry_flow.section(
                    TOPIC_FILTER_SCHEMA,
                    {"collapsed": True},
                ),
            }
        )

    def _register_new_categories(self, selected: list[str]) -> None:
        """Persist any newly typed categories into config_entry.options."""
        entry = self._get_entry()
        known = set(entry.options.get(CONF_CATEGORIES, []))
        if not set(selected).issubset(known):
            merged = sorted(known.union(selected))
            self.hass.config_entries.async_update_entry(
                entry, options={**entry.options, CONF_CATEGORIES: merged}
            )


# GROUP ASSIGNMENT 3 VERTICAL SLICE
CATEGORY_FILTER_SCHEMA = probatio.Schema(
    {
        probatio.Optional(CONF_PRIORITY): SelectSelector(
            SelectSelectorConfig(
                multiple=True,
                options=["5", "4", "3", "2", "1"],
                mode=SelectSelectorMode.DROPDOWN,
                translation_key="priority",
            )
        ),
        probatio.Optional(CONF_TAGS): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.TEXT,
                multiple=True,
            ),
        ),
        probatio.Optional(CONF_TITLE): str,
        probatio.Optional(CONF_MESSAGE): str,
    }
)


STEP_USER_CATEGORY_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_CATEGORY): str,
        # Name field is no longer allowed in config flow schemas
        # pylint: disable-next=home-assistant-config-flow-name-field
        probatio.Optional(CONF_NAME): str,
        probatio.Required(SECTION_FILTER): data_entry_flow.section(
            CATEGORY_FILTER_SCHEMA,
            {"collapsed": True},
        ),
    }
)

RE_CATEGORY = re.compile("^[-_a-zA-Z0-9]{1,64}$")

def _format_topic_title(
    topic: str, name: str | None, categories: list[str]
) -> str:
    """Format topic display title with attached categories."""
    base = name or topic
    if categories:
        return f"{base} [{', '.join(categories)}]"
    return base


class NtfyOptionsFlowHandler(OptionsFlow):
    """Handle options flow for managing categories."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the category management menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["add_category", "rename_category", "delete_category"],
        )

    async def async_step_add_category(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a new category."""
        errors: dict[str, str] = {}
        categories: list[str] = list(self.config_entry.options.get(CONF_CATEGORIES, []))

        if user_input is not None:
            new_cat = user_input[CONF_CATEGORY].strip()
            if not new_cat:
                errors["base"] = "invalid_category"
            elif new_cat in categories:
                errors["base"] = "already_configured"
            else:
                categories.append(new_cat)
                return self.async_create_entry(
                    title="", data={CONF_CATEGORIES: sorted(categories)}
                )

        return self.async_show_form(
            step_id="add_category",
            data_schema=probatio.Schema({probatio.Required(CONF_CATEGORY): str}),
            errors=errors,
        )

    async def async_step_rename_category(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Rename an existing category and update attached topics."""
        categories: list[str] = list(self.config_entry.options.get(CONF_CATEGORIES, []))
        if not categories:
            return self.async_abort(reason="no_categories")

        errors: dict[str, str] = {}
        if user_input is not None:
            old_cat = user_input["old_category"]
            new_cat = user_input["new_category"].strip()
            if not new_cat:
                errors["base"] = "invalid_category"
            elif new_cat in categories and new_cat != old_cat:
                errors["base"] = "already_configured"
            else:
                updated_cats = sorted(
                    new_cat if c == old_cat else c for c in categories
                )
                self._sync_subentry_categories(old_cat, new_cat)
                return self.async_create_entry(
                    title="", data={CONF_CATEGORIES: updated_cats}
                )

        return self.async_show_form(
            step_id="rename_category",
            data_schema=probatio.Schema(
                {
                    probatio.Required("old_category"): SelectSelector(
                        SelectSelectorConfig(
                            options=categories, mode=SelectSelectorMode.DROPDOWN
                        )
                    ),
                    probatio.Required("new_category"): str,
                }
            ),
            errors=errors,
        )

    async def async_step_delete_category(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Delete one or more categories and detach them from topics."""
        categories: list[str] = list(self.config_entry.options.get(CONF_CATEGORIES, []))
        if not categories:
            return self.async_abort(reason="no_categories")

        if user_input is not None:
            to_delete = set(user_input[CONF_CATEGORIES])
            remaining = [c for c in categories if c not in to_delete]
            for old_cat in to_delete:
                self._sync_subentry_categories(old_cat, None)
            return self.async_create_entry(
                title="", data={CONF_CATEGORIES: remaining}
            )

        return self.async_show_form(
            step_id="delete_category",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_CATEGORIES): SelectSelector(
                        SelectSelectorConfig(
                            options=categories,
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    def _sync_subentry_categories(
        self, old_cat: str, new_cat: str | None
    ) -> None:
        """Update or remove a category across all topic subentries."""
        for subentry in self.config_entry.subentries.values():
            sub_cats: list[str] = list(subentry.data.get(CONF_CATEGORIES, []))
            if old_cat not in sub_cats:
                continue
            updated = [
                c
                for c in (new_cat if c == old_cat else c for c in sub_cats)
                if c is not None
            ]
            # Deduplicate while preserving order
            deduped = list(dict.fromkeys(updated))
            new_data = {**subentry.data, CONF_CATEGORIES: deduped}
            new_title = _format_topic_title(
                subentry.data[CONF_TOPIC],
                subentry.data.get(CONF_NAME),
                deduped,
            )
            self.hass.config_entries.async_update_subentry(
                self.config_entry, subentry, data=new_data, title=new_title
            )