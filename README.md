# Hoval TopTronic E Modbus

Read-only Home Assistant integration for a Hoval heat pump and connected TopTronic E modules. The integration uses a single Modbus TCP connection to the gateway and creates sensors as the listed data points return values.

## Installation

1. Copy the `custom_components/hoval_modbus` directory to your Home Assistant configuration directory under `custom_components`.
2. Save your Hoval register workbook as `TTE-GW-Modbus-datapoints.xlsx` in the Home Assistant configuration directory. The integration uses the English or German sheet, depending on the Home Assistant language.
3. Restart Home Assistant and add **Hoval TopTronic E Modbus** under **Settings → Devices & services**.
4. Enter the gateway host. The default port is 502, the default read function is FC03, and the default polling interval is 30 seconds.

Discovery checks the addresses from the workbook on the configured gateway. It runs in the background and limits request frequency. The full catalog can take considerable time. Sensors appear as readings become available, and previously discovered sensors are retained when a reading is temporarily lost. Hoval's multiword values and named list values are decoded when their definitions are present in the workbook. All register requests are reads.

Hoval's workbook uses CAN module addresses. Addresses up to 255 are sent as the Modbus TCP unit ID. For higher CAN addresses, the integration probes the listed register using direct TCP unit ID 255. Support for that route depends on the gateway firmware. The additional SOL pair with unit 65 and register 1291 is included because it has been confirmed on one installation.

- [Hoval workbook download](https://www.hoval.com/tte-excelfiles)
- [Hoval gateway manual](https://www.hoval.ch/medias/4214514-10-DE.pdf?context=bWFzdGVyfHJvb3R8MTU2NzM2M3xhcHBsaWNhdGlvbi9wZGZ8YURVMkwyZ3dNaTh4TURVMk1ERTJPRGd5TURjMk5pODBNakUwTlRFMExURXdMVVJGTG5Ca1pnfDYwYmY0NzA1ZTc3ZDEzY2JkNTViYjUyMjAzMTc5ZGQxZmNlYTQ4NGFlMTA5MTFjZmFjMWE1M2NkZDRmZmI3NzQ)
- [Modbus TCP implementation guide](https://www.modbus.org/docs/Modbus_Messaging_Implementation_Guide_V1_0b.pdf)
