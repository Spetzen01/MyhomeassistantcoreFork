"""GA4: Category module with implementation for category behaviour."""

from collections.abc import Mapping

import probatio

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_CATEGORY

CATEGORY_SEPARATOR_OPEN = "["
CATEGORY_SEPARATOR_CLOSE = "] "


def clean_category(value: str | None) -> str | None:
    """Remove tralining and leading spaced from a user added category, empty becomes None."""
    return (value or "").strip() or None


def get_category(subentry: ConfigSubentry) -> str | None:
    """Return the category of a topic subentry."""
    return clean_category(subentry.data.get(CONF_CATEGORY))


def existing_categories(subentries: Mapping[str, ConfigSubentry]) -> list[str]:
    """Return the distinct categories already in use, sorted."""
    return sorted(
        {category for sub in subentries.values() if (category := get_category(sub))},
        key=str.casefold,
    )


def apply_category(
    name: str, category: str | None, old_category: str | None = None
) -> str:
    """Return name prefixed with category, replacing a previous category."""
    if old_category:
        name = name.removeprefix(
            f"{CATEGORY_SEPARATOR_OPEN}{old_category}{CATEGORY_SEPARATOR_CLOSE}"
        )
    return (
        f"{CATEGORY_SEPARATOR_OPEN}{category}{CATEGORY_SEPARATOR_CLOSE}{name}"
        if category
        else name
    )


def category_field(categories: list[str]) -> dict[probatio.Optional, SelectSelector]:
    """Return the schema field for picking an existing or entering a new category."""
    return {
        probatio.Optional(CONF_CATEGORY): SelectSelector(
            SelectSelectorConfig(
                options=categories,
                custom_value=True,
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
    }
