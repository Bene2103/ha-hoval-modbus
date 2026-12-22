"""Provide sensor entities as Hoval data points are discovered."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, PERCENTAGE
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .catalog import NO_CLASS
from .const import DOMAIN, STATUS_TEXT_ID_SUFFIX
from .entity import HovalEntity, add_discovered_entities
from .status_codes import STATUS_LABELS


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
    add_discovered_entities(
        entry, async_add_entities, HovalStatusSensor, lambda point: point.status_kind is not None,
    )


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


class HovalStatusSensor(HovalEntity, SensorEntity):
    """Expose the readable status alongside the original numeric datapoint."""

    def __init__(self, coordinator, entry, key: str) -> None:
        super().__init__(coordinator, entry, key, name_from_datapoint=False)
        kind = self.point.status_kind
        assert kind is not None
        self._attr_unique_id += STATUS_TEXT_ID_SUFFIX
        self._attr_translation_key = kind
        self._labels = STATUS_LABELS[kind]
        self._german = coordinator.hass.config.language.lower().startswith("de")
        self._status_attributes = {
            "hoval_gateway_id": entry.entry_id,
            "hoval_gateway_name": entry.title,
            "hoval_unit": self.point.unit,
            "hoval_status_text": True,
        }
        if kind == "heat_generator_status":
            self._status_attributes["hoval_metric"] = "status"
        else:
            function_number = self.point.function_number
            assert function_number is not None
            circuit = function_number + 1
            self._attr_translation_placeholders = {"circuit": str(circuit)}
            self._status_attributes.update(
                hoval_circuit=circuit,
                hoval_status_area="floor" if kind == "heating_circuit_status" else "storage",
            )

    @property
    def native_value(self) -> str | None:
        code = self.reading
        if code is None:
            return None
        label = self._labels.get(code)
        if label is not None:
            return label[self._german]
        return f"Unbekannter Code {code}" if self._german else f"Unknown code {code}"

    @property
    def extra_state_attributes(self) -> dict:
        return {**self._status_attributes, "status_code": self.reading}
