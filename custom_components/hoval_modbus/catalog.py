"""Read the Hoval workbook and turn Modbus rows into sensor definitions."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from itertools import groupby
import logging
from pathlib import Path
import re

from openpyxl import load_workbook

from .const import (
    COMPONENT_COUNTS,
    CONF_DATAPOINT_OVERRIDES,
    CONF_EXCLUDED_DATAPOINTS,
    CONF_EXTRA_MODULES,
    CONF_HEATING_CIRCUITS,
    CONF_SOLAR,
    CONF_SOLAR_COLLECTORS,
    CONF_UNIT_IDS,
    COUNT_AUTO,
    DIRECT_UNIT_ID,
    EXTRA_MODULES,
    MAX_BLOCK_WORDS,
    SOL_ALTERNATE_UNIT,
    SOL_REFERENCE_ADDRESS,
    SOL_REFERENCE_UNIT,
)

_TYPE_BITS = {"U8": 8, "S8": 8, "S16": 16, "U16": 16, "U32": 32, "S32": 32, "S64": 64, "LIST": 16}
NUMERIC_DATATYPES = tuple(datatype for datatype in _TYPE_BITS if datatype != "LIST")
DATAPOINT_METADATA_FIELDS = ("device_class", "state_class", "icon", "display_precision")
NO_CLASS = "none"
_REQUIRED = {"Register Address", "UnitId", "UnitName", "DatapointName", "TypeName", "Decimal"}
_IDENTITY = ("FunctionGroup", "FunctionNumber", "DatapointId", "TypeName")
_LOGGER = logging.getLogger(__name__)
_COMPONENT_BY_GROUP = {
    (module, group): (key, first, maximum)
    for key, (group, first, maximum, modules) in COMPONENT_COUNTS.items()
    for module in modules
}
_GENERAL_DIAGNOSTICS = {1099, *range(21120, 21128), *range(29042, 29047)}
_DIAGNOSTIC_LIMIT_BY_MODULE = {"WEZ": CONF_HEATING_CIRCUITS, "SOL": CONF_SOLAR_COLLECTORS}
_ROOM_POINTS_WITHOUT_LIMITS = {("WEZ", 1), ("HKW", 1), ("FW", 1001)}
_OUTPUT_LABEL = re.compile(r"ausgang|\boutput\b|\bsortie\b|\buscita\b", re.IGNORECASE)
_OUTPUT_OFF = re.compile(r"(?<!\w)(?<!\d[.,])0\s*=\s*(?:aus|off)\b", re.IGNORECASE)
_OUTPUT_ON = re.compile(r"(?<!\w)(?<!\d[.,])1\s*=\s*(?:an|ein|on)\b", re.IGNORECASE)
_HEATING_CURVE_POINTS = {
    3001: "warm_flow",
    3011: "warm_out",
    3012: "cold_out",
    3013: "cold_flow",
    3021: "limit",
    2: "actual",
    1002: "target",
}
_DASHBOARD_POINTS = {
    ("WEZ", 0, 0): "outdoor",
    ("WEZ", 2, 4): "hot_water",
    ("HKW", 2, 4): "hot_water",
    ("WEZ", 2, 1004): "hot_water_target",
    ("HKW", 2, 1004): "hot_water_target",
    ("WEZ", 1, 1): "room",
    ("HKW", 1, 1): "room",
    ("FW", 1, 1): "room",
    ("WEZ", 1, 2): "flow",
    ("HKW", 1, 2): "flow",
    ("FW", 1, 2): "flow",
    ("WEZ", 1, 3): "return",
    ("HKW", 1, 3): "return",
    ("FW", 1, 3): "return",
    ("WEZ", 1, 1002): "flow_target",
    ("HKW", 1, 1002): "flow_target",
    ("FW", 1, 1002): "flow_target",
    ("WEZ", 60, 17): "generator",
    ("WEZ", 60, 34): "status",
    ("WEZ", 10, 1007): "target",
    ("WEZ", 10, 9075): "operation",
    ("WEZ", 10, 23002): "electric_power",
    ("WEZ", 10, 20052): "modulation",
    ("WEZ", 10, 8): "generator_return",
    ("PS", 21, 15): "buffer",
    ("PS", 21, 1015): "buffer_target",
    ("SOL", 22, 14): "collector",
    ("SOL", 22, 2030): "solar_power",
    ("SOL", 23, 16): "solar_storage",
}


def _decimal_places(value: object) -> int | None:
    """Read the exponent from numeric and text-formatted Excel cells."""
    text = "" if value is None else str(value).strip()
    if not text:
        return 0
    try:
        places = Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None
    if places.is_finite() and 0 <= places <= 9 and places == places.to_integral_value():
        return int(places)
    return None


@dataclass(frozen=True)
class Datapoint:
    """One logical value, possibly spread over several Modbus registers."""

    unit: int
    address: int
    module: str
    name: str
    datatype: str
    decimals: int
    uom: str
    labels: tuple[str, ...] = ()
    write_range: tuple[int, int, int] | None = None
    write_mask: int = 0
    function_group: int | None = None
    function_number: int | None = None
    point_id: int | None = None
    uses_datatype_write_limits: bool = False
    switch_output: bool = False
    device_class: str | None = None
    state_class: str | None = None
    icon: str | None = None
    display_precision: int | None = None

    @property
    def sensor_device_class(self) -> str | None:
        if self.datatype == "LIST" or self.device_class == NO_CLASS:
            return None
        return self.device_class or ("temperature" if self.uom == "°C" else None)

    @property
    def key(self) -> str:
        return f"{self.unit}:{self.address}"

    @property
    def wire_unit(self) -> int:
        return self.unit if self.unit <= 255 else DIRECT_UNIT_ID

    @property
    def words(self) -> int:
        return max(1, _TYPE_BITS[self.datatype] // 16)

    @property
    def writable(self) -> bool:
        """Return whether the catalog supplies a supported write control."""
        return self.write_range is not None or bool(self.write_mask)

    @property
    def heating_circuit(self) -> int | None:
        if self.module in ("WEZ", "HKW", "FW") and self.function_group == 1:
            if self.function_number is not None and 0 <= self.function_number < 5:
                return self.function_number + 1
        return None

    @property
    def dashboard_metric(self) -> str | None:
        if self.module == "WEZ" and self.function_group == 10 and self.function_number != 1:
            return None
        if (self.module, self.function_group) in (("WEZ", 2), ("HKW", 2), ("PS", 21), ("SOL", 22), ("SOL", 23)):
            if self.function_number != 0:
                return None
        return _DASHBOARD_POINTS.get((self.module, self.function_group, self.point_id))

    @property
    def status_kind(self) -> str | None:
        """Recognize the raw status registers by their workbook identity."""
        if self.datatype != "U8" or self.decimals != 0:
            return None
        if (self.module, self.function_group, self.function_number, self.point_id) == ("WEZ", 60, 254, 33):
            return "heat_generator_status"
        if (
            self.module in ("WEZ", "HKW", "FW")
            and self.function_number is not None and 0 <= self.function_number < 5
        ):
            if (self.function_group, self.point_id) == (1, 2051):
                return "heating_circuit_status"
            if (self.function_group, self.point_id) == (2, 2052):
                return "hot_water_status"
        return None

    @property
    def heating_curve_metric(self) -> str | None:
        """Identify curve settings and temperature readings by Hoval datapoint IDs."""
        if self.uom != "°C" or self.module not in ("WEZ", "HKW", "FW"):
            return None
        if self.function_group == 0 and self.function_number == 0 and self.point_id == 0:
            return "outdoor"
        if self.heating_circuit is not None:
            return _HEATING_CURVE_POINTS.get(self.point_id)
        return None

    def list_label(self, code: int) -> str:
        if code >= len(self.labels) or not self.labels[code]:
            return str(code)
        label = self.labels[code]
        if self.labels.count(label) > 1 or label.isdecimal():
            return f"{label} ({code})"
        return label

    @property
    def choices(self) -> dict[str, int]:
        return {
            self.list_label(code): code for code in range(32) if self.write_mask & (1 << code)
        }

    def number_code(self, value: float) -> int:
        """Validate a displayed value against the workbook's raw limits and step."""
        if self.write_range is None:
            raise ValueError("This datapoint has no writable range")
        minimum, maximum, step = self.write_range
        raw = Decimal(str(value)).scaleb(self.decimals)
        if not raw.is_finite():
            raise ValueError("The value is outside the permitted range or step")
        integer = raw.to_integral_value()
        if abs(raw - integer) > Decimal("0.000001") or not minimum <= integer <= maximum or integer % step:
            raise ValueError("The value is outside the permitted range or step")
        return int(integer)

    def decode(self, registers: list[int]) -> float | int | str:
        bits = _TYPE_BITS[self.datatype]
        raw = 0
        for word in registers:
            raw = (raw << 16) | word
        raw &= (1 << bits) - 1
        if self.datatype.startswith("S") and raw & (1 << (bits - 1)):
            raw -= 1 << bits
        if self.datatype == "LIST" and 0 <= raw < len(self.labels) and self.labels[raw]:
            return self.list_label(raw) if self.write_mask else self.labels[raw]
        return raw / 10**self.decimals if self.decimals else raw


def load_catalog(path: Path, language: str) -> dict[str, Datapoint]:
    """Load one language from a local copy of the manufacturer workbook."""
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        requested = "Deutsch" if language.startswith("de") else "English"
        sheet_name = requested if requested in workbook.sheetnames else "English"
        worksheet = workbook[sheet_name]
        rows = worksheet.iter_rows(max_col=50, values_only=True)
        headers = next(rows, ())
        columns = {str(value).strip(): index for index, value in enumerate(headers) if value}
        if not _REQUIRED <= columns.keys():
            raise ValueError("The Hoval workbook is missing required columns")
        indexed = {}
        for cells in rows:
            address = cells[columns["Register Address"]]
            unit = cells[columns["UnitId"]]
            if type(address) is int and type(unit) is int and 0 <= address <= 65535 and unit > 0:
                indexed[(unit, address)] = cells

        # Some workbook translations omit a name or the output's on/off comment.
        # Keep the selected sheet's address, datatype and write limits authoritative.
        supplemental = {}
        if sheet_name != "Deutsch" and "Deutsch" in workbook.sheetnames:
            name_col = columns["DatapointName"]
            comment_col = columns.get("Commentary")
            bounds = [columns.get(header) for header in ("Min. value", "Max. value", "Steps")]
            missing = {
                key for key, row in indexed.items()
                if not str(row[name_col] or "").strip() or (
                    comment_col is not None and not str(row[comment_col] or "").strip()
                    and all(index is not None for index in bounds)
                    and tuple(row[index] for index in bounds) == (0, 1, 1)
                )
            }
            if missing:
                localized = workbook["Deutsch"].iter_rows(max_col=50, values_only=True)
                fields = {str(value).strip(): index for index, value in enumerate(next(localized, ())) if value}
                if {"UnitId", "Register Address", "UnitName", *_IDENTITY} <= fields.keys():
                    for row in localized:
                        key = (row[fields["UnitId"]], row[fields["Register Address"]])
                        if key not in missing:
                            continue
                        original = indexed[key]
                        if all(
                            column in columns and row[fields[column]] == original[columns[column]]
                            for column in ("UnitName", *_IDENTITY)
                        ):
                            supplemental[key] = {
                                field: row[fields[field]] for field in ("DatapointName", "Function name", "Commentary")
                                if field in fields
                            }
    finally:
        workbook.close()

    def cell(row, header, default=None):
        return row[columns[header]] if header in columns else default

    points = {}
    consumed = set()
    invalid_decimals = 0
    for (unit, address), row in sorted(indexed.items()):
        datatype = cell(row, "TypeName")
        if (unit, address) in consumed or datatype not in _TYPE_BITS:
            continue
        translated = supplemental.get((unit, address), {})
        writable = str(cell(row, "Writable")).strip().casefold() == "yes"
        name = str(cell(row, "DatapointName") or "").strip()
        qualifier = str(cell(row, "Function name") or "").strip()
        if not name and translated.get("DatapointName"):
            name = str(translated["DatapointName"]).strip()
            qualifier = qualifier or str(translated.get("Function name") or "").strip()
        if not name and not writable:
            continue
        if not name:
            name = f"{cell(row, 'UnitName')} · {address}"
        if qualifier and qualifier.casefold() not in name.casefold():
            name = f"{qualifier} · {name}"
        decimals = _decimal_places(cell(row, "Decimal"))
        if decimals is None:
            invalid_decimals += 1
            continue
        identity = tuple(cell(row, column) for column in _IDENTITY)
        module = str(cell(row, "UnitName"))
        unit_of_measurement = str(cell(row, "unit") or "").strip()
        # The WEZ flow setpoint is reported in tenths despite a zero exponent
        # in workbook V2-11-11 (unit 1, register 18724).
        if (
            decimals == 0
            and module == "WEZ"
            and identity == (10, 1, 1007, "S16")
            and unit_of_measurement == "°C"
        ):
            decimals = 1
        labels = (
            tuple(str(cell(row, f"Text {index}") or "").strip() for index in range(32))
            if datatype == "LIST" else ()
        )
        point = Datapoint(
            unit, address, module, name, datatype, decimals, unit_of_measurement, labels,
            function_group=cell(row, "FunctionGroup"),
            function_number=cell(row, "FunctionNumber"),
            point_id=cell(row, "DatapointId"),
        )
        siblings = [(unit, address + offset) for offset in range(1, point.words)]
        if any(
            key not in indexed or tuple(cell(indexed[key], column) for column in _IDENTITY) != identity
            for key in siblings
        ):
            continue
        consumed.update(siblings)
        if point.words > 1:
            point = replace(point, name=point.name.rsplit("_", 1)[0])
        elif writable:
            minimum, maximum, step = (
                cell(row, "Min. value"), cell(row, "Max. value"), cell(row, "Steps"),
            )
            if datatype == "LIST":
                # Hoval stores the valid LIST codes as a bit mask in the minimum column.
                try:
                    mask = int(minimum, 0) if isinstance(minimum, str) else minimum
                except ValueError:
                    mask = None
                if type(mask) is int and 0 < mask <= 0xFFFFFFFF:
                    point = replace(point, write_mask=mask)
            elif all(type(value) is int for value in (minimum, maximum, step)) and step > 0:
                bits = _TYPE_BITS[datatype]
                signed = datatype.startswith("S")
                lowest = -(1 << (bits - 1)) if signed else 0
                highest = (1 << (bits - signed)) - 1
                # The workbook leaves both bounds at zero for these writable room
                # temperatures. Use the encoding limits until a real range is supplied.
                use_datatype_limits = (
                    minimum == maximum == 0
                    and datatype == "S16" and decimals == 1 and unit_of_measurement == "°C"
                    and point.heating_circuit is not None
                    and (point.module, point.point_id) in _ROOM_POINTS_WITHOUT_LIMITS
                )
                if use_datatype_limits:
                    minimum, maximum = lowest, highest
                minimum = -(-max(minimum, lowest) // step) * step
                maximum = (min(maximum, highest) // step) * step
                if minimum <= maximum:
                    commentary = str(cell(row, "Commentary") or "").strip() or str(translated.get("Commentary") or "")
                    switch_output = (
                        decimals == 0
                        and (minimum, maximum, step) == (0, 1, 1)
                        and bool(_OUTPUT_LABEL.search(f"{name} {commentary}"))
                        and bool(_OUTPUT_OFF.search(commentary))
                        and bool(_OUTPUT_ON.search(commentary))
                    )
                    point = replace(
                        point, write_range=(minimum, maximum, step),
                        uses_datatype_write_limits=use_datatype_limits,
                        switch_output=switch_output,
                    )
        points[point.key] = point

    # This additional pair was observed on a gateway with a SOL unit ID of 65.
    reference = f"{SOL_REFERENCE_UNIT}:{SOL_REFERENCE_ADDRESS}"
    if reference in points:
        points.setdefault(f"{SOL_ALTERNATE_UNIT}:{SOL_REFERENCE_ADDRESS}", replace(
            points[reference], unit=SOL_ALTERNATE_UNIT, write_range=None, write_mask=0,
        ))
    if invalid_decimals:
        _LOGGER.warning("Skipped %s Hoval datapoints with invalid Decimal values", invalid_decimals)
    if not points:
        raise ValueError("The Hoval workbook contains no compatible data points")
    return points


def installation_modules(settings: dict) -> set[str]:
    """Return the module groups enabled for discovery."""
    modules = {"WEZ", *settings.get(CONF_EXTRA_MODULES, EXTRA_MODULES)}
    if CONF_SOLAR in settings:
        if settings[CONF_SOLAR]:
            modules.add("SOL")
        else:
            modules.discard("SOL")
    return modules


def component_limits(settings: dict, modules: set[str]) -> dict[str, int]:
    """Return the explicit counts for the selected module groups."""
    return {
        key: int(settings[key])
        for key, (_, _, _, supported) in COMPONENT_COUNTS.items()
        if modules & supported and settings.get(key, COUNT_AUTO) != COUNT_AUTO
    }


def _include_component(point: Datapoint, limits: dict[str, int]) -> bool:
    component = _COMPONENT_BY_GROUP.get((point.module, point.function_group))
    if component and point.function_number is not None:
        key, first, maximum = component
        if first <= point.function_number < first + maximum:
            return point.function_number < first + limits.get(key, maximum)
    return True


def _include_diagnostics(point: Datapoint, limits: dict[str, int]) -> bool:
    count_key = _DIAGNOSTIC_LIMIT_BY_MODULE.get(point.module)
    if count_key is None or limits.get(count_key) != 1:
        return True
    if point.function_group == 0:
        return point.point_id not in _GENERAL_DIAGNOSTICS
    return (point.function_group, point.point_id) != (60, 27)


def filter_catalog(points: dict[str, Datapoint], settings: dict) -> dict[str, Datapoint]:
    """Keep points for the modules and components present in the installation."""
    unit_ids = settings.get(CONF_UNIT_IDS, {})
    has_profile = bool({CONF_EXTRA_MODULES, CONF_HEATING_CIRCUITS, CONF_SOLAR} & settings.keys())
    modules = installation_modules(settings) if has_profile else {point.module for point in points.values()}
    limits = component_limits(settings, modules)
    if not has_profile and not unit_ids and not limits:
        return points
    return {
        key: point for key, point in points.items()
        if point.module in modules
        and (not unit_ids.get(point.module) or point.unit in unit_ids[point.module])
        and _include_component(point, limits)
        and _include_diagnostics(point, limits)
    }


def apply_datapoint_options(
    catalog: dict[str, Datapoint], settings: dict
) -> tuple[dict[str, Datapoint], dict[str, Datapoint]]:
    """Return all configured definitions and the subset enabled for polling."""
    configured = catalog.copy()
    for key, fields in settings.get(CONF_DATAPOINT_OVERRIDES, {}).items():
        original = catalog.get(key)
        if "module" in fields:
            unit, address = map(int, key.split(":"))
            configured[key] = Datapoint(unit=unit, address=address, **fields)
        elif original is not None:
            overrides = {
                field: fields[field]
                for field in ("name", "datatype", "decimals", "uom", *DATAPOINT_METADATA_FIELDS)
                if field in fields
            }
            if overrides.get("datatype", original.datatype) != original.datatype:
                overrides.update(
                    labels=(), write_range=None, write_mask=0,
                    uses_datatype_write_limits=False, switch_output=False,
                )
            configured[key] = replace(original, **overrides)
    excluded = set(settings.get(CONF_EXCLUDED_DATAPOINTS, ()))
    return configured, {key: point for key, point in configured.items() if key not in excluded}


def blocks(points: Iterable[Datapoint]) -> Iterator[list[Datapoint]]:
    """Group contiguous definitions without crossing a module or an address gap."""
    def order(point: Datapoint) -> tuple[int, int, int]:
        priority = {1: 0, 65: 1, 2: 2, 66: 3}
        return priority.get(point.unit, 4), point.unit, point.address

    for _, group in groupby(sorted(points, key=order), key=lambda point: point.unit):
        current = []
        end = -1
        for point in group:
            if current and (point.address != end or point.address + point.words - current[0].address > MAX_BLOCK_WORDS):
                yield current
                current = []
            current.append(point)
            end = point.address + point.words
        if current:
            yield current
