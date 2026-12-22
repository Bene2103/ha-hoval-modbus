# Hoval TopTronic E Modbus

<img src="custom_components/hoval_modbus/brand/icon.png" alt="Hoval TopTronic E Modbus project logo" width="104">

Home Assistant integration for a Hoval heat pump and connected TopTronic E modules. The integration uses a single Modbus TCP connection to the gateway and creates Home Assistant entities as the listed data points return values.

I maintain this integration as an independent hobby project. I am not affiliated with Hoval. I developed the project with the help of AI tools.

## Installation

### HACS

1. In HACS, open the three-dot menu and select **Custom repositories**.
2. Add `https://github.com/Bene2103/ha-hoval-modbus` with the category **Integration**.
3. Open **Hoval TopTronic E Modbus** in HACS and select **Download**.

On Home Assistant versions with the built-in Marketplace, add the same GitHub URL as a custom repository there.

### Manual installation

Copy `custom_components/hoval_modbus` to the `custom_components` directory in your Home Assistant configuration.

### Gateway setup

**Prepare the datapoint workbook before the first scan.** Keep the original file as a backup and edit a copy. Delete all datapoint rows for modules and `UnitId` values that are absent from your installation. Apply the same exclusions to both the **English** and **Deutsch** sheets if they are present, and keep the headers and column layout intact. This reduces unnecessary requests and can shorten discovery, especially when absent modules do not respond.

1. Save your Hoval register workbook as `TTE-GW-Modbus-datapoints.xlsx` in the Home Assistant configuration directory. The integration uses the English or German sheet, depending on the Home Assistant language.
2. Restart Home Assistant and add **Hoval TopTronic E Modbus** under **Settings → Devices & services**.
3. Enter the gateway host. The default port is 502 and the default polling interval is 30 seconds. Leave the read function on **Auto** unless you want to use only FC03 or only FC04.

In **Auto**, the integration tries FC03 first and retries datapoints without a valid result using FC04. Once a function succeeds, it is tried first for that datapoint during polling and write verification. Entries created with the former FC03 default automatically use this mode. Existing FC04 entries keep using FC04.

Select the installed modules under **Additional TopTronic E modules**, including **Solar thermal (SOL)** if present. The heat generator (WEZ) is always included. Use **Configure** on an existing gateway entry to change these settings.

On the **Components and unit IDs** screen, choose the installed counts for heating circuits, solar collectors, solar storage tanks, hot water circuits and M-Bus meters where applicable. **Automatic** checks every matching component listed in the workbook. A fixed count checks components numbered from 1 through that count on each applicable unit. With exactly one heating circuit or solar collector, the integration skips the general WEZ or SOL fault and information datapoints respectively. Operating values such as temperatures, operating mode and modulation still appear when available.

Select one or more known **Unit IDs** for each module group. For example, select **WEZ 1** and **SOL 80** if those are the addresses of your heat generator and solar module. Discovery checks the workbook registers on those units first. For each group left empty, it searches all candidate units in that group. Datapoints still need to return a value to become entities.

The integration's logo appears in Home Assistant 2026.3 and later.

## Dashboard card

1. In Home Assistant, open **Settings → Dashboards → Resources** and add `/hoval_modbus/hoval-dashboard-card.js` as a **JavaScript module**. Enable **Advanced Mode** in your profile if Resources is hidden.
2. Reload the dashboard and add **Hoval TopTronic E** from the card picker. In a YAML dashboard, use:

```yaml
type: custom:hoval-dashboard-card
```

The default layout is a hydraulic schematic with supply and return lines between the available sections. The **Compact** layout uses the equipment illustrations, and **Tiles** shows the readings without the schematic. The card adds the heat pump, storage, solar thermal and heating-circuit readings as the integration discovers them. Select a gateway when there are several, or select a reading to open its Home Assistant entity.

Use the visual card editor to choose the layout, columns, colors, area order and visible readings. Under **Heat pump status and history**, choose the entity that supplies the live status and the optional 24-hour timeline. **Automatic (text status)** uses the native **Heat generator status (text)** sensor. If the gateway has no such sensor, choose a status entity in the editor. The timeline appears when Home Assistant has recorded history for the selected entity.

In YAML, set `status_entity` to the entity ID to override the automatic selection.

You can also configure the card in YAML:

```yaml
type: custom:hoval-dashboard-card
title: Heating overview
layout: compact
columns: auto
colors: grouped
order: [pump, storage, floor]
hidden_groups: []
hidden_metrics: [room, flow-2]
history: true
entities:
  cop: sensor.heat_pump_cop
```

Use `layout: overview`, `grid`, or `compact`. `hidden_metrics` accepts metric identifiers such as `room` for all heating circuits or `flow-2` for a single circuit. The optional `entities` mapping replaces detected readings or adds a metric from another Home Assistant entity. If your browser still shows the previous card after an update, reload it. If needed, append `?v=0.2.7` to the dashboard resource URL once.

### Native status text and the 24-hour timeline

The integration creates text sensors for discovered heat generator, heating circuit, and hot water controller statuses. Labels are German when Home Assistant uses German and English otherwise. These sensors use the existing Modbus readings, retain the original code in the `status_code` attribute, and display unrecognized codes as **Unknown code** followed by the number. The original numeric entities retain their IDs and states.

For the heat pump timeline, choose **Automatic (text status)** in the card editor or explicitly select **Heat generator status (text)** (**Wärmeerzeugerstatus (Klartext)**). Enable **Show 24-hour history** and save.

The history section also shows a separate row for each detected heating and hot water circuit that has recorded status history. All rows share the same 24-hour time scale. Each uses the color of its card area from **Colors and background**, with different shades for the recorded states. Select a row to open its source entity in Home Assistant.

### Optional template setup

Use the bundled template if you want to keep an existing template sensor and its history, or use your own status labels.

1. Copy the supplied [template.yaml](template.yaml) into your Home Assistant configuration directory, next to `configuration.yaml`. The file defines German status labels for the heat generator, heating circuit 1, and domestic hot water controller. If your source entities have different IDs, update the three `states('sensor.…')` references in the template file.
2. If you have no `template:` entry in `configuration.yaml`, add this at the top level. If you already have one, append the sensor block to the existing template list or its included file. Keep a single top-level `template:` key. [Home Assistant configuration includes](https://www.home-assistant.io/docs/configuration/splitting_configuration/)

   ```yaml
   template: !include template.yaml
   ```

3. Restart Home Assistant when adding the `template:` entry for the first time. When updating an existing template configuration, you can run **Reload template entities** (`template.reload`). [Home Assistant template reload](https://www.home-assistant.io/integrations/template/#action-reload-template-entities)
4. Open your dashboard in edit mode and edit the **Hoval TopTronic E** card. Under **Heat pump status and history** (**Wärmepumpenstatus und Verlauf**), select **Hoval Status WEZ** in the **Heat pump status entity** field. Enable **Show 24-hour history** (**24-Stunden-Verlauf anzeigen**) and save.

For a YAML-configured card, add these settings to the existing card. Use the entity ID shown in Home Assistant if it differs from the example.

```yaml
status_entity: sensor.hoval_status_wez
history: true
```

The timeline fills as Home Assistant records the template sensor. A newly created sensor has no earlier history to display.

### Heating curve card

The same dashboard resource also registers **Hoval Heating Curve**. Add it as a separate card from the picker or use `type: custom:hoval-heating-curve-card` in YAML. If you only want this card, you can register `/hoval_modbus/hoval-heating-curve-card.js` as a JavaScript module instead.

The card matches discovered Hoval entities by gateway, unit ID and heating circuit. It plots the design point and base point when both are available, alongside the outdoor temperature and actual flow temperature. The linear preview between the points is an estimate. The controller's reported flow target is shown separately.

To override a match, open **Edit card**, choose the heating circuit, and select the entity for that field. Clear the selection to restore automatic assignment. The editor also offers a manual circuit when your gateway does not expose a compatible curve. The card writes changes through Home Assistant only when you select **Apply settings** and the bound entity exposes a writable numeric range.

For the design point, base point, and heating limit, you can enter a **Fixed value (°C)** instead of selecting an entity. This includes the base point's outdoor temperature on WEZ units that do not expose that datapoint. Fixed values are stored per heating circuit in the dashboard and are used only to draw and calculate the curve. Outdoor temperature and actual flow temperature still come from entities.

### Card colors and transparent backgrounds

Both card editors have a **Colors and background** section. Set **Background transparency** from 0% (opaque) to 100% (fully transparent). **Default** restores the theme-aware color for a field. In YAML, use an optional `appearance` section with a percentage and hex colors. Existing configurations with `transparent: true` still display a fully transparent background.

```yaml
type: custom:hoval-dashboard-card
appearance:
  transparency: 50
  supply: "#f28755"
  return: "#50a9d8"
```

Both cards support `background` and `text`. The system overview also supports `pump`, `storage`, `floor`, `supply`, and `return`. The heating-curve card supports `saved`, `curve`, and `actual`.

## Discovery and register access

### Manage individual datapoints

Open **Settings → Devices & services → Hoval TopTronic E Modbus → Configure** to add, edit, remove or restore a datapoint for that gateway. Under **Edit datapoints**, check every datapoint you want to edit, then work through their forms in order. The gateway saves the changes after the last form. When multiple module and unit ID combinations are available, you can filter the checklist to one combination or show them all.

When adding or editing a datapoint, you can pick an icon and set a device class compatible with the entity. Numeric sensors also support a state class and an optional display precision. Select **Automatic** to use the integration's class defaults.

Edits and exclusions are saved in Home Assistant. The integration stops scanning and polling removed addresses. Restoring a datapoint reuses its previous entity ID where Home Assistant still has the registry entry. Newly added datapoints and datapoints moved to a different address are read-only and join normal polling immediately after the integration reloads. A move creates an entity for the new address. The original workbook stays intact.

### Manage multiple datapoints

Open **Configure → Manage multiple datapoints** on the gateway:

- **Add from the workbook** lets you check eligible registers from the configured installation and restore any excluded datapoints you check. The selected datapoints join normal polling after reload, without a full scan.
- **Remove multiple datapoints** lets you check which registers to exclude from polling and future full scans. You can restore them later from the same menu.
- **Paste CSV or Excel rows** adds new read-only registers. Paste the following columns in order, including the header. Commas, semicolons, and tabs are accepted. Leave the last cell empty if the datapoint has no unit of measurement. An invalid row or a duplicate unit ID and register prevents the entire import from being saved.

```csv
name,module,unit,address,datatype,decimals,uom
Custom temperature,WEZ,1,1234,S16,1,°C
Custom runtime,WEZ,1,1235,U32,0,h
```

Replace the example addresses with the registers documented for your system.

Discovery checks the addresses from the workbook on the configured gateway. It runs in the background and limits request frequency. The full catalog can take considerable time. Sensors appear as readings become available, and previously discovered sensors are retained when a reading is temporarily lost. Hoval's multiword values and named list values are decoded when their definitions are present in the workbook.

After a restart or configuration reload, the integration refreshes previously discovered datapoints before starting discovery. An interrupted scan resumes from its last checkpoint when the configuration is unchanged. Removing module groups keeps a completed scan for the remaining modules. Changes to the workbook or to the addresses or circuits being checked can start a new scan.

Open the gateway device under **Settings → Devices & services** to use **Scan all now** or **Cancel scan**. Cancellation lets a register block already in progress finish and keeps the datapoints already found available for normal polling. A cancelled scan stays stopped across restarts with the same configuration. **Scan all now** starts again from the beginning. The **Scan progress** sensor shows the percentage, number of datapoints checked, current unit ID, and cancellation status. The buttons and sensor can be added to a dashboard.

Newly discovered single-register datapoints with a supported **Writable** definition get a **Number**, **Select**, or **Switch** control. Read-only datapoints and multiword values are monitored as sensors. Sensor entities registered by older versions stay available for existing dashboards and automations. Use the Number, Select, or Switch entity to make changes.

Numbers use the workbook's scaled limits and step. Selects use the permitted codes from Hoval's list mask and display labels when available. FC03 and FC04 are read functions. The integration uses FC06 for an explicit write and reads back the register to verify the result.

Writable hardware outputs documented as `0 = off` and `1 = on` appear as switches, including the WEZ MK1 output at register 1546. Any existing Number entity for the same output remains available for automations that already use it.

For writable room temperatures with `0` in both limit columns, the integration uses the register's signed numeric range and keeps the workbook's decimal precision and step. This applies to WEZ and HKW **Room actual** values, including WEZ unit 1 register 1510, and FW **Room target** values. The `hoval_write_limits: datatype` entity attribute identifies this fallback. These are encoding limits. The controller can still reject a value.

Hoval's workbook uses CAN module addresses. Addresses up to 255 are sent as the Modbus TCP unit ID. For higher CAN addresses, the integration probes the listed register using direct TCP unit ID 255. Support for that route depends on the gateway firmware.

When solar is enabled and no SOL unit IDs have been selected, discovery checks the SOL profile for unit 80 early, using individual datapoint reads. If register 1291 fails on unit 80 and succeeds on unit 65, the integration also tries the other unit 80 registers via unit 65 when they fail on unit 80. Successful results are assigned to SOL (80). To check unit 65 or 80 directly, select the corresponding SOL unit ID.

The WEZ flow setpoint (Hoval datapoint 1007, function group 10, function 1) is scaled in tenths of a degree when the workbook lists `Decimal = 0` for it. For example, unit 1 register 18724 reports a setpoint of 31.0 °C from a raw value of 310.

- [Hoval workbook download](https://cdn.hoval.com/toptronice-gateway-modbus-datapoints_hybris_original.xlsx)
- [Hoval gateway manual](https://www.hoval.ch/medias/4214514-10-DE.pdf?context=bWFzdGVyfHJvb3R8MTU2NzM2M3xhcHBsaWNhdGlvbi9wZGZ8YURVMkwyZ3dNaTh4TURVMk1ERTJPRGd5TURjMk5pODBNakUwTlRFMExURXdMVVJGTG5Ca1pnfDYwYmY0NzA1ZTc3ZDEzY2JkNTViYjUyMjAzMTc5ZGQxZmNlYTQ4NGFlMTA5MTFjZmFjMWE1M2NkZDRmZmI3NzQ)
- [Modbus TCP implementation guide](https://www.modbus.org/docs/Modbus_Messaging_Implementation_Guide_V1_0b.pdf)

## License

Hoval TopTronic E Modbus is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). Commercial use requires separate permission from the copyright holder. This license covers the integration's own code and documentation. The Hoval register workbook and other third-party materials are subject to their own terms.
