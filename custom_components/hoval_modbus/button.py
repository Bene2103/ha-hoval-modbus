"""Expose discovery controls on the Hoval gateway."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add the discovery buttons to the gateway device."""
    async_add_entities([HovalScanButton(entry), HovalStopScanButton(entry)])


class HovalDiscoveryButton(ButtonEntity):
    """Common gateway metadata for discovery controls."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry) -> None:
        self.coordinator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{self._attr_translation_key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Hoval",
            model="TopTronic E Modbus Gateway",
        )


class HovalScanButton(HovalDiscoveryButton):
    """Start a complete background scan when pressed."""

    _attr_translation_key = "scan_all"
    _attr_icon = "mdi:refresh"

    async def async_press(self) -> None:
        self.coordinator.async_start_scan(force=True)


class HovalStopScanButton(HovalDiscoveryButton):
    """Stop discovery while keeping normal datapoint polling active."""

    _attr_translation_key = "stop_scan"
    _attr_icon = "mdi:stop-circle-outline"

    async def async_press(self) -> None:
        await self.coordinator.async_stop_scan()
