"""Discover readable Hoval points and poll them over a shared Modbus TCP connection."""

import asyncio
from datetime import timedelta
from inspect import signature
import logging
from pathlib import Path
from zipfile import BadZipFile

from homeassistant.const import CONF_HOST, CONF_PORT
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

    async def _read_block(self, points: list[Datapoint]) -> dict[str, int | float | str]:
        first, last = points[0], points[-1]
        count = last.address + last.words - first.address
        async with self.request_lock:
            if not self.client.connected and not await self.client.connect():
                raise UpdateFailed("The Hoval Modbus TCP gateway is unavailable")
            try:
                response = await self.read_registers(
                    first.address, count=count, **{self.unit_parameter: first.wire_unit}
                )
            except ModbusException:
                if not self.client.connected:
                    raise
                return {}
            finally:
                # The gateway shares these requests with other TopTronic E traffic.
                await asyncio.sleep(0.1 * count)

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

    async def async_discover(self) -> None:
        """Probe the catalog in the background without blocking integration setup."""
        _LOGGER.info("Starting Hoval discovery with %s catalog entries", len(self.points))
        for index, block in enumerate(blocks(self.points.values()), start=1):
            while True:
                try:
                    values = await self._read_block(block)
                    break
                except (UpdateFailed, ModbusException, OSError):
                    await asyncio.sleep(30)
            if values:
                self.found.update(values)
                self.data = {**(self.data or {}), **values}
                self.async_update_listeners()
            if index % 100 == 0:
                await self.store.async_save({"found": sorted(self.found)})
        await self.store.async_save({"found": sorted(self.found)})
        _LOGGER.info("Hoval discovery finished with %s responding data points", len(self.found))

    async def _async_update_data(self) -> dict[str, int | float | str]:
        """Refresh only points that have already responded."""
        known = set(self.found)
        readings = {}
        try:
            for block in blocks(self.points[key] for key in known):
                readings.update(await self._read_block(block))
        except (OSError, ModbusException) as err:
            raise UpdateFailed(f"Hoval Modbus TCP connection failed: {err}") from err
        readings.update({key: value for key, value in (self.data or {}).items() if key not in known})
        return readings
