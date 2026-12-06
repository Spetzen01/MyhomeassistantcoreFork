"""GA4: Category module with implementation for category behaviour."""

from collections.abc import Mapping
from typing import Any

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


def resolve_category(
    value: str | None, subentries: Mapping[str, ConfigSubentry]
) -> str | None:
    """Return the cleaned category, reusing the spelling of an existing one.

    Matching is case-insensitive.
    """
    if (category := clean_category(value)) is None:
        return None
    for existing in existing_categories(subentries):
        if existing.casefold() == category.casefold():
            return existing
    return category


def with_category(data: dict[str, Any], category: str | None) -> dict[str, Any]:
    """Return topic data with the category set, or without the key if none.

    Help existing topic behaviour and tests stay unchanged (in our GA3, EC1.3).
    """
    data = {key: value for key, value in data.items() if key != CONF_CATEGORY}
    if category:
        data[CONF_CATEGORY] = category
    return data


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
