"""Read the Hoval workbook and turn Modbus rows into sensor definitions."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import groupby
from pathlib import Path

from openpyxl import load_workbook

from .const import DIRECT_UNIT_ID, MAX_BLOCK_WORDS

_TYPE_BITS = {"U8": 8, "S8": 8, "S16": 16, "U16": 16, "U32": 32, "S32": 32, "S64": 64, "LIST": 16}
_REQUIRED = {"Register Address", "UnitId", "UnitName", "DatapointName", "TypeName", "Decimal"}
_IDENTITY = ("FunctionGroup", "FunctionNumber", "DatapointId", "TypeName")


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

    @property
    def key(self) -> str:
        return f"{self.unit}:{self.address}"

    @property
    def wire_unit(self) -> int:
        return self.unit if self.unit <= 255 else DIRECT_UNIT_ID

    @property
    def words(self) -> int:
        return max(1, _TYPE_BITS[self.datatype] // 16)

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
        worksheet = workbook[requested if requested in workbook.sheetnames else "English"]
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
    finally:
        workbook.close()

    def cell(row, header, default=None):
        return row[columns[header]] if header in columns else default

    points = {}
    consumed = set()
    for (unit, address), row in sorted(indexed.items()):
        datatype = cell(row, "TypeName")
        if (unit, address) in consumed or datatype not in _TYPE_BITS:
            continue
        name = str(cell(row, "DatapointName") or "").strip()
        if not name:
            continue
        qualifier = str(cell(row, "Function name") or "").strip()
        if qualifier and qualifier.casefold() not in name.casefold():
            name = f"{qualifier} · {name}"
        decimals = cell(row, "Decimal")
        labels = (
            tuple(str(cell(row, f"Text {index}") or "").strip() for index in range(32))
            if datatype == "LIST" else ()
        )
        point = Datapoint(
            unit, address, str(cell(row, "UnitName")), name, datatype,
            decimals if type(decimals) is int and 0 <= decimals <= 9 else 0,
            str(cell(row, "unit") or "").strip(), labels,
        )
        siblings = [(unit, address + offset) for offset in range(1, point.words)]
        identity = tuple(cell(row, column) for column in _IDENTITY)
        if any(
            key not in indexed or tuple(cell(indexed[key], column) for column in _IDENTITY) != identity
            for key in siblings
        ):
            continue
        consumed.update(siblings)
        if point.words > 1:
            point = replace(point, name=point.name.rsplit("_", 1)[0])
        elif str(cell(row, "Writable")).strip().casefold() == "yes":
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
                minimum = -(-max(minimum, lowest) // step) * step
                maximum = (min(maximum, highest) // step) * step
                if minimum <= maximum:
                    point = replace(point, write_range=(minimum, maximum, step))
        points[point.key] = point

    # This additional pair was observed on a gateway with a SOL unit ID of 65.
    if "80:1291" in points:
        points.setdefault("65:1291", replace(
            points["80:1291"], unit=65, write_range=None, write_mask=0,
        ))
    if not points:
        raise ValueError("The Hoval workbook contains no compatible data points")
    return points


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
