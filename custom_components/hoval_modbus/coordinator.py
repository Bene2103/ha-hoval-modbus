"""Discover readable Hoval points and poll them over a shared Modbus TCP connection."""

import asyncio
from datetime import timedelta
from inspect import signature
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

from .catalog import Datapoint, blocks, load_catalog
from .const import CATALOG_FILENAME, CONF_REGISTER_TYPE, CONF_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class HovalCoordinator(DataUpdateCoordinator[dict[str, int | float | str]]):
    """Provide discovered values to Home Assistant sensor entities."""

    def __init__(self, hass, entry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=entry.title,
            update_interval=timedelta(seconds=entry.data[CONF_SCAN_INTERVAL]),
        )
        self.points = {}
        self.found = set()
        self.data = {}
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.client = AsyncModbusTcpClient(
            entry.data[CONF_HOST], port=entry.data[CONF_PORT], timeout=2, retries=0,
        )
        self.read_registers = (
            self.client.read_input_registers
            if entry.data[CONF_REGISTER_TYPE] == "input"
            else self.client.read_holding_registers
        )
        self.unit_parameter = (
            "device_id" if "device_id" in signature(self.read_registers).parameters else "slave"
        )
        self.request_lock = asyncio.Lock()
        self.write_sequence = 0
        self.last_writes: dict[str, tuple[int, int | float | str | None]] = {}

    async def async_load_catalog(self) -> None:
        """Load the catalog in a worker and restore previously responding points."""
        path = Path(self.hass.config.path(CATALOG_FILENAME))
        try:
            self.points = await self.hass.async_add_executor_job(
                load_catalog, path, self.hass.config.language
            )
        except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException) as err:
            raise UpdateFailed(f"Cannot load {CATALOG_FILENAME}: {err}") from err
        cache = await self.store.async_load() or {}
        self.found = self.points.keys() & set(cache.get("found", []))

    async def _ensure_connection(self) -> None:
        if not self.client.connected and not await self.client.connect():
            raise UpdateFailed("The Hoval Modbus TCP gateway is unavailable")

    async def _read_words(self, address: int, count: int, unit: int):
        """Read registers while the caller owns the connection lock."""
        try:
            return await self.read_registers(address, count=count, **{self.unit_parameter: unit})
        finally:
            # The gateway shares these requests with other TopTronic E traffic.
            await asyncio.sleep(0.1 * count)

    async def _read_block(self, points: list[Datapoint]) -> dict[str, int | float | str]:
        first, last = points[0], points[-1]
        count = last.address + last.words - first.address
        async with self.request_lock:
            await self._ensure_connection()
            try:
                response = await self._read_words(first.address, count, first.wire_unit)
            except ModbusException:
                if not self.client.connected:
                    raise
                return {}

        registers = getattr(response, "registers", None)
        if not response.isError() and registers is not None and len(registers) == count:
            return {
                point.key: point.decode(registers[point.address - first.address:point.address - first.address + point.words])
                for point in points
            }
        if len(points) > 1 and getattr(response, "exception_code", None) in (2, 3):
            middle = len(points) // 2
            left = await self._read_block(points[:middle])
            right = await self._read_block(points[middle:])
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
                response = await self._read_words(point.address, 1, point.wire_unit)
                registers = getattr(response, "registers", None)
                if not response.isError() and registers is not None and len(registers) == 1:
                    actual = point.decode(registers)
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
        for index, block in enumerate(blocks(self.points.values()), start=1):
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
            if index % 100 == 0:
                await self.store.async_save({"found": sorted(self.found)})
        await self.store.async_save({"found": sorted(self.found)})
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
