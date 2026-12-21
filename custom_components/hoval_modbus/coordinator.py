"""Discover readable Hoval points and poll them over a shared Modbus TCP connection."""

import asyncio
from datetime import timedelta
from inspect import signature
from itertools import groupby
import logging
from pathlib import Path
from zipfile import BadZipFile

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from openpyxl.utils.exceptions import InvalidFileException
from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException

from .catalog import Datapoint, blocks, filter_catalog, load_catalog
from .const import (
    CATALOG_FILENAME,
    CONF_EXTRA_MODULES,
    CONF_HEATING_CIRCUITS,
    CONF_REGISTER_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR,
    DOMAIN,
    EXTRA_MODULES,
    HEATING_CIRCUITS_AUTO,
    READ_AUTO,
    READ_HOLDING,
    READ_HOLDING_ONLY,
    READ_INPUT,
)

_LOGGER = logging.getLogger(__name__)


class HovalCoordinator(DataUpdateCoordinator[dict[str, int | float | str]]):
    """Provide discovered values to Home Assistant sensor entities."""

    def __init__(self, hass, entry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=entry.title,
            update_interval=timedelta(seconds=entry.data[CONF_SCAN_INTERVAL]),
        )
        self.points = {}
        self.installation = {**entry.data, **entry.options}
        self.found = set()
        self.data = {}
        self.scan_scope: dict = {}
        self.scan_cursor = 0
        self.scan_complete = False
        self.scan_task: asyncio.Task | None = None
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

    async def async_load_catalog(self) -> None:
        """Load the catalog in a worker and restore previously responding points."""
        path = Path(self.hass.config.path(CATALOG_FILENAME))
        try:
            workbook = await self.hass.async_add_executor_job(path.stat)
            catalog = await self.hass.async_add_executor_job(
                load_catalog, path, self.hass.config.language
            )
        except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException) as err:
            raise UpdateFailed(f"Cannot load {CATALOG_FILENAME}: {err}") from err
        self.points = filter_catalog(catalog, self.installation)
        cache = await self.store.async_load() or {}
        self.found = self.points.keys() & set(cache.get("found", []))
        self.scan_scope = {
            "heating_circuits": self.installation.get(
                CONF_HEATING_CIRCUITS, HEATING_CIRCUITS_AUTO
            ),
            "solar": self.installation.get(CONF_SOLAR, True),
            "modules": sorted(self.installation.get(CONF_EXTRA_MODULES, EXTRA_MODULES)),
            "workbook_mtime": workbook.st_mtime_ns,
            "workbook_size": workbook.st_size,
            "read_mode": self.read_mode,
        }
        if self.read_mode == READ_AUTO:
            self.preferred_functions = {
                key: function
                for key, function in cache.get("read_functions", {}).items()
                if key in self.found and function in self.read_functions
            }
        if cache.get("scan_scope") == self.scan_scope:
            self.scan_cursor = cache.get("scan_cursor", 0)
            self.scan_complete = cache.get("scan_complete", False)
        elif "scan_scope" not in cache and "found" in cache:
            # Earlier versions did not distinguish checkpoints from the end of a scan.
            # Keep their known results and let the user request a fresh scan.
            self.scan_complete = True
            await self.store.async_save(self._discovery_cache())

    def _discovery_cache(self) -> dict:
        return {
            "found": sorted(self.found),
            "read_functions": self.preferred_functions.copy(),
            "scan_scope": self.scan_scope,
            "scan_cursor": self.scan_cursor,
            "scan_complete": self.scan_complete,
        }

    def async_start_scan(self, *, force: bool = False) -> None:
        """Start or resume discovery, with at most one scan per gateway."""
        if self.scan_task is not None and not self.scan_task.done():
            return
        if force:
            self.scan_cursor = 0
            self.scan_complete = False
        if not self.scan_complete:
            self.scan_task = self.config_entry.async_create_background_task(
                self.hass, self.async_discover(), "Hoval register discovery"
            )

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
        except ModbusException:
            if not self.client.connected:
                raise
            return None
        finally:
            # The gateway shares these requests with other TopTronic E traffic.
            await asyncio.sleep(0.1 * count)

    async def _read_block(self, points: list[Datapoint]) -> dict[str, int | float | str]:
        """Read a block, retrying missing datapoints with the other function in auto mode."""
        readings = {}
        for order, group in groupby(points, key=lambda point: self._read_order(point.key)):
            pending = list(group)
            for function in order:
                for block in blocks(pending):
                    values = await self._read_block_with_function(function, block)
                    if self.read_mode == READ_AUTO:
                        self.preferred_functions.update(dict.fromkeys(values, function))
                    readings.update(values)
                pending = [point for point in pending if point.key not in readings]
                if not pending:
                    break
        return readings

    async def _read_block_with_function(
        self, function: str, points: list[Datapoint]
    ) -> dict[str, int | float | str]:
        first, last = points[0], points[-1]
        count = last.address + last.words - first.address
        async with self.request_lock:
            await self._ensure_connection()
            response = await self._read_words(function, first.address, count, first.wire_unit)

        registers = getattr(response, "registers", None)
        if registers is not None and len(registers) == count and not response.isError():
            return {
                point.key: point.decode(registers[point.address - first.address:point.address - first.address + point.words])
                for point in points
            }
        if len(points) > 1 and getattr(response, "exception_code", None) in (2, 3):
            middle = len(points) // 2
            left = await self._read_block_with_function(function, points[:middle])
            right = await self._read_block_with_function(function, points[middle:])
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
            try:
                await self._ensure_connection()
                response = await self.client.write_register(
                    point.address, word, **{self.unit_parameter: point.wire_unit}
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
                    response = await self._read_words(function, point.address, 1, point.wire_unit)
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
        _LOGGER.info("Starting Hoval discovery with %s catalog entries", len(self.points))
        await self.store.async_save(self._discovery_cache())
        for index, block in enumerate(blocks(self.points.values()), start=1):
            if index <= self.scan_cursor:
                continue
            while True:
                try:
                    sequence = self.write_sequence
                    values = await self._read_block(block)
                    break
                except (UpdateFailed, ModbusException, OSError):
                    await asyncio.sleep(30)
            if values:
                self.found.update(values)
                snapshot = {**(self.data or {}), **values}
                self._keep_concurrent_writes(snapshot, sequence)
                self.data = snapshot
                self.async_update_listeners()
            self.scan_cursor = index
            if index % 100 == 0:
                await self.store.async_save(self._discovery_cache())
        self.scan_complete = True
        await self.store.async_save(self._discovery_cache())
        _LOGGER.info("Hoval discovery finished with %s responding data points", len(self.found))

    async def _async_update_data(self) -> dict[str, int | float | str]:
        """Refresh only points that have already responded."""
        known = set(self.found)
        sequence = self.write_sequence
        readings = {}
        try:
            for block in blocks(self.points[key] for key in known):
                readings.update(await self._read_block(block))
        except (OSError, ModbusException) as err:
            raise UpdateFailed(f"Hoval Modbus TCP connection failed: {err}") from err
        readings.update({key: value for key, value in (self.data or {}).items() if key not in known})
        self._keep_concurrent_writes(readings, sequence)
        return readings
