"""Read a Hoval heat pump via a TopTronic E Modbus TCP gateway."""

from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import UpdateFailed

from .coordinator import HovalCoordinator

PLATFORMS = [Platform.SENSOR, Platform.NUMBER, Platform.SELECT]

async def async_setup_entry(hass, entry) -> bool:
    """Load the local catalog and start discovery after forwarding sensors."""
    coordinator = HovalCoordinator(hass, entry)
    entry.async_on_unload(coordinator.client.close)
    try:
        await coordinator.async_load_catalog()
    except UpdateFailed as err:
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, coordinator.async_discover(), "Hoval register discovery")
    return True


async def async_unload_entry(hass, entry) -> bool:
    """Unload the sensors and release the TCP connection."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
