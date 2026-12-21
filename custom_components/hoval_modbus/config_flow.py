"""Configure a Hoval TopTronic E Modbus TCP gateway."""

from pathlib import Path
from zipfile import BadZipFile

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import BooleanSelector, SelectSelector
from openpyxl.utils.exceptions import InvalidFileException

from .catalog import installation_modules, load_catalog
from .const import (
    CATALOG_FILENAME,
    CONF_EXTRA_MODULES,
    CONF_HEATING_CIRCUITS,
    CONF_REGISTER_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR,
    CONF_UNIT_IDS,
    DOMAIN,
    EXTRA_MODULES,
    HEATING_CIRCUITS_AUTO,
    READ_AUTO,
    READ_HOLDING_ONLY,
    READ_INPUT,
)

_UNIT_ID_FIELDS = {
    module: f"unit_ids_{module.lower()}" for module in ("WEZ", "SOL", *EXTRA_MODULES)
}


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


async def async_unit_id_schema(hass, settings: dict) -> vol.Schema:
    """Offer the addresses defined by the workbook for each selected module."""
    catalog = await hass.async_add_executor_job(
        load_catalog, Path(hass.config.path(CATALOG_FILENAME)), hass.config.language,
    )
    modules = installation_modules(settings)
    addresses = {module: set() for module in modules}
    for point in catalog.values():
        if point.module in addresses:
            addresses[point.module].add(point.unit)
    configured = settings.get(CONF_UNIT_IDS, {})
    return vol.Schema({
        vol.Optional(
            field, default=[str(unit) for unit in configured.get(module, ()) if unit in addresses[module]],
        ): SelectSelector({
            "mode": "dropdown",
            "multiple": True,
            "options": [str(unit) for unit in sorted(addresses[module])],
        })
        for module, field in _UNIT_ID_FIELDS.items() if addresses.get(module)
    })


def selected_unit_ids(user_input: dict) -> dict[str, list[int]]:
    """Convert the optional selections into a stable config-entry value."""
    return {
        module: sorted({int(unit) for unit in user_input[field]})
        for module, field in _UNIT_ID_FIELDS.items() if user_input.get(field)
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
                await self.async_set_unique_id(f"{host}:{user_input[CONF_PORT]}")
                self._abort_if_unique_id_configured()
                try:
                    self._unit_id_schema = await async_unit_id_schema(self.hass, user_input)
                except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException):
                    errors["base"] = "unreadable_catalog"
                else:
                    self._gateway_settings = {**user_input, CONF_HOST: host}
                    return await self.async_step_unit_ids()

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

    async def async_step_unit_ids(self, user_input=None):
        """Restrict discovery to selected addresses where the user knows them."""
        if user_input is None:
            return self.async_show_form(step_id="unit_ids", data_schema=self._unit_id_schema)
        host = self._gateway_settings[CONF_HOST]
        return self.async_create_entry(
            title=f"Hoval TopTronic E ({host})",
            data={**self._gateway_settings, CONF_UNIT_IDS: selected_unit_ids(user_input)},
        )


class HovalOptionsFlow(config_entries.OptionsFlowWithReload):
    """Change which modules are discovered without recreating the gateway entry."""

    async def async_step_init(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            current.update(user_input)
            try:
                self._unit_id_schema = await async_unit_id_schema(self.hass, current)
            except FileNotFoundError:
                errors["base"] = "missing_catalog"
            except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException):
                errors["base"] = "unreadable_catalog"
            else:
                self._installation = {**self.config_entry.options, **user_input}
                return await self.async_step_unit_ids()
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(installation_fields(current, existing=True)), errors=errors,
        )

    async def async_step_unit_ids(self, user_input=None):
        """Save the same per-module address restrictions for an existing entry."""
        if user_input is None:
            return self.async_show_form(step_id="unit_ids", data_schema=self._unit_id_schema)
        return self.async_create_entry(
            title="", data={**self._installation, CONF_UNIT_IDS: selected_unit_ids(user_input)},
        )
