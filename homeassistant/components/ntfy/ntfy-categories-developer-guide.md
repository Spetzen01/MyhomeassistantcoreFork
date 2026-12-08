# Contributing to ntfy categories

Scope: `homeassistant/components/ntfy/`, `tests/components/ntfy/`.

## How it works

- A category is an optional field present in a subentry. The entry's title is prefixed with `[Category] ` and HA filters through it.
- The full category processing is in the `category.py` file (`with_category`, `resolve_category`) and is based upon a case-insensitive match with category names.
- The category key is saved in its set form and is never stored as category: None.

```mermaid
flowchart LR
    U[User in HA UI] --> TF[TopicSubentryFlowHandler<br/>config_flow.py]
    TF -->|category text| CAT[category.py<br/>resolve_category, with_category]
    CAT -->|topic data, category key only if set| SUB[(Topic subentry<br/>title: Category prefix)]
    SUB --> N[notify.py]
    SUB --> E[event.py]
    N --> BASE[NtfyBaseEntity<br/>entity.py]
    E --> BASE
    SUB -.->|HA search on title prefix| F[Filter by category]
```

Only `category.py` and the topic flow in `config_flow.py` know about categories. `notify.py`, `event.py` and `entity.py` are unchanged.

## Setup

Python 3.14.2 or newer. Install `PyTurboJPEG`, `paho-mqtt`, `aiohasupervisor`, `ha-ffmpeg`, `mutagen`, then run `python -m script.translations develop --all`.

## Before you have a PR

```bash
pytest tests/components/ntfy/ --cov=homeassistant.components.ntfy --cov-branch --cov-report=term-missing
ruff check homeassistant/components/ntfy tests/components/ntfy
ruff format --check homeassistant/components/ntfy tests/components/ntfy
mypy homeassistant/components/ntfy
prek run --files $(git diff --name-only HEAD~1)
```

Expected: 112 tests pass. Add or update tests in `tests/components/ntfy/test_category.py` for every behaviour change.

## G7 policy

- Another member must review a PR before it merge.
- Do not click "Sync fork" if not agrreed upon.
- Codecov fails in the fork (no token). Use the `ci-skip-coverage` PR label.

## Known limits

Categories exist only while a topic uses them, filtering is search-based.