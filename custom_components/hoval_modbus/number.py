"""Writable numeric Hoval datapoints."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.number.const import NumberDeviceClass
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .entity import HovalEntity, add_discovered_entities


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    registry = er.async_get(hass)

    def accepts(point):
        return point.write_range is not None and (
            not point.switch_output
            # Keep registered numeric controls usable by existing automations.
            or registry.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_{point.key}") is not None
        )

    add_discovered_entities(entry, async_add_entities, HovalNumber, accepts)


class HovalNumber(HovalEntity, NumberEntity):
    """Expose the workbook's scaled limits and step for a numeric setting."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator, entry, key)
        attributes = self._dashboard_attributes(entry)
        if self.point.uses_datatype_write_limits:
            attributes["hoval_write_limits"] = "datatype"
        if attributes:
            self._attr_extra_state_attributes = attributes
        minimum, maximum, step = self.point.write_range
        scale = 10 ** self.point.decimals
        self._attr_native_min_value = minimum / scale
        self._attr_native_max_value = maximum / scale
        self._attr_native_step = step / scale
        if self.point.device_class in NumberDeviceClass:
            self._attr_device_class = NumberDeviceClass(self.point.device_class)
        if self.point.uom and len(self.point.uom) <= 32:
            # Keep the workbook's unit so the frontend applies the native step.
            self._attr_native_unit_of_measurement = self.point.uom

    @property
    def native_value(self) -> int | float | None:
        value = self.reading
        return value if isinstance(value, (int, float)) else None

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_write_value(self._key, value)
