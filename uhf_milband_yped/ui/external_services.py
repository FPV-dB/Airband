"""Persistence for optional external-service preferences."""

from __future__ import annotations

import tomllib
from pathlib import Path

EXTERNAL_SERVICES_CONFIG = (
    Path.home() / ".config" / "uhf_milband_yped" / "external_services.toml"
)


def load_external_services() -> dict[str, bool]:
    if not EXTERNAL_SERVICES_CONFIG.exists():
        return {}
    try:
        with EXTERNAL_SERVICES_CONFIG.open("rb") as handle:
            payload = tomllib.load(handle).get("external_services", {})
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {
        key: bool(payload[key])
        for key in (
            "liveatc_enabled",
            "liveatc_show_unverified",
            "liveatc_confirm_before_open",
        )
        if key in payload
    }


def save_external_services(
    liveatc_enabled: bool,
    liveatc_show_unverified: bool,
    liveatc_confirm_before_open: bool,
) -> None:
    EXTERNAL_SERVICES_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "[external_services]\n"
        f"liveatc_enabled = {str(liveatc_enabled).lower()}\n"
        f"liveatc_show_unverified = {str(liveatc_show_unverified).lower()}\n"
        f"liveatc_confirm_before_open = {str(liveatc_confirm_before_open).lower()}\n"
    )
    temporary = EXTERNAL_SERVICES_CONFIG.with_suffix(".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(EXTERNAL_SERVICES_CONFIG)
