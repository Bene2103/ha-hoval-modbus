"""Provide sensor entities as Hoval data points are discovered."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add entities for datapoints once the gateway returns valid data."""
    coordinator = entry.runtime_data
    added = set()
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Hoval",
        model="TopTronic E Modbus Gateway",
    )

    def add_discovered() -> None:
        discovered = sorted(coordinator.found - added)
        if discovered:
            added.update(discovered)
            async_add_entities([HovalSensor(coordinator, entry, key) for key in discovered])

    entry.async_on_unload(coordinator.async_add_listener(add_discovered))
    add_discovered()


class HovalSensor(CoordinatorEntity, SensorEntity):
    """Expose one read-only Hoval data point."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        point = coordinator.points[key]
        self._attr_name = point.name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{point.unit}")},
            name=f"Hoval {point.module} ({point.unit})",
            manufacturer="Hoval",
            via_device=(DOMAIN, entry.entry_id),
        )
        if point.datatype != "LIST" and point.uom and len(point.uom) <= 32:
            self._attr_native_unit_of_measurement = point.uom
            if point.uom == UnitOfTemperature.CELSIUS:
                self._attr_device_class = SensorDeviceClass.TEMPERATURE
                self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def available(self) -> bool:
        return super().available and self._key in (self.coordinator.data or {})

    @property
    def native_value(self) -> int | float | str | None:
        return (self.coordinator.data or {}).get(self._key)
