"""Read a Hoval heat pump via a TopTronic E Modbus TCP gateway."""

from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import DOMAIN, STATUS_TEXT_ID_SUFFIX
from .coordinator import HovalCoordinator

PLATFORMS = [Platform.SENSOR, Platform.NUMBER, Platform.SELECT, Platform.SWITCH, Platform.BUTTON]

async def async_setup(hass, config) -> bool:
    """Serve the dashboard card as a frontend resource."""
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            "/hoval_modbus/hoval-dashboard-card.js",
            str(Path(__file__).with_name("hoval-dashboard-card.js")),
            False,
        ),
        StaticPathConfig(
            "/hoval_modbus/hoval-heating-curve-card.js",
            str(Path(__file__).with_name("hoval-heating-curve-card.js")),
            False,
        ),
        StaticPathConfig(
            "/hoval_modbus/dashboard",
            str(Path(__file__).with_name("dashboard")),
            False,
        ),
        StaticPathConfig(
            "/hoval_modbus/icon.png",
            str(Path(__file__).with_name("brand") / "icon.png"),
            True,
        ),
    ])
    return True


async def async_setup_entry(hass, entry) -> bool:
    """Load the local catalog and start discovery after forwarding sensors."""
    coordinator = HovalCoordinator(hass, entry)
    entry.async_on_unload(coordinator.client.close)
    prefix = f"{entry.entry_id}_"
    registered = {
        entity.unique_id.removeprefix(prefix).removesuffix(STATUS_TEXT_ID_SUFFIX)
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.platform == DOMAIN and entity.unique_id.startswith(prefix)
    }
    try:
        await coordinator.async_load_catalog(registered)
    except UpdateFailed as err:
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if coordinator.found:
        entry.async_create_background_task(
            hass, coordinator.async_refresh_before_scan(), "Hoval initial refresh"
        )
    else:
        coordinator.async_start_scan()
    return True


async def async_unload_entry(hass, entry) -> bool:
    """Unload the sensors and release the TCP connection."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
