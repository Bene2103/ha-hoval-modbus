"""Provide sensor entities as Hoval data points are discovered."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, PERCENTAGE
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .catalog import NO_CLASS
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

    async_add_entities([HovalScanProgress(entry)])
    registry = er.async_get(hass)

    def accepts(point):
        return not point.writable or (
            # Keep the read-only mirror for existing dashboards and automations.
            registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{point.key}") is not None
        )

    add_discovered_entities(entry, async_add_entities, HovalSensor, accepts)


class HovalScanProgress(SensorEntity):
    """Report discovery progress even while the gateway is unavailable."""

    _attr_has_entity_name = True
    _attr_translation_key = "scan_progress"
    _attr_icon = "mdi:progress-check"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 3
    _attr_should_poll = False

    def __init__(self, entry) -> None:
        self.coordinator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_scan_progress"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})
        self._last_update = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_scan_listener(self._handle_progress))

    def _handle_progress(self) -> None:
        coordinator = self.coordinator
        update = (
            coordinator.scan_checked, coordinator.scan_status,
            coordinator.scan_unit, len(coordinator.found),
        )
        if update != self._last_update:
            self._last_update = update
            self.async_write_ha_state()

    @property
    def native_value(self) -> int | float:
        coordinator = self.coordinator
        if coordinator.scan_complete:
            return 100
        if not coordinator.scan_total:
            return 0
        return min(99.999, round(coordinator.scan_checked * 100 / coordinator.scan_total, 3))

    @property
    def extra_state_attributes(self) -> dict:
        coordinator = self.coordinator
        return {
            "scan_status": coordinator.scan_status,
            "checked_datapoints": coordinator.scan_checked,
            "total_datapoints": coordinator.scan_total,
            "discovered_datapoints": len(coordinator.found),
            "current_unit_id": coordinator.scan_unit,
        }


class HovalSensor(HovalEntity, SensorEntity):
    """Expose one read-only Hoval data point."""

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator, entry, key)
        point = self.point
        self._attr_extra_state_attributes = self._dashboard_attributes(entry)
        if point.datatype != "LIST":
            if point.uom and len(point.uom) <= 32:
                self._attr_native_unit_of_measurement = point.uom
            device_class = point.sensor_device_class
            if device_class is not None:
                self._attr_device_class = SensorDeviceClass(device_class)
            if point.state_class not in (None, NO_CLASS):
                self._attr_state_class = SensorStateClass(point.state_class)
            elif point.state_class is None and device_class == SensorDeviceClass.TEMPERATURE:
                self._attr_state_class = SensorStateClass.MEASUREMENT
            if point.display_precision is not None:
                self._attr_suggested_display_precision = point.display_precision

    @property
    def native_value(self) -> int | float | str | None:
        return self.reading
