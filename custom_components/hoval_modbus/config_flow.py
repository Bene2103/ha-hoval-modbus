"""Configure a Hoval TopTronic E Modbus TCP gateway."""

from pathlib import Path

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT

from .const import CATALOG_FILENAME, CONF_REGISTER_TYPE, CONF_SCAN_INTERVAL, DOMAIN


class HovalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one entry for the gateway and discover its modules."""

    VERSION = 1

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
                CONF_REGISTER_TYPE, default=cfg.get(CONF_REGISTER_TYPE, "holding")
            ): vol.In({"holding": "FC03 — Holding", "input": "FC04 — Input"}),
            vol.Required(CONF_SCAN_INTERVAL, default=cfg.get(CONF_SCAN_INTERVAL, 30)): vol.All(
                vol.Coerce(int), vol.Range(min=5, max=3600)
            ),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
