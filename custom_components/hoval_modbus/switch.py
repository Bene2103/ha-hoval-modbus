"""Expose writable binary hardware outputs as switches."""

from homeassistant.components.switch import SwitchEntity

from .entity import HovalEntity, add_discovered_entities


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    add_discovered_entities(entry, async_add_entities, HovalSwitch, lambda point: point.switch_output)


class HovalSwitch(HovalEntity, SwitchEntity):
    """Control an output using the workbook's off and on values."""

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator, entry, key)
        self._attr_extra_state_attributes = self._dashboard_attributes(entry)

    @property
    def is_on(self) -> bool | None:
        value = self.reading
        return value == 1 if value in (0, 1) else None

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_write_value(self._key, 1)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_write_value(self._key, 0)
