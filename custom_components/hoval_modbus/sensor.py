"""Provide sensor entities as Hoval data points are discovered."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .entity import HovalEntity, add_discovered_entities


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add entities for datapoints once the gateway returns valid data."""
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Hoval",
        model="TopTronic E Modbus Gateway",
    )

    add_discovered_entities(entry, async_add_entities, HovalSensor, lambda point: True)


class HovalSensor(HovalEntity, SensorEntity):
    """Expose one read-only Hoval data point."""

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator, entry, key)
        point = self.point
        if metric := point.dashboard_metric:
            self._attr_extra_state_attributes = {
                "hoval_gateway_id": entry.entry_id,
                "hoval_gateway_name": entry.title,
                "hoval_metric": metric,
                "hoval_unit": point.unit,
                "hoval_circuit": point.heating_circuit,
            }
        if point.datatype != "LIST" and point.uom and len(point.uom) <= 32:
            self._attr_native_unit_of_measurement = point.uom
            if point.uom == UnitOfTemperature.CELSIUS:
                self._attr_device_class = SensorDeviceClass.TEMPERATURE
                self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | float | str | None:
        return self.reading
