"""Shared discovery and entity metadata for the Hoval platforms."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


def add_discovered_entities(entry, async_add_entities, entity_type, accepts) -> None:
    """Listen for discovered datapoints assigned to this entity platform."""
    coordinator = entry.runtime_data
    seen = set()

    def add_discovered() -> None:
        new_keys = coordinator.found - seen
        seen.update(new_keys)
        discovered = [key for key in sorted(new_keys) if accepts(coordinator.points[key])]
        if discovered:
            async_add_entities([entity_type(coordinator, entry, key) for key in discovered])

    entry.async_on_unload(coordinator.async_add_listener(add_discovered))
    add_discovered()


class HovalEntity(CoordinatorEntity):
    """Represent a discovered data point on its Hoval module."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key: str, *, name_from_datapoint: bool = True) -> None:
        super().__init__(coordinator)
        self._key = key
        self.point = point = coordinator.points[key]
        if name_from_datapoint:
            self._attr_name = point.name
        self._attr_icon = point.icon
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{point.unit}")},
            name=f"Hoval {point.module} ({point.unit})",
            manufacturer="Hoval",
            via_device=(DOMAIN, entry.entry_id),
        )

    def _dashboard_attributes(self, entry) -> dict:
        """Expose metadata for the Hoval cards without changing entity identities."""
        point = self.point
        dashboard = point.dashboard_metric
        curve = point.heating_curve_metric
        if not dashboard and not curve:
            return {}
        attributes = {
            "hoval_gateway_id": entry.entry_id,
            "hoval_gateway_name": entry.title,
            "hoval_unit": point.unit,
            "hoval_circuit": point.heating_circuit,
        }
        if dashboard:
            attributes["hoval_metric"] = dashboard
        if curve:
            attributes["hoval_curve_metric"] = curve
        return attributes

    @property
    def available(self) -> bool:
        return super().available and self._key in (self.coordinator.data or {})

    @property
    def reading(self) -> int | float | str | None:
        return (self.coordinator.data or {}).get(self._key)
