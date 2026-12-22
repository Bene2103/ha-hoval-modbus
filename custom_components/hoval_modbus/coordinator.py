"""Discover readable Hoval points and poll them over a shared Modbus TCP connection."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from inspect import signature
from itertools import accumulate, groupby
import logging
from pathlib import Path
from zipfile import BadZipFile

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from openpyxl.utils.exceptions import InvalidFileException
from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException, ModbusIOException

from .catalog import (
    Datapoint, apply_datapoint_options, blocks, component_limits, filter_catalog,
    installation_modules, load_catalog,
)
from .const import (
    CATALOG_FILENAME,
    CONF_DATAPOINT_OVERRIDES,
    CONF_EXTRA_MODULES,
    CONF_HEATING_CIRCUITS,
    CONF_REGISTER_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR,
    CONF_UNIT_IDS,
    COUNT_AUTO,
    DOMAIN,
    READ_AUTO,
    READ_HOLDING,
    READ_HOLDING_ONLY,
    READ_INPUT,
    SOL_ALTERNATE_UNIT,
    SOL_REFERENCE_ADDRESS,
    SOL_REFERENCE_UNIT,
)

_LOGGER = logging.getLogger(__name__)
_SOL_REFERENCE = f"{SOL_REFERENCE_UNIT}:{SOL_REFERENCE_ADDRESS}"
_LEGACY_SOL_REFERENCE = f"{SOL_ALTERNATE_UNIT}:{SOL_REFERENCE_ADDRESS}"
_SCAN_PLAN_VERSION = 2


def _scope_only_narrows_discovery(
    previous: dict, current: dict, catalog: dict[str, Datapoint], points: dict[str, Datapoint]
) -> bool:
    """Keep a completed scan if every remaining register used the same route."""
    modules = set(current["modules"])
    if not modules <= set(previous.get("modules", ())):
        return False
    if current["solar"] and not previous.get("solar"):
        return False
    remaining = {"WEZ", *modules}
    if current["solar"]:
        remaining.add("SOL")
    previous_units = previous.get(CONF_UNIT_IDS, {})
    current_units = current.get(CONF_UNIT_IDS, {})
    if any(previous.get(field) != current[field] for field in ("workbook_mtime", "workbook_size", "read_mode")):
        return False
    if any(previous_units.get(module) != current_units.get(module) for module in remaining):
        return False
    previous_points = filter_catalog(catalog, {
        CONF_EXTRA_MODULES: previous.get("modules", ()),
        CONF_SOLAR: previous.get("solar", False),
        CONF_HEATING_CIRCUITS: previous.get("heating_circuits", COUNT_AUTO),
        CONF_UNIT_IDS: previous_units,
        **previous.get("component_counts", {}),
    })
    return points.keys() <= previous_points.keys()


class HovalCoordinator(DataUpdateCoordinator[dict[str, int | float | str]]):
    """Provide discovered values to Home Assistant sensor entities."""

    def __init__(self, hass, entry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=entry.title,
            update_interval=timedelta(seconds=entry.data[CONF_SCAN_INTERVAL]),
        )
        self.points = {}
        self.configured_points = {}
        self.workbook_points: dict[str, Datapoint] = {}
        self.workbook_keys: set[str] = set()
        self.managed_keys: set[str] = set()
        self.installation = {**entry.data, **entry.options}
        self.found = set()
        self.data = {}
        self.scan_scope: dict = {}
        self.scan_cursor = 0
        self.scan_complete = False
        self.scan_task: asyncio.Task | None = None
        self.scan_stop = asyncio.Event()
        self.scan_plan: list[list[Datapoint]] = []
        self.scan_counts = [0]
        self.scan_unit: int | None = None
        self.scan_status = "idle"
        self.scan_listeners: set[Callable[[], None]] = set()
        self.solar_alternate_keys: set[str] = set()
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.client = AsyncModbusTcpClient(
            entry.data[CONF_HOST], port=entry.data[CONF_PORT], timeout=2, retries=0,
        )
        self.read_mode = entry.data.get(CONF_REGISTER_TYPE, READ_AUTO)
        # Existing entries used "holding" for the previous default.
        if self.read_mode == READ_HOLDING:
            self.read_mode = READ_AUTO
        self.read_functions = {
            READ_HOLDING: self.client.read_holding_registers,
            READ_INPUT: self.client.read_input_registers,
        }
        self.preferred_functions: dict[str, str] = {}
        self.unit_parameter = (
            "device_id"
            if "device_id" in signature(self.client.read_holding_registers).parameters
            else "slave"
        )
        self.request_lock = asyncio.Lock()
        self.write_sequence = 0
        self.last_writes: dict[str, tuple[int, int | float | str | None]] = {}

    async def async_load_catalog(self, registered: set[str] | None = None) -> None:
        """Load the catalog in a worker and restore previously responding points."""
        path = Path(self.hass.config.path(CATALOG_FILENAME))
        try:
            workbook = await self.hass.async_add_executor_job(path.stat)
            catalog = await self.hass.async_add_executor_job(
                load_catalog, path, self.hass.config.language
            )
        except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException) as err:
            raise UpdateFailed(f"Cannot load {CATALOG_FILENAME}: {err}") from err
        workbook_points = filter_catalog(catalog, self.installation)
        self.workbook_points = workbook_points
        self.workbook_keys = set(catalog)
        self.configured_points, self.points = apply_datapoint_options(workbook_points, self.installation)
        self.managed_keys = self.points.keys() & self.installation.get(CONF_DATAPOINT_OVERRIDES, {}).keys()
        cache = await self.store.async_load() or {}
        self.found = self.managed_keys | (
            self.points.keys() & (set(cache.get("found", [])) | (registered or set()))
        )
        unit_ids = self.installation.get(CONF_UNIT_IDS, {})
        if not unit_ids.get("SOL"):
            self.solar_alternate_keys = self.found & set(cache.get("solar_alternate_keys", []))
        automatic = [point for point in workbook_points.values() if not unit_ids.get(point.module)]
        solar_points = sorted(
            (
                point for point in automatic
                if point.module == "SOL" and point.unit == SOL_REFERENCE_UNIT
            ),
            key=lambda point: (point.key != _SOL_REFERENCE, point.address),
        )
        self.scan_plan = list(blocks(
            point for point in workbook_points.values() if unit_ids.get(point.module)
        ))
        self.scan_plan.extend([point] for point in solar_points)
        self.scan_plan.extend(blocks(
            point for point in automatic
            if not (point.module == "SOL" and point.unit == SOL_REFERENCE_UNIT)
            and (point.key != _LEGACY_SOL_REFERENCE or point.key in self.found)
        ))
        self.scan_counts = list(accumulate((len(block) for block in self.scan_plan), initial=0))
        modules = installation_modules(self.installation)
        limits = component_limits(self.installation, modules)
        self.scan_scope = {
            "heating_circuits": self.installation.get(CONF_HEATING_CIRCUITS, COUNT_AUTO),
            "solar": "SOL" in modules,
            "modules": sorted(modules - {"WEZ", "SOL"}),
            "workbook_mtime": workbook.st_mtime_ns,
            "workbook_size": workbook.st_size,
            "read_mode": self.read_mode,
        }
        if limits.pop(CONF_HEATING_CIRCUITS, None) == 1:
            # The WEZ diagnostic exclusion changes the plan for old one-circuit installations.
            self.scan_scope["omit_wez_diagnostics"] = True
        if limits:
            self.scan_scope["component_counts"] = limits
        if unit_ids:
            self.scan_scope[CONF_UNIT_IDS] = unit_ids
        if self.read_mode == READ_AUTO:
            self.preferred_functions = {
                key: function
                for key, function in cache.get("read_functions", {}).items()
                if key in self.found and function in self.read_functions
            }
        previous_scope = cache.get("scan_scope")
        if previous_scope == self.scan_scope:
            self.scan_complete = cache.get("scan_complete", False)
            if not self.scan_complete and cache.get("scan_cancelled"):
                self.scan_stop.set()
                self.scan_status = "cancelled"
            if cache.get("scan_plan_version") == _SCAN_PLAN_VERSION:
                self.scan_cursor = min(cache.get("scan_cursor", 0), len(self.scan_plan))
        elif previous_scope and cache.get("scan_complete") and _scope_only_narrows_discovery(
            previous_scope, self.scan_scope, catalog, workbook_points
        ):
            self.scan_complete = True
            self.scan_cursor = len(self.scan_plan)
            await self.store.async_save(self._discovery_cache())
        elif "scan_scope" not in cache and "found" in cache:
            # Earlier versions did not distinguish checkpoints from the end of a scan.
            # Keep their known results and let the user request a fresh scan.
            self.scan_complete = True
            await self.store.async_save(self._discovery_cache())
        if self.scan_complete:
            self.scan_status = "complete"
            self.scan_cursor = len(self.scan_plan)

    def _discovery_cache(self) -> dict:
        return {
            "found": sorted(self.found),
            "read_functions": self.preferred_functions.copy(),
            "scan_scope": self.scan_scope,
            "scan_plan_version": _SCAN_PLAN_VERSION,
            "scan_cursor": self.scan_cursor,
            "scan_complete": self.scan_complete,
            "scan_cancelled": self.scan_stop.is_set(),
            "solar_alternate_keys": sorted(self.solar_alternate_keys),
        }

    def async_add_scan_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Subscribe to scan progress independently of sensor polling."""
        self.scan_listeners.add(listener)
        return lambda: self.scan_listeners.discard(listener)

    def _notify_scan_listeners(self) -> None:
        for listener in tuple(self.scan_listeners):
            listener()

    @property
    def scan_total(self) -> int:
        return self.scan_counts[-1]

    @property
    def scan_checked(self) -> int:
        return self.scan_counts[self.scan_cursor]

    def async_start_scan(self, *, force: bool = False) -> None:
        """Start or resume discovery, with at most one scan per gateway."""
        if self.scan_status == "cancelling" or (
            self.scan_task is not None and not self.scan_task.done()
        ):
            return
        if force:
            self.scan_cursor = 0
            self.scan_complete = False
            self.scan_stop.clear()
        if not self.scan_complete and not self.scan_stop.is_set():
            self.scan_task = self.config_entry.async_create_background_task(
                self.hass, self.async_discover(), "Hoval register discovery"
            )

    async def async_stop_scan(self) -> None:
        """Stop discovery and keep the last checked block and known entities."""
        if self.scan_complete or self.scan_stop.is_set():
            return
        self.scan_stop.set()
        self.scan_status = "cancelling"
        self._notify_scan_listeners()
        if self.scan_task is None or self.scan_task.done():
            await self._async_finish_cancelled_scan()
        else:
            # Record the stop even if Home Assistant reloads during a pending read.
            await self.store.async_save(self._discovery_cache())

    async def _async_finish_cancelled_scan(self) -> None:
        self.scan_unit = None
        await self.store.async_save(self._discovery_cache())
        self.scan_status = "cancelled"
        self._notify_scan_listeners()

    async def async_refresh_before_scan(self) -> None:
        """Restore live values for known entities before starting discovery traffic."""
        await self.async_refresh()
        self.async_start_scan()

    def _read_order(self, key: str) -> tuple[str, ...]:
        if self.read_mode == READ_INPUT:
            return (READ_INPUT,)
        if self.read_mode == READ_HOLDING_ONLY:
            return (READ_HOLDING,)
        if self.preferred_functions.get(key) == READ_INPUT:
            return READ_INPUT, READ_HOLDING
        return READ_HOLDING, READ_INPUT

    async def _ensure_connection(self) -> None:
        if not self.client.connected and not await self.client.connect():
            raise UpdateFailed("The Hoval Modbus TCP gateway is unavailable")

    async def _read_words(self, function: str, address: int, count: int, unit: int):
        """Read registers while the caller owns the connection lock."""
        try:
            return await self.read_functions[function](
                address, count=count, **{self.unit_parameter: unit}
            )
        except (ModbusIOException, TimeoutError):
            # A silent unit can make PyModbus close the socket. The next
            # request will reconnect and can still use the other unit or FC.
            return None
        except ModbusException:
            if not self.client.connected:
                raise
            return None
        finally:
            # The gateway shares these requests with other TopTronic E traffic.
            await asyncio.sleep(0.1 * count)

    async def _read_block(self, points: list[Datapoint]) -> dict[str, int | float | str]:
        """Read SOL 80 on its documented unit and, when confirmed, via unit 65."""
        if (
            points[0].module != "SOL" or points[0].unit != SOL_REFERENCE_UNIT
            or self.installation.get(CONF_UNIT_IDS, {}).get("SOL")
        ):
            return await self._read_at_unit(points)

        alternate = [point for point in points if point.key in self.solar_alternate_keys]
        readings = await self._read_at_unit(alternate, SOL_ALTERNATE_UNIT)
        direct = await self._read_at_unit([point for point in points if point.key not in readings])
        self.solar_alternate_keys.difference_update(direct)
        readings.update(direct)

        # A known response for the same catalog register proves the alternate route
        # on this gateway. Never apply the route to another catalog unit.
        eligible = [
            point for point in points if point.key not in readings and point not in alternate
            and (_SOL_REFERENCE in self.solar_alternate_keys or point.key == _SOL_REFERENCE)
        ]
        fallback = await self._read_at_unit(eligible, SOL_ALTERNATE_UNIT)
        self.solar_alternate_keys.update(fallback)
        return {**readings, **fallback}

    async def _read_at_unit(
        self, points: list[Datapoint], wire_unit: int | None = None
    ) -> dict[str, int | float | str]:
        """Read each point with its working function, retrying missing values in Auto mode."""
        readings = {}
        for order, group in groupby(points, key=lambda point: self._read_order(point.key)):
            pending = list(group)
            for function in order:
                for block in blocks(pending):
                    values = await self._read_block_with_function(function, block, wire_unit)
                    if self.read_mode == READ_AUTO:
                        self.preferred_functions.update(dict.fromkeys(values, function))
                    readings.update(values)
                pending = [point for point in pending if point.key not in readings]
                if not pending:
                    break
        return readings

    async def _read_block_with_function(
        self, function: str, points: list[Datapoint], wire_unit: int | None = None
    ) -> dict[str, int | float | str]:
        first, last = points[0], points[-1]
        count = last.address + last.words - first.address
        async with self.request_lock:
            await self._ensure_connection()
            response = await self._read_words(
                function, first.address, count, first.wire_unit if wire_unit is None else wire_unit
            )

        registers = getattr(response, "registers", None)
        if registers is not None and len(registers) == count and not response.isError():
            return {
                point.key: point.decode(registers[point.address - first.address:point.address - first.address + point.words])
                for point in points
            }
        if len(points) > 1 and getattr(response, "exception_code", None) in (2, 3):
            middle = len(points) // 2
            left = await self._read_block_with_function(function, points[:middle], wire_unit)
            right = await self._read_block_with_function(function, points[middle:], wire_unit)
            return {**left, **right}
        return {}

    async def async_write_value(self, key: str, value: str | float) -> None:
        """Send an explicit user write and read back the resulting register value."""
        point = self.points[key]
        try:
            raw = point.choices[value] if isinstance(value, str) else point.number_code(value)
        except (ValueError, KeyError, ArithmeticError) as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_write_value",
            ) from err
        word = raw & 0xFFFF
        async with self.request_lock:
            if key not in self.found or key not in (self.data or {}):
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_unavailable")
            wire_unit = SOL_ALTERNATE_UNIT if key in self.solar_alternate_keys else point.wire_unit
            try:
                await self._ensure_connection()
                response = await self.client.write_register(
                    point.address, word, **{self.unit_parameter: wire_unit}
                )
            except (UpdateFailed, ModbusException, OSError) as err:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed") from err
            if response.isError():
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="write_rejected",
                    translation_placeholders={"response": str(response)},
                )

            actual = None
            try:
                for function in self._read_order(key):
                    response = await self._read_words(function, point.address, 1, wire_unit)
                    registers = getattr(response, "registers", None)
                    if registers is not None and len(registers) == 1 and not response.isError():
                        actual = point.decode(registers)
                        if self.read_mode == READ_AUTO:
                            self.preferred_functions[key] = function
                        break
            except (ModbusException, OSError):
                _LOGGER.debug("Could not read back a written Hoval datapoint %s", key, exc_info=True)
            self.write_sequence += 1
            self.last_writes[key] = (self.write_sequence, actual)
            self.data = dict(self.data or {})
            if actual is None:
                self.data.pop(key, None)
            else:
                self.data[key] = actual
            self.async_update_listeners()

        if actual != point.decode([word]):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_unconfirmed")

    def _keep_concurrent_writes(self, readings: dict[str, int | float | str], sequence: int) -> None:
        """Prevent an older pending read from replacing a newer write result."""
        for key, (write_sequence, value) in self.last_writes.items():
            if write_sequence > sequence:
                if value is None:
                    readings.pop(key, None)
                else:
                    readings[key] = value

    async def async_discover(self) -> None:
        """Probe the catalog in the background without blocking integration setup."""
        if self.scan_stop.is_set():
            await self._async_finish_cancelled_scan()
            return
        _LOGGER.info("Starting Hoval discovery with %s catalog entries", len(self.points))
        self.scan_status = "scanning"
        self._notify_scan_listeners()
        await self.store.async_save(self._discovery_cache())
        for index, block in enumerate(self.scan_plan, start=1):
            if self.scan_stop.is_set():
                break
            if index <= self.scan_cursor:
                continue
            # Keep the workbook plan stable so changes to a datapoint do not rewind
            # discovery. Manually managed points are already polled by the coordinator.
            eligible = [
                point for point in block if point.key in self.points and point.key not in self.managed_keys
            ]
            if not eligible:
                self.scan_cursor = index
                continue
            if self.scan_unit != block[0].unit:
                self.scan_unit = block[0].unit
                self._notify_scan_listeners()
            while not self.scan_stop.is_set():
                try:
                    sequence = self.write_sequence
                    values = {}
                    for remaining in blocks(eligible):
                        values.update(await self._read_block(remaining))
                    break
                except (UpdateFailed, ModbusException, OSError):
                    if not self.scan_stop.is_set():
                        self.scan_status = "waiting_for_gateway"
                        self._notify_scan_listeners()
                        try:
                            await asyncio.wait_for(self.scan_stop.wait(), timeout=30)
                        except TimeoutError:
                            pass
            else:
                break
            if values:
                self.found.update(values)
                if self.last_update_success:
                    snapshot = {**(self.data or {}), **values}
                else:
                    snapshot = values.copy()
                self._keep_concurrent_writes(snapshot, sequence)
                if self.last_update_success:
                    self.data = snapshot
                    self.async_update_listeners()
                else:
                    # A successful scan read restores availability after a failed poll.
                    self.async_set_updated_data(snapshot)
            self.scan_cursor = index
            if self.scan_stop.is_set():
                break
            self.scan_status = "scanning"
            self._notify_scan_listeners()
            if index % 100 == 0:
                await self.store.async_save(self._discovery_cache())
        if self.scan_stop.is_set():
            await self._async_finish_cancelled_scan()
            return
        self.scan_complete = True
        self.scan_status = "complete"
        self.scan_unit = None
        await self.store.async_save(self._discovery_cache())
        self._notify_scan_listeners()
        _LOGGER.info("Hoval discovery finished with %s responding data points", len(self.found))

    async def _async_update_data(self) -> dict[str, int | float | str]:
        """Refresh only points that have already responded."""
        known = set(self.found)
        sequence = self.write_sequence
        readings = {}
        try:
            for block in blocks(self.points[key] for key in known):
                readings.update(await self._read_block(block))
        except (UpdateFailed, OSError, ModbusException) as err:
            if not readings:
                raise UpdateFailed(f"Hoval Modbus TCP connection failed: {err}") from err
            _LOGGER.debug("Hoval polling stopped after reading %s datapoints: %s", len(readings), err)
        readings.update({key: value for key, value in (self.data or {}).items() if key not in known})
        self._keep_concurrent_writes(readings, sequence)
        return readings
