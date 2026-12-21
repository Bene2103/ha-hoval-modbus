"""Writable Hoval operating modes and other LIST values."""

from homeassistant.components.select import SelectEntity

from .entity import HovalEntity, add_discovered_entities


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    add_discovered_entities(entry, async_add_entities, HovalSelect, lambda point: bool(point.write_mask))


class HovalSelect(HovalEntity, SelectEntity):
    """Expose the valid values selected by the workbook's LIST mask."""

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator, entry, key)
        self._attr_extra_state_attributes = self._dashboard_attributes(entry)
        self._attr_options = list(self.point.choices)

    @property
    def current_option(self) -> str | None:
        option = str(self.reading)
        return option if option in self._attr_options else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_write_value(self._key, option)
