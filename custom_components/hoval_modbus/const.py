"""Configuration and gateway limits."""

DOMAIN = "hoval_modbus"
CATALOG_FILENAME = "TTE-GW-Modbus-datapoints.xlsx"
CONF_REGISTER_TYPE = "register_type"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_HEATING_CIRCUITS = "heating_circuits"
CONF_SOLAR = "solar"
CONF_EXTRA_MODULES = "extra_modules"
CONF_UNIT_IDS = "unit_ids"
HEATING_CIRCUITS_AUTO = "auto"
EXTRA_MODULES = ("HKW", "PS", "FW", "MWA", "GLT", "HV", "GW")
READ_AUTO = "auto"
READ_HOLDING = "holding"
READ_HOLDING_ONLY = "holding_only"
READ_INPUT = "input"
DIRECT_UNIT_ID = 255
MAX_BLOCK_WORDS = 10
SOL_REFERENCE_UNIT = 80
SOL_ALTERNATE_UNIT = 65
SOL_REFERENCE_ADDRESS = 1291
