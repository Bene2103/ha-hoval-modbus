"""Configure a Hoval TopTronic E Modbus TCP gateway."""

from pathlib import Path

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import BooleanSelector, SelectSelector

from .const import (
    CATALOG_FILENAME,
    CONF_EXTRA_MODULES,
    CONF_HEATING_CIRCUITS,
    CONF_REGISTER_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR,
    DOMAIN,
    EXTRA_MODULES,
    HEATING_CIRCUITS_AUTO,
    READ_AUTO,
    READ_HOLDING_ONLY,
    READ_INPUT,
)


def installation_fields(settings: dict, *, existing: bool) -> dict:
    """Build the same installation selectors for setup and later changes."""
    return {
        vol.Required(
            CONF_HEATING_CIRCUITS,
            default=settings.get(CONF_HEATING_CIRCUITS, HEATING_CIRCUITS_AUTO),
        ): SelectSelector({
            "translation_key": CONF_HEATING_CIRCUITS,
            "mode": "dropdown",
            "options": [
                {"value": HEATING_CIRCUITS_AUTO, "label": "Automatic"},
                *[{"value": str(count), "label": str(count)} for count in range(6)],
            ],
        }),
        vol.Required(CONF_SOLAR, default=settings.get(CONF_SOLAR, existing)): BooleanSelector(),
        vol.Required(
            CONF_EXTRA_MODULES,
            default=settings.get(CONF_EXTRA_MODULES, list(EXTRA_MODULES) if existing else ["HKW"]),
        ): SelectSelector({
            "translation_key": CONF_EXTRA_MODULES,
            "multiple": True,
            "options": [{"value": module, "label": module} for module in EXTRA_MODULES],
        }),
    }


class HovalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one entry for the gateway and discover its modules."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HovalOptionsFlow()

    async def async_step_user(self, user_input=None):
        """Configure the gateway address and reading options."""
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip().lower()
            if not host or any(char.isspace() for char in host):
                errors[CONF_HOST] = "invalid_host"
            catalog = Path(self.hass.config.path(CATALOG_FILENAME))
            if not await self.hass.async_add_executor_job(catalog.is_file):
                errors["base"] = "missing_catalog"
            if not errors:
                port = user_input[CONF_PORT]
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Hoval TopTronic E ({host})",
                    data={**user_input, CONF_HOST: host},
                )

        cfg = user_input or {}
        schema = vol.Schema({
            vol.Required(CONF_HOST, default=cfg.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=cfg.get(CONF_PORT, 502)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(
                CONF_REGISTER_TYPE, default=cfg.get(CONF_REGISTER_TYPE, READ_AUTO)
            ): vol.In({
                READ_AUTO: "Auto (FC03 → FC04)",
                READ_HOLDING_ONLY: "FC03 — Holding",
                READ_INPUT: "FC04 — Input",
            }),
            vol.Required(CONF_SCAN_INTERVAL, default=cfg.get(CONF_SCAN_INTERVAL, 30)): vol.All(
                vol.Coerce(int), vol.Range(min=5, max=3600)
            ),
            **installation_fields(cfg, existing=False),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


class HovalOptionsFlow(config_entries.OptionsFlowWithReload):
    """Change which modules are discovered without recreating the gateway entry."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(installation_fields(current, existing=True)),
        )
