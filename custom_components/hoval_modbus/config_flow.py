"""Configure a Hoval TopTronic E Modbus TCP gateway."""

from pathlib import Path
from zipfile import BadZipFile

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import SelectSelector
from openpyxl.utils.exceptions import InvalidFileException

from .catalog import installation_modules, load_catalog
from .const import (
    CATALOG_FILENAME,
    COMPONENT_COUNTS,
    CONF_EXTRA_MODULES,
    CONF_REGISTER_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR,
    CONF_UNIT_IDS,
    COUNT_AUTO,
    DOMAIN,
    EXTRA_MODULES,
    READ_AUTO,
    READ_HOLDING_ONLY,
    READ_INPUT,
)

_UNIT_ID_FIELDS = {
    module: f"unit_ids_{module.lower()}" for module in ("WEZ", *EXTRA_MODULES)
}


def installation_fields(settings: dict, *, existing: bool) -> dict:
    """Offer the same module selection in setup and reconfiguration."""
    modules = installation_modules(settings) if existing or settings else {"WEZ", "HKW"}
    return {
        vol.Required(
            CONF_EXTRA_MODULES,
            default=[module for module in EXTRA_MODULES if module in modules],
        ): SelectSelector({
            "translation_key": CONF_EXTRA_MODULES,
            "multiple": True,
            "options": [{"value": module, "label": module} for module in EXTRA_MODULES],
        }),
    }


async def async_discovery_schema(hass, settings: dict) -> vol.Schema:
    """Offer component counts and workbook addresses for the selected modules."""
    catalog = await hass.async_add_executor_job(
        load_catalog, Path(hass.config.path(CATALOG_FILENAME)), hass.config.language,
    )
    modules = installation_modules(settings)
    addresses = {module: set() for module in modules}
    for point in catalog.values():
        if point.module in addresses:
            addresses[point.module].add(point.unit)
    configured = settings.get(CONF_UNIT_IDS, {})
    counts = {
        vol.Required(key, default=settings.get(key, COUNT_AUTO)): SelectSelector({
            "translation_key": "component_count",
            "mode": "dropdown",
            "options": [
                {"value": COUNT_AUTO, "label": "Automatic"},
                *[{"value": str(count), "label": str(count)} for count in range(maximum + 1)],
            ],
        })
        for key, (_, _, maximum, supported) in COMPONENT_COUNTS.items() if modules & supported
    }
    unit_ids = {
        vol.Optional(
            field, default=[str(unit) for unit in configured.get(module, ()) if unit in addresses[module]],
        ): SelectSelector({
            "mode": "dropdown",
            "multiple": True,
            "options": [str(unit) for unit in sorted(addresses[module])],
        })
        for module, field in _UNIT_ID_FIELDS.items() if addresses.get(module)
    }
    return vol.Schema({**counts, **unit_ids})


def discovery_settings(user_input: dict) -> dict:
    """Save component counts and normalize the optional unit ID selections."""
    unit_ids = {
        module: sorted({int(unit) for unit in user_input[field]})
        for module, field in _UNIT_ID_FIELDS.items() if user_input.get(field)
    }
    counts = {key: user_input[key] for key in COMPONENT_COUNTS if key in user_input}
    return {**counts, CONF_UNIT_IDS: unit_ids}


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
                    self._discovery_schema = await async_discovery_schema(self.hass, user_input)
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
        """Restrict discovery to the installed components and known addresses."""
        if user_input is None:
            return self.async_show_form(step_id="unit_ids", data_schema=self._discovery_schema)
        host = self._gateway_settings[CONF_HOST]
        return self.async_create_entry(
            title=f"Hoval TopTronic E ({host})",
            data={**self._gateway_settings, **discovery_settings(user_input)},
        )


class HovalOptionsFlow(config_entries.OptionsFlowWithReload):
    """Change which modules are discovered without recreating the gateway entry."""

    async def async_step_init(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            # Shadow the old dedicated switch in existing config entry data.
            user_input = {**user_input, CONF_SOLAR: "SOL" in user_input[CONF_EXTRA_MODULES]}
            current.update(user_input)
            try:
                self._discovery_schema = await async_discovery_schema(self.hass, current)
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
        """Save the component counts and addresses for an existing entry."""
        if user_input is None:
            return self.async_show_form(step_id="unit_ids", data_schema=self._discovery_schema)
        return self.async_create_entry(
            title="", data={**self._installation, **discovery_settings(user_input)},
        )
