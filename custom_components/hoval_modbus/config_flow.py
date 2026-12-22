"""Configure a Hoval TopTronic E Modbus TCP gateway."""

import csv
from io import StringIO
from pathlib import Path
import re
from zipfile import BadZipFile

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.number.const import DEVICE_CLASS_UNITS as NUMBER_CLASS_UNITS, NumberDeviceClass
from homeassistant.components.sensor.const import (
    DEVICE_CLASS_STATE_CLASSES,
    DEVICE_CLASS_UNITS as SENSOR_CLASS_UNITS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import IconSelector, SelectSelector, TextSelector
from openpyxl.utils.exceptions import InvalidFileException

from .catalog import (
    DATAPOINT_METADATA_FIELDS, NO_CLASS, Datapoint, NUMERIC_DATATYPES, installation_modules, load_catalog,
)
from .const import (
    CATALOG_FILENAME,
    COMPONENT_COUNTS,
    CONF_DATAPOINT_OVERRIDES,
    CONF_EXCLUDED_DATAPOINTS,
    CONF_EXTRA_MODULES,
    CONF_HEATING_CIRCUITS,
    CONF_HOT_WATER_CIRCUITS,
    CONF_MBUS_METERS,
    CONF_REGISTER_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR,
    CONF_SOLAR_COLLECTORS,
    CONF_SOLAR_STORAGE,
    CONF_UNIT_IDS,
    COUNT_AUTO,
    DOMAIN,
    EXTRA_MODULES,
    READ_AUTO,
    READ_HOLDING_ONLY,
    READ_INPUT,
)

_UNIT_ID_FIELDS = {
    module: f"unit_ids_{module.lower()}" for module in ("WEZ", *EXTRA_MODULES)
}
_DATAPOINT_MODULES = ("WEZ", "BM", *EXTRA_MODULES)
_AUTO_CLASS = "auto"
_NUMERIC_SENSOR_CLASSES = {value.value for value in SensorDeviceClass} - {"date", "enum", "timestamp", "uptime"}
_NUMBER_CLASSES = {value.value for value in NumberDeviceClass}
_STATE_CLASSES = [value.value for value in SensorStateClass]
_IMPORT_COLUMNS = ("name", "module", "unit", "address", "datatype", "decimals", "uom")
_ALL_DATAPOINT_GROUPS = "all"
_MODULE_LABELS = {
    "SOL": ("Solar thermal (SOL)", "Solarthermie (SOL)"),
    "FW": ("District heating controller (FW)", "Fernwärmeregler (FW)"),
    "MWA": ("Measuring module (MWA)", "Messmodul (MWA)"),
}
_COUNT_LABELS = {
    CONF_HEATING_CIRCUITS: (("heating circuit", "heating circuits"), ("Heizkreis", "Heizkreise")),
    CONF_SOLAR_COLLECTORS: (("solar collector", "solar collectors"), ("Solarkollektor", "Solarkollektoren")),
    CONF_SOLAR_STORAGE: (("solar storage tank", "solar storage tanks"), ("Solarspeicher", "Solarspeicher")),
    CONF_HOT_WATER_CIRCUITS: (("hot water circuit", "hot water circuits"), ("Warmwasserkreis", "Warmwasserkreise")),
    CONF_MBUS_METERS: (("M-Bus meter", "M-Bus meters"), ("M-Bus-Zähler", "M-Bus-Zähler")),
}


def installation_fields(settings: dict, *, existing: bool, language: str) -> dict:
    """Offer the same module selection in setup and reconfiguration."""
    modules = installation_modules(settings) if existing or settings else {"WEZ", "HKW"}
    german = language.lower().startswith("de")
    return {
        vol.Required(
            CONF_EXTRA_MODULES,
            default=[module for module in EXTRA_MODULES if module in modules],
        ): SelectSelector({
            "translation_key": CONF_EXTRA_MODULES,
            "multiple": True,
            "options": [
                {"value": module, "label": _MODULE_LABELS.get(module, (module, module))[german]}
                for module in EXTRA_MODULES
            ],
        }),
    }


async def async_discovery_schema(hass, settings: dict) -> vol.Schema:
    """Offer component counts and workbook addresses for the selected modules."""
    language = hass.config.language
    catalog = await hass.async_add_executor_job(
        load_catalog, Path(hass.config.path(CATALOG_FILENAME)), language,
    )
    modules = installation_modules(settings)
    addresses = {module: set() for module in modules}
    for point in catalog.values():
        if point.module in addresses:
            addresses[point.module].add(point.unit)
    configured = settings.get(CONF_UNIT_IDS, {})
    german = language.lower().startswith("de")
    counts = {}
    for key, (_, _, maximum, supported) in COMPONENT_COUNTS.items():
        if not modules & supported:
            continue
        english, deutsch = _COUNT_LABELS[key]
        singular, plural = deutsch if german else english
        counts[vol.Required(key, default=settings.get(key, COUNT_AUTO))] = SelectSelector({
            "translation_key": "component_count",
            "mode": "dropdown",
            "options": [
                {"value": COUNT_AUTO, "label": "Automatisch" if german else "Automatic"},
                *[
                    {"value": str(count), "label": f"{count} {singular if count == 1 else plural}"}
                    for count in range(maximum + 1)
                ],
            ],
        })
    unit_ids = {
        vol.Optional(
            field, default=[str(unit) for unit in configured.get(module, ()) if unit in addresses[module]],
        ): SelectSelector({
            "mode": "dropdown",
            "multiple": True,
            "options": [str(unit) for unit in sorted(addresses[module])],
        })
        for module, field in _UNIT_ID_FIELDS.items() if addresses.get(module)
    }
    return vol.Schema({**counts, **unit_ids})


def discovery_settings(user_input: dict) -> dict:
    """Save component counts and normalize the optional unit ID selections."""
    unit_ids = {
        module: sorted({int(unit) for unit in user_input[field]})
        for module, field in _UNIT_ID_FIELDS.items() if user_input.get(field)
    }
    counts = {key: user_input[key] for key in COMPONENT_COUNTS if key in user_input}
    return {**counts, CONF_UNIT_IDS: unit_ids}


def _metadata_errors(point: Datapoint, source: Datapoint | None) -> dict[str, str]:
    """Validate metadata against the entity platform inferred from the datapoint."""
    errors = {}
    if point.icon and not re.fullmatch(r"[a-z0-9_-]+:[a-z0-9_-]+", point.icon):
        errors["icon"] = "invalid_icon"
    numeric = point.datatype != "LIST" and not (source and source.switch_output)
    number = numeric and source is not None and source.write_range is not None
    sensor = numeric and not number
    if point.device_class not in (None, NO_CLASS):
        allowed = _NUMBER_CLASSES if number else _NUMERIC_SENSOR_CLASSES if sensor else ()
        unit_map = NUMBER_CLASS_UNITS if number else SENSOR_CLASS_UNITS
        if point.device_class not in allowed:
            errors["device_class"] = "device_class_entity_mismatch"
        elif point.device_class in unit_map and (point.uom or None) not in unit_map[point.device_class]:
            errors["uom"] = "unit_device_class_mismatch"
    if point.state_class not in (None, NO_CLASS):
        allowed = DEVICE_CLASS_STATE_CLASSES.get(point.sensor_device_class)
        if not sensor:
            errors["state_class"] = "numeric_sensor_only"
        elif allowed is not None and point.state_class not in allowed:
            errors["state_class"] = "state_class_device_class_mismatch"
        elif point.state_class == "measurement_angle" and point.uom != "°":
            errors["uom"] = "unit_angle_mismatch"
    if point.display_precision is not None and not sensor:
        errors["display_precision"] = "numeric_sensor_only"
    return errors


def _parse_datapoint_import(
    text: str, occupied: set[str]
) -> tuple[dict[str, dict], str | None, int]:
    """Validate all pasted records before handing any definitions to the options flow."""
    text = text.lstrip("\ufeff")
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max((",", ";", "\t"), key=first_line.count)
    rows = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    definitions = {}
    try:
        header = next((row for row in rows if any(cell.strip() for cell in row)), [])
        if tuple(cell.strip().lower() for cell in header) != _IMPORT_COLUMNS:
            return {}, "import_header", rows.line_num
        for row in rows:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(_IMPORT_COLUMNS):
                return {}, "import_row", rows.line_num
            name, module, unit, address, datatype, decimals, uom = (cell.strip() for cell in row)
            module, datatype = module.upper(), datatype.upper()
            try:
                unit, address, decimals = int(unit), int(address), int(decimals)
            except ValueError:
                return {}, "import_row", rows.line_num
            if not (
                name and module in _DATAPOINT_MODULES and datatype in NUMERIC_DATATYPES
                and 1 <= unit <= 65535 and 0 <= address <= 65535 and 0 <= decimals <= 9
                and len(uom) <= 32
            ):
                return {}, "import_row", rows.line_num
            fields = {"name": name, "module": module, "datatype": datatype, "decimals": decimals, "uom": uom}
            point = Datapoint(unit, address, **fields)
            if address + point.words > 65536:
                return {}, "import_row", rows.line_num
            if point.key in occupied or point.key in definitions:
                return {}, "import_duplicate", rows.line_num
            definitions[point.key] = fields
    except csv.Error:
        return {}, "import_row", rows.line_num
    if not definitions:
        return {}, "import_empty", rows.line_num
    return definitions, None, 0


class HovalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one entry for the gateway and discover its modules."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HovalOptionsFlow()

    async def async_step_user(self, user_input=None):
        """Configure the gateway address and reading options."""
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip().lower()
            if not host or any(char.isspace() for char in host):
                errors[CONF_HOST] = "invalid_host"
            catalog = Path(self.hass.config.path(CATALOG_FILENAME))
            if not await self.hass.async_add_executor_job(catalog.is_file):
                errors["base"] = "missing_catalog"
            if not errors:
                await self.async_set_unique_id(f"{host}:{user_input[CONF_PORT]}")
                self._abort_if_unique_id_configured()
                try:
                    self._discovery_schema = await async_discovery_schema(self.hass, user_input)
                except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException):
                    errors["base"] = "unreadable_catalog"
                else:
                    self._gateway_settings = {**user_input, CONF_HOST: host}
                    return await self.async_step_unit_ids()

        cfg = user_input or {}
        schema = vol.Schema({
            vol.Required(CONF_HOST, default=cfg.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=cfg.get(CONF_PORT, 502)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(
                CONF_REGISTER_TYPE, default=cfg.get(CONF_REGISTER_TYPE, READ_AUTO)
            ): vol.In({
                READ_AUTO: "Auto (FC03 → FC04)",
                READ_HOLDING_ONLY: "FC03 — Holding",
                READ_INPUT: "FC04 — Input",
            }),
            vol.Required(CONF_SCAN_INTERVAL, default=cfg.get(CONF_SCAN_INTERVAL, 30)): vol.All(
                vol.Coerce(int), vol.Range(min=5, max=3600)
            ),
            **installation_fields(cfg, existing=False, language=self.hass.config.language),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_unit_ids(self, user_input=None):
        """Restrict discovery to the installed components and known addresses."""
        if user_input is None:
            return self.async_show_form(step_id="unit_ids", data_schema=self._discovery_schema)
        host = self._gateway_settings[CONF_HOST]
        return self.async_create_entry(
            title=f"Hoval TopTronic E ({host})",
            data={**self._gateway_settings, **discovery_settings(user_input)},
        )


class HovalOptionsFlow(config_entries.OptionsFlowWithReload):
    """Configure installation and datapoints for an existing gateway."""

    async def async_step_init(self, user_input=None):
        menu = ["installation"]
        gateway = getattr(self.config_entry, "runtime_data", None)
        if gateway is not None:
            menu.extend(("add_datapoint", "bulk_datapoints"))
            if gateway.points:
                menu.extend(("edit_datapoint", "remove_datapoint"))
            if gateway.configured_points.keys() - gateway.points.keys():
                menu.append("restore_datapoint")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_installation(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            # Shadow the old dedicated switch in existing config entry data.
            user_input = {**user_input, CONF_SOLAR: "SOL" in user_input[CONF_EXTRA_MODULES]}
            current.update(user_input)
            try:
                self._discovery_schema = await async_discovery_schema(self.hass, current)
            except FileNotFoundError:
                errors["base"] = "missing_catalog"
            except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException):
                errors["base"] = "unreadable_catalog"
            else:
                self._installation = user_input
                return await self.async_step_unit_ids()
        return self.async_show_form(
            step_id="installation",
            data_schema=vol.Schema(
                installation_fields(current, existing=True, language=self.hass.config.language)
            ),
            errors=errors,
        )

    async def async_step_unit_ids(self, user_input=None):
        """Save the component counts and addresses for an existing entry."""
        if user_input is None:
            return self.async_show_form(step_id="unit_ids", data_schema=self._discovery_schema)
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **self._installation, **discovery_settings(user_input)},
        )

    @staticmethod
    def _point_label(point: Datapoint) -> str:
        return f"{point.name} · {point.module} · {point.unit}:{point.address}"

    async def async_step_edit_datapoint(self, user_input=None):
        points = self._points_in_datapoint_group(self.config_entry.runtime_data.points)
        selected = set((user_input or {}).get("datapoints", ()))
        errors = self._bulk_selection_errors(user_input, selected, points)
        if user_input is None or errors:
            return self._select_datapoint("edit_datapoint", points, multiple=True, errors=errors)
        self._edit_keys = [point.key for point in self._ordered_points(points) if point.key in selected]
        self._edit_originals = {key: points[key] for key in self._edit_keys}
        self._pending_edits = {}
        self._selected_key = self._edit_keys[0]
        return await self.async_step_datapoint_details()

    async def async_step_add_datapoint(self, user_input=None):
        self._edit_keys = []
        self._pending_edits = {}
        self._selected_key = None
        return await self.async_step_datapoint_details(user_input)

    async def async_step_datapoint_details(self, user_input=None):
        gateway = self.config_entry.runtime_data
        original = gateway.points.get(self._selected_key)
        if self._selected_key and original is None:
            return self.async_abort(reason="datapoint_missing")
        module = original.module if original else "WEZ"
        manual_module = original is None or "module" in self.config_entry.options.get(
            CONF_DATAPOINT_OVERRIDES, {}
        ).get(self._selected_key, {})
        datatypes = NUMERIC_DATATYPES
        if original and original.datatype == "LIST":
            datatypes = (*datatypes, "LIST")
        errors = {}
        if user_input is not None:
            fields = {
                "name": user_input["name"].strip(),
                "datatype": user_input["datatype"],
                "decimals": user_input["decimals"],
                "uom": user_input.get("uom", "").strip(),
                "icon": (user_input.get("icon") or "").strip() or None,
                "display_precision": user_input.get("display_precision"),
            }
            for field in ("device_class", "state_class"):
                choice = user_input.get(field)
                fields[field] = None if choice == _AUTO_CLASS else choice
            point = Datapoint(
                user_input["unit"], user_input["address"], user_input.get("module", module), **fields,
            )
            moving = original is not None and point.key != original.key
            source = gateway.workbook_points.get(point.key) if not manual_module and not moving else None
            if source and source.datatype != point.datatype:
                source = None
            errors.update(_metadata_errors(point, source))
            if not point.name:
                errors["name"] = "empty_name"
            if point.address + point.words > 65536:
                errors["address"] = "register_span"
            if point.key != self._selected_key and (
                point.key in gateway.workbook_keys or point.key in gateway.configured_points
                or point.key in self._pending_edits
            ):
                errors["address"] = "duplicate_datapoint"
            if point.datatype == "LIST" and moving:
                errors["datatype"] = "list_requires_workbook"
            if not errors:
                options = self.config_entry.options
                overrides = dict(options.get(CONF_DATAPOINT_OVERRIDES, {}))
                previous = overrides.get(point.key, {})
                if original is None or moving or "module" in previous:
                    fields["module"] = point.module
                self._pending_edits[point.key] = (self._selected_key, fields)
                if len(self._pending_edits) < len(self._edit_keys):
                    self._selected_key = self._edit_keys[len(self._pending_edits)]
                    return await self.async_step_datapoint_details()
                if self._edit_keys and any(
                    gateway.points.get(key) != original for key, original in self._edit_originals.items()
                ):
                    return self.async_abort(reason="datapoints_changed")
                excluded = set(options.get(CONF_EXCLUDED_DATAPOINTS, ()))
                if any(
                    old_key is not None and key != old_key and (
                        key in gateway.workbook_keys or key in gateway.configured_points or key in overrides
                    )
                    for key, (old_key, _) in self._pending_edits.items()
                ):
                    return self.async_abort(reason="datapoints_changed")
                for key, (old_key, definition) in self._pending_edits.items():
                    if old_key is not None and key != old_key:
                        excluded.add(old_key)
                    overrides[key] = definition
                return self._save_datapoint_options(overrides, excluded)

        module_field = {
            vol.Required("module", default=module): SelectSelector({
                "options": list(_DATAPOINT_MODULES), "mode": "dropdown",
            }),
        } if manual_module else {}
        device_classes = SelectSelector({
            "translation_key": "device_class", "mode": "dropdown",
            "options": [_AUTO_CLASS, NO_CLASS, *sorted(_NUMERIC_SENSOR_CLASSES | _NUMBER_CLASSES)],
        })
        state_classes = SelectSelector({
            "translation_key": "state_class", "mode": "dropdown",
            "options": [_AUTO_CLASS, NO_CLASS, *_STATE_CLASSES],
        })
        schema = self.add_suggested_values_to_schema(vol.Schema({
            vol.Required("name"): str,
            **module_field,
            vol.Required("unit", default=original.unit if original else 1): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535),
            ),
            vol.Required("address"): vol.All(vol.Coerce(int), vol.Range(min=0, max=65535)),
            vol.Required("datatype", default=original.datatype if original else "S16"): SelectSelector({
                "options": list(datatypes), "mode": "dropdown",
            }),
            vol.Required("decimals", default=original.decimals if original else 0): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=9),
            ),
            vol.Optional("uom"): str,
            vol.Required("device_class", default=(original and original.device_class) or _AUTO_CLASS): device_classes,
            vol.Required("state_class", default=(original and original.state_class) or _AUTO_CLASS): state_classes,
            vol.Optional("icon"): IconSelector(),
            vol.Optional("display_precision"): vol.All(vol.Coerce(int), vol.Range(min=0, max=9)),
        }), user_input or ({
            "name": original.name, "address": original.address, "uom": original.uom,
            **{field: getattr(original, field) for field in DATAPOINT_METADATA_FIELDS if getattr(original, field) is not None},
        } if original else {}))
        editing = bool(self._edit_keys)
        return self.async_show_form(
            step_id="datapoint_edit_details" if editing else "datapoint_details",
            data_schema=schema, errors=errors,
            last_step=not editing or len(self._pending_edits) + 1 == len(self._edit_keys),
            description_placeholders={
                "current": str(len(self._pending_edits) + 1),
                "total": str(len(self._edit_keys)),
                "datapoint": self._point_label(original) if original else "",
            },
        )

    async def async_step_datapoint_edit_details(self, user_input=None):
        return await self.async_step_datapoint_details(user_input)

    async def async_step_remove_datapoint(self, user_input=None):
        if user_input is None:
            return self._select_datapoint("remove_datapoint", self.config_entry.runtime_data.points)
        self._selected_key = user_input["datapoint"]
        return await self.async_step_confirm_remove()

    async def async_step_confirm_remove(self, user_input=None):
        point = self.config_entry.runtime_data.points.get(self._selected_key)
        if point is None:
            return self.async_abort(reason="datapoint_missing")
        if user_input is not None and user_input["confirm"]:
            options = self.config_entry.options
            excluded = set(options.get(CONF_EXCLUDED_DATAPOINTS, ())) | {point.key}
            return self._save_datapoint_options(options.get(CONF_DATAPOINT_OVERRIDES, {}), excluded)
        return self.async_show_form(
            step_id="confirm_remove",
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={"datapoint": self._point_label(point)},
            errors={"confirm": "confirm_required"} if user_input is not None else {},
        )

    async def async_step_restore_datapoint(self, user_input=None):
        gateway = self.config_entry.runtime_data
        options = self.config_entry.options
        excluded = set(options.get(CONF_EXCLUDED_DATAPOINTS, ()))
        if user_input is None:
            points = {key: point for key, point in gateway.configured_points.items() if key in excluded}
            return self._select_datapoint("restore_datapoint", points)
        key = user_input["datapoint"]
        if key not in excluded or key not in gateway.configured_points:
            return self.async_abort(reason="datapoint_missing")
        overrides = {**options.get(CONF_DATAPOINT_OVERRIDES, {})}
        overrides.setdefault(key, {})
        return self._save_datapoint_options(overrides, excluded - {key})

    async def async_step_bulk_datapoints(self, user_input=None):
        gateway = self.config_entry.runtime_data
        menu = ["bulk_import"]
        if gateway.configured_points.keys() - gateway.found:
            menu.insert(0, "bulk_add")
        if gateway.points:
            menu.append("bulk_remove")
        return self.async_show_menu(step_id="bulk_datapoints", menu_options=menu)

    async def async_step_bulk_add(self, user_input=None):
        gateway = self.config_entry.runtime_data
        candidates = self._points_in_datapoint_group({
            key: point for key, point in gateway.configured_points.items() if key not in gateway.found
        })
        selected = set((user_input or {}).get("datapoints", ()))
        options = self.config_entry.options
        overrides = dict(options.get(CONF_DATAPOINT_OVERRIDES, {}))
        excluded = set(options.get(CONF_EXCLUDED_DATAPOINTS, ()))
        if selected and selected <= self._points_in_datapoint_group(gateway.configured_points).keys():
            for key in selected:
                overrides.setdefault(key, {})
            return self._save_datapoint_options(overrides, excluded - selected)
        return self._select_datapoint(
            "bulk_add", candidates, multiple=True,
            errors=self._bulk_selection_errors(user_input, selected, candidates),
        )

    async def async_step_bulk_remove(self, user_input=None):
        points = self._points_in_datapoint_group(self.config_entry.runtime_data.points)
        selected = set((user_input or {}).get("datapoints", ()))
        errors = self._bulk_selection_errors(user_input, selected, points)
        if user_input is not None and not errors:
            if user_input["confirm"]:
                options = self.config_entry.options
                excluded = set(options.get(CONF_EXCLUDED_DATAPOINTS, ())) | selected
                return self._save_datapoint_options(options.get(CONF_DATAPOINT_OVERRIDES, {}), excluded)
            errors["confirm"] = "confirm_required"
        return self._select_datapoint(
            "bulk_remove", points, multiple=True, confirm=True, errors=errors,
        )

    async def async_step_bulk_import(self, user_input=None):
        errors = {}
        line = 0
        if user_input is not None:
            gateway = self.config_entry.runtime_data
            options = self.config_entry.options
            overrides = dict(options.get(CONF_DATAPOINT_OVERRIDES, {}))
            excluded = set(options.get(CONF_EXCLUDED_DATAPOINTS, ()))
            occupied = gateway.workbook_keys | gateway.configured_points.keys() | overrides.keys() | excluded
            definitions, error, line = _parse_datapoint_import(user_input["csv"], occupied)
            if error is None:
                return self._save_datapoint_options({**overrides, **definitions}, excluded)
            errors["csv"] = error
        return self.async_show_form(
            step_id="bulk_import", errors=errors, description_placeholders={"line": str(line)},
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required("csv"): TextSelector({"multiline": True})}), user_input or {},
            ),
        )

    @staticmethod
    def _bulk_selection_errors(user_input, selected, points):
        if user_input is None:
            return {}
        if not selected:
            return {"datapoints": "select_datapoints"}
        if selected - points.keys():
            return {"datapoints": "datapoints_changed"}
        return {}

    @staticmethod
    def _ordered_points(points):
        return sorted(points.values(), key=lambda point: (point.module, point.unit, point.address))

    @staticmethod
    def _datapoint_group(point):
        return f"{point.module}:{point.unit}"

    def _points_in_datapoint_group(self, points):
        group = getattr(self, "_selected_datapoint_group", _ALL_DATAPOINT_GROUPS)
        if group == _ALL_DATAPOINT_GROUPS:
            return points
        return {key: point for key, point in points.items() if self._datapoint_group(point) == group}

    async def async_step_datapoint_group(self, user_input=None):
        if user_input is not None:
            self._selected_datapoint_group = user_input["group"]
            steps = {
                "edit_datapoint": self.async_step_edit_datapoint,
                "bulk_add": self.async_step_bulk_add,
                "bulk_remove": self.async_step_bulk_remove,
            }
            return await steps[self._group_selection_step]()
        return self._show_datapoint_group_form()

    def _show_datapoint_group_form(self):
        return self.async_show_form(
            step_id="datapoint_group", last_step=False,
            data_schema=vol.Schema({
                vol.Required("group", default=_ALL_DATAPOINT_GROUPS): SelectSelector({
                    "mode": "dropdown", "translation_key": "datapoint_group",
                    "options": [
                        {"value": _ALL_DATAPOINT_GROUPS, "label": "All modules and unit IDs"},
                        *self._datapoint_group_options,
                    ],
                }),
            }),
        )

    def _select_datapoint(self, step_id, points, *, multiple=False, confirm=False, errors=None):
        if not points:
            return self.async_abort(reason="datapoint_missing")
        ordered = self._ordered_points(points)
        if multiple and not hasattr(self, "_selected_datapoint_group"):
            groups = {
                self._datapoint_group(point): f"{point.module} · Unit ID {point.unit}"
                for point in ordered
            }
            if len(groups) > 1:
                self._group_selection_step = step_id
                self._datapoint_group_options = [{"value": key, "label": label} for key, label in groups.items()]
                return self._show_datapoint_group_form()
        field = "datapoints" if multiple else "datapoint"
        confirmation = {vol.Required("confirm", default=False): bool} if confirm else {}
        return self.async_show_form(step_id=step_id, data_schema=vol.Schema({
            vol.Required(field): SelectSelector({
                "mode": "list" if multiple else "dropdown",
                "multiple": multiple,
                "options": [
                    {"value": point.key, "label": self._point_label(point)}
                    for point in ordered
                ],
            }),
            **confirmation,
        }), errors=errors, last_step=step_id != "edit_datapoint")

    def _save_datapoint_options(self, overrides, excluded):
        return self.async_create_entry(title="", data={
            **self.config_entry.options,
            CONF_DATAPOINT_OVERRIDES: overrides,
            CONF_EXCLUDED_DATAPOINTS: sorted(excluded),
        })
