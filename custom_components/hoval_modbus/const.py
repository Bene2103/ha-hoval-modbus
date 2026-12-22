"""Configuration and gateway limits."""

DOMAIN = "hoval_modbus"
STATUS_TEXT_ID_SUFFIX = "_status_text"
CATALOG_FILENAME = "TTE-GW-Modbus-datapoints.xlsx"
CONF_REGISTER_TYPE = "register_type"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_HEATING_CIRCUITS = "heating_circuits"
CONF_SOLAR_COLLECTORS = "solar_collectors"
CONF_SOLAR_STORAGE = "solar_storage"
CONF_HOT_WATER_CIRCUITS = "hot_water_circuits"
CONF_MBUS_METERS = "mbus_meters"
CONF_SOLAR = "solar"
CONF_EXTRA_MODULES = "extra_modules"
CONF_UNIT_IDS = "unit_ids"
CONF_DATAPOINT_OVERRIDES = "datapoint_overrides"
CONF_EXCLUDED_DATAPOINTS = "excluded_datapoints"
COUNT_AUTO = "auto"
EXTRA_MODULES = ("SOL", "HKW", "PS", "FW", "MWA", "GLT", "HV", "GW")

# Workbook function group, first function number, maximum count, module types.
COMPONENT_COUNTS = {
    CONF_HEATING_CIRCUITS: (1, 0, 5, {"WEZ", "HKW", "FW"}),
    CONF_SOLAR_COLLECTORS: (22, 0, 2, {"SOL"}),
    CONF_SOLAR_STORAGE: (23, 0, 4, {"SOL"}),
    CONF_HOT_WATER_CIRCUITS: (2, 0, 5, {"WEZ", "HKW", "FW"}),
    CONF_MBUS_METERS: (20, 1, 16, {"FW", "MWA"}),
}
READ_AUTO = "auto"
READ_HOLDING = "holding"
READ_HOLDING_ONLY = "holding_only"
READ_INPUT = "input"
DIRECT_UNIT_ID = 255
MAX_BLOCK_WORDS = 10
SOL_REFERENCE_UNIT = 80
SOL_ALTERNATE_UNIT = 65
SOL_REFERENCE_ADDRESS = 1291
