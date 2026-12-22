import { drawPipes, equipment } from "./dashboard/equipment.js";
import { applyAppearance, appearanceFields, appearanceStyles, overviewColors, usesDarkTheme } from "./dashboard/appearance.js";

import "./hoval-heating-curve-card.js";

const cardType = "hoval-dashboard-card";
const assets = new URL("./dashboard/", import.meta.url);
const svgNS = "http://www.w3.org/2000/svg";
const hours = 24 * 60 * 60 * 1000;

const groups = {
  pump: ["Heat pump", "Wärmepumpe", "mdi:heat-pump"],
  storage: ["Storage and solar thermal", "Speicher und Solarthermie", "mdi:water-boiler"],
  floor: ["Underfloor heating", "Fußbodenheizung", "mdi:heating-coil"],
};
const metrics = {
  generator: ["Actual temperature", "Isttemperatur", "pump", true],
  target: ["Target temperature", "Solltemperatur", "pump", true],
  electric_power: ["Electrical power", "Elektrische Leistung", "pump"],
  modulation: ["Modulation", "Modulation", "pump"],
  status: ["Operating status", "Betriebsstatus", "pump"],
  operation: ["Operating mode", "Betriebsart", "pump"],
  outdoor: ["Outdoor temperature", "Außentemperatur", "pump"],
  generator_return: ["Heat pump return", "Wärmepumpen-Rücklauf", "pump"],
  cop: ["COP", "COP", "pump"],
  hot_water: ["Hot water actual", "Warmwasser Ist", "storage", true],
  hot_water_target: ["Hot water target", "Warmwasser Soll", "storage", true],
  buffer: ["Buffer temperature", "Puffertemperatur", "storage"],
  buffer_target: ["Buffer target", "Puffer Soll", "storage"],
  collector: ["Solar collector", "Solarkollektor", "storage"],
  solar_power: ["Solar output", "Solarleistung", "storage"],
  solar_storage: ["Solar storage", "Solarspeicher", "storage"],
  flow: ["Flow actual", "Vorlauf Ist", "floor", true],
  flow_target: ["Flow target", "Vorlauf Soll", "floor", true],
  return: ["Return", "Rücklauf", "floor"],
  room: ["Room temperature", "Raumtemperatur", "floor"],
};
const metricOrder = Object.keys(metrics);
const solarMetrics = new Set(["collector", "solar_power", "solar_storage"]);
const groupOrder = Object.keys(groups);
const layoutLabels = {
  overview: ["Hydraulic schematic", "Hydraulikschema"],
  grid: ["Tiles", "Kacheln"],
  compact: ["Compact", "Kompakt"],
};
const historyColors = [
  "var(--hv-forward)", "var(--hv-teal)", "var(--hv-return)",
  "var(--hv-purple)", "var(--hv-amber)", "var(--hv-muted)",
];

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

function isAvailable(entity) {
  return entity && entity.state !== "unavailable" && entity.state !== "unknown";
}

function compareReadingEntities(left, right) {
  const isSensor = entity => entity.entity_id.startsWith("sensor.");
  return Number(isSensor(left)) - Number(isSensor(right)) || left.entity_id.localeCompare(right.entity_id);
}

function compareReadings(left, right) {
  if (left.metric === "status" && left.unit === right.unit) {
    const textPreference = Number(Boolean(right.entity.attributes.hoval_status_text)) -
      Number(Boolean(left.entity.attributes.hoval_status_text));
    if (textPreference) return textPreference;
  }
  return Number(isAvailable(right.entity)) - Number(isAvailable(left.entity)) ||
    left.unit - right.unit || compareReadingEntities(left.entity, right.entity);
}

function language(hass) {
  return (hass?.language || hass?.locale?.language || "en").toLowerCase().startsWith("de") ? 1 : 0;
}

function orderGroups(order) {
  return Array.isArray(order)
    ? [...new Set([...order.filter(group => groupOrder.includes(group)), ...groupOrder])]
    : groupOrder;
}

function metricLabel(metric, circuit, locale) {
  const label = metrics[metric][locale];
  return circuit ? (locale ? "Heizkreis " : "Circuit ") + circuit + " · " + label : label;
}

class HovalDashboardCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <link rel='stylesheet' href='${new URL("card.css", assets)}'>
      <ha-card class='hv-surface'>
        <header class='hv-header'>
          <h2></h2>
          <div class='hv-header-actions'>
            <button type='button' class='hv-state' hidden></button>
            <select class='hv-control' hidden></select>
          </div>
        </header>
        <div class='hv-panels'></div>
        <div class='hv-legend' hidden>
          <span><i class='hv-warm'></i><span></span></span>
          <span><i class='hv-cool'></i><span></span></span>
        </div>
        <p class='hv-empty' role='status' hidden></p>
        <section class='hv-history' hidden>
          <h3></h3>
          <button type='button' class='hv-track'></button>
          <div class='hv-history-labels' aria-hidden='true'></div>
          <div class='hv-legend'></div>
        </section>
      </ha-card>
    `;
    this.heading = this.shadowRoot.querySelector("h2");
    this.operation = this.shadowRoot.querySelector(".hv-state");
    this.gatewaySelect = this.shadowRoot.querySelector("select");
    this.panels = this.shadowRoot.querySelector(".hv-panels");
    this.legend = this.shadowRoot.querySelector(".hv-legend");
    this.empty = this.shadowRoot.querySelector(".hv-empty");
    this.history = this.shadowRoot.querySelector(".hv-history");
    this.track = this.history.querySelector(".hv-track");
    this.tiles = new Map();
    this.onResize = new ResizeObserver(() => drawPipes(this.panels, this.legend));
    this.gatewaySelect.addEventListener("change", () => {
      this.gatewayId = this.gatewaySelect.value;
      this.render();
    });
    this.operation.addEventListener("click", () => this.openEntity(this.operation.dataset.entityId));
    this.track.addEventListener("click", () => this.openEntity(this.historyRecord?.entityId));
  }

  static getStubConfig() { return {}; }

  static getConfigElement() { return document.createElement(cardType + "-editor"); }

  setConfig(config) {
    this.config = config;
    applyAppearance(this, config.appearance, overviewColors);
    this.scheduleRender();
  }

  set hass(hass) {
    this._hass = hass;
    this.scheduleRender();
  }

  connectedCallback() {
    this.onResize.observe(this.panels);
    this.scheduleRender();
  }

  disconnectedCallback() {
    this.onResize.disconnect();
    cancelAnimationFrame(this.frame);
    this.frame = undefined;
  }

  scheduleRender() {
    if (this.frame !== undefined || !this.isConnected) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = undefined;
      this.render();
    });
  }

  getGridOptions() { return { columns: 12, rows: "auto", min_columns: 6 }; }

  getCardSize() {
    const graphicRows = this.panels.dataset.layout === "grid" ? 0 : 3;
    return 3 + graphicRows + Math.ceil(this.tiles.size / 3);
  }

  openEntity(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", {
      detail: { entityId }, bubbles: true, composed: true,
    }));
  }

  collectReadings() {
    const gateways = new Map();
    for (const entity of Object.values(this._hass.states || {})) {
      const { hoval_gateway_id: gatewayId, hoval_gateway_name: gatewayName, hoval_metric: metric,
        hoval_circuit: circuit, hoval_unit: unit } = entity.attributes;
      if (!gatewayId || !Object.hasOwn(metrics, metric)) continue;
      if (!gateways.has(gatewayId)) {
        gateways.set(gatewayId, { name: gatewayName || gatewayId, readings: new Map() });
      }

      const readings = gateways.get(gatewayId).readings;
      const key = circuit ? metric + "-" + circuit : metric;
      const previous = readings.get(key);
      const reading = { metric, circuit, unit, entity };
      if (!previous || compareReadings(reading, previous) < 0) readings.set(key, reading);
    }

    const choices = [...gateways].map(([id, gateway]) => [id, gateway.name]);
    const signature = JSON.stringify(choices);
    if (signature !== this.gatewaySignature) {
      this.gatewaySignature = signature;
      this.gatewaySelect.replaceChildren(...choices.map(([id, name]) => new Option(name, id)));
    }
    const fixed = this.config.gateway;
    if (fixed) this.gatewayId = fixed;
    else if (!gateways.has(this.gatewayId)) this.gatewayId = choices[0]?.[0];
    this.gatewaySelect.hidden = Boolean(fixed) || choices.length < 2;
    this.gatewaySelect.value = this.gatewayId || "";

    const readings = gateways.get(this.gatewayId)?.readings ?? new Map();
    for (const [key, entityId] of Object.entries(this.config.entities || {})) {
      const [metric, circuit] = key.split("-");
      const entity = this._hass.states?.[entityId];
      if (entity && Object.hasOwn(metrics, metric)) readings.set(key, { metric, circuit: Number(circuit), entity });
    }
    if (this.config.status_entity) {
      const entity = this._hass.states?.[this.config.status_entity];
      readings.delete("status");
      if (entity) readings.set("status", { metric: "status", entity });
    }
    return readings;
  }

  render() {
    if (!this.config || !this._hass) return;
    this.locale = language(this._hass);
    const de = this.locale;
    this.style.colorScheme = this._hass.themes?.darkMode === undefined
      ? "light dark" : (this._hass.themes.darkMode ? "dark" : "light");
    this.heading.textContent = this.config.title || (de ? "Hoval Wärmepumpe" : "Hoval Heat Pump");
    this.gatewaySelect.setAttribute("aria-label", de ? "Modbus-Gateway" : "Modbus gateway");
    const readings = this.collectReadings();
    const layout = Object.hasOwn(layoutLabels, this.config.layout) ? this.config.layout : "overview";
    const columns = ["1", "2", "3"].includes(String(this.config.columns)) ? String(this.config.columns) : "auto";
    const colors = this.config.colors === "neutral" ? "neutral" : "grouped";
    const activeGroups = orderGroups(this.config.order).filter(group => !this.config.hidden_groups?.includes(group));
    const activeRows = new Map(activeGroups.map(group => [group, []]));
    for (const [key, reading] of readings) {
      const area = metrics[reading.metric][2];
      if (!this.config.hidden_metrics?.includes(key) && !this.config.hidden_metrics?.includes(reading.metric)) {
        activeRows.get(area)?.push([key, reading]);
      }
    }
    for (const [group, rows] of activeRows) {
      if (!rows.length) {
        activeRows.delete(group);
        continue;
      }
      rows.sort(([, a], [, b]) =>
        (a.circuit || 0) - (b.circuit || 0) || metricOrder.indexOf(a.metric) - metricOrder.indexOf(b.metric)
      );
    }

    this.panels.dataset.layout = layout;
    this.panels.dataset.columns = columns;
    this.panels.dataset.colors = colors;
    this.panels.style.setProperty("--hv-area-count", activeRows.size || 1);
    const pumpRows = activeRows.get("pump") ?? [];
    const statusId = this.config.status_entity || readings.get("status")?.entity.entity_id;
    const statusKey = statusId ? "status" : "operation";
    const operation = pumpRows.find(([key]) => key === statusKey)?.[1].entity;
    this.headerStatusKey = statusKey;
    this.operation.hidden = layout !== "overview" || !isAvailable(operation);
    this.operation.textContent = operation ? this.value(operation) : "";
    this.operation.dataset.entityId = operation?.entity_id || "";
    if (operation) this.operation.title = metrics[statusKey][de];
    const modulation = readings.get("modulation")?.entity;
    this.panels.toggleAttribute("data-fan-active", isAvailable(modulation) && Number(modulation.state) > 0);

    const structure = JSON.stringify([
      layout, columns, de, this.operation.hidden ? null : statusKey,
      [...activeRows].map(([group, rows]) => [group, rows.map(([key]) => key)]),
    ]);
    if (structure !== this.structure) {
      this.structure = structure;
      this.renderPanels(activeRows, layout);
    }
    for (const [key, tile] of this.tiles) {
      const { entity } = readings.get(key);
      tile.button.dataset.entityId = entity.entity_id;
      tile.button.toggleAttribute("data-unavailable", !isAvailable(entity));
      const value = this.value(entity);
      if (tile.value.textContent !== value) tile.value.textContent = value;
    }
    this.empty.hidden = activeRows.size > 0;
    this.empty.textContent = readings.size
      ? (de ? "Keine Messwerte ausgewählt." : "No readings selected.")
      : (de ? "Hier erscheinen Messwerte, sobald das Gateway sie liefert." : "Readings appear here when the gateway returns them.");
    const modeId = pumpRows.find(([key]) => key === "operation")?.[1].entity.entity_id;
    this.updateHistory(this.config.history === false ? null : (statusId || modeId), Boolean(statusId));
  }

  value(entity) {
    return isAvailable(entity)
      ? this._hass.formatEntityState?.(entity) ??
        [entity.state, entity.attributes.unit_of_measurement].filter(Boolean).join(" ")
      : "–";
  }

  renderPanels(activeRows, layout) {
    this.panels.replaceChildren();
    this.tiles.clear();
    this.legend.hidden = true;
    const schematic = layout === "overview";
    if (schematic && activeRows.size > 1) {
      const layer = document.createElementNS(svgNS, "svg");
      layer.setAttribute("class", "hv-pipe-layer");
      layer.setAttribute("aria-hidden", "true");
      this.panels.append(layer);
      const labels = this.legend.querySelectorAll("span > span");
      labels[0].textContent = this.locale ? "Vorlauf" : "Flow";
      labels[1].textContent = this.locale ? "Rücklauf" : "Return";
    }

    for (const [area, rows] of activeRows) {
      const section = node("section", "hv-panel");
      section.dataset.area = area;
      const [english, german, icon] = groups[area];
      const solar = rows.some(([, reading]) => solarMetrics.has(reading.metric));
      const hasVessel = rows.some(([, reading]) => !solarMetrics.has(reading.metric) || reading.metric === "solar_storage");
      section.toggleAttribute("data-solar-only", area === "storage" && !hasVessel);
      const heading = node("div", "hv-panel-title");
      const symbol = node("ha-icon");
      symbol.setAttribute("icon", area === "storage" && solar && !hasVessel ? "mdi:solar-power" : icon);
      symbol.setAttribute("aria-hidden", "true");
      let title = this.locale ? german : english;
      if (area === "storage") {
        if (!solar) title = this.locale ? "Speicher" : "Storage";
        else if (!hasVessel) title = this.locale ? "Solarthermie" : "Solar thermal";
      }
      heading.append(symbol, node("h3", "", title));
      section.append(heading);

      const circuits = new Set(rows.map(([, reading]) => reading.circuit).filter(Boolean));
      if (schematic || (layout === "compact" && area === "storage" && !hasVessel)) {
        const buffer = rows.some(([, reading]) => ["buffer", "buffer_target"].includes(reading.metric));
        section.append(equipment(area, { solar, hasVessel, buffer, circuits: circuits.size }));
      } else if (layout === "compact") {
        const image = node("img", "hv-compact-art");
        image.alt = "";
        const file = area === "storage" && !solar ? "storage-only" : area;
        image.src = new URL(file + ".jpg", assets);
        section.append(image);
      }

      const pair = node("div", "hv-pair");
      const details = node("div", "hv-rows");
      const firstCircuit = circuits.values().next().value;
      for (const [key, { metric, circuit, entity }] of rows) {
        if (schematic && key === this.headerStatusKey && !this.operation.hidden) continue;
        const button = node("button", "hv-reading");
        button.type = "button";
        button.dataset.entityId = entity.entity_id;
        const value = node("strong");
        button.append(node("span", "", metricLabel(metric, circuit, this.locale)), value);
        button.addEventListener("click", () => this.openEntity(button.dataset.entityId));
        const featured = metrics[metric][3] && (!circuit || circuit === firstCircuit);
        (featured && layout !== "compact" ? pair : details).append(button);
        this.tiles.set(key, { button, value });
      }
      if (pair.childElementCount) section.append(pair);
      if (details.childElementCount) section.append(details);
      this.panels.append(section);
    }
    drawPipes(this.panels, this.legend);
  }

  updateHistory(entityId, isStatus) {
    if (!entityId || !this._hass.callApi) {
      this.historyRecord = undefined;
      this.history.hidden = true;
      return;
    }
    const end = Date.now();
    const previous = this.historyRecord;
    if (previous?.entityId === entityId && end - previous.end < 5 * 60 * 1000) {
      const changed = previous.isStatus !== isStatus || previous.locale !== this.locale;
      previous.isStatus = isStatus;
      if (changed && previous.states) this.renderHistory(previous);
      return;
    }

    const start = end - hours;
    const record = { entityId, start, end, isStatus };
    this.historyRecord = record;
    if (previous?.entityId !== entityId) this.history.hidden = true;
    const params = new URLSearchParams({
      filter_entity_id: entityId, end_time: new Date(end).toISOString(),
      minimal_response: "", no_attributes: "", significant_changes_only: "0",
    });
    const path = "history/period/" + encodeURIComponent(new Date(start).toISOString()) + "?" + params;
    this._hass.callApi("GET", path).then(result => {
      if (this.historyRecord !== record) return;
      record.states = result?.[0] ?? [];
      this.renderHistory(record);
    }).catch(() => {
      if (this.historyRecord === record) this.history.hidden = true;
    });
  }

  renderHistory(record) {
    record.locale = this.locale;
    const states = record.states.map(item => ({
      state: item.state,
      time: Date.parse(item.last_changed || item.last_updated),
    })).filter(item => Number.isFinite(item.time) && item.time <= record.end).sort((a, b) => a.time - b.time);
    const colors = new Map();
    const segments = [];
    const entity = this._hass.states?.[record.entityId];
    const label = state => entity ? this.value({ ...entity, state }) : state;
    for (const [index, item] of states.entries()) {
      if (!isAvailable(item) || !item.state) continue;
      const from = Math.max(record.start, item.time);
      const to = states[index + 1]?.time ?? record.end;
      if (to <= from) continue;
      if (!colors.has(item.state)) colors.set(item.state, historyColors[colors.size % historyColors.length]);
      const segment = node("span");
      segment.style.insetInlineStart = (from - record.start) / hours * 100 + "%";
      segment.style.inlineSize = (to - from) / hours * 100 + "%";
      segment.style.background = colors.get(item.state);
      segment.title = label(item.state);
      segments.push(segment);
    }
    this.history.hidden = !segments.length;
    if (!segments.length) return;
    const title = metrics[record.isStatus ? "status" : "operation"][this.locale] +
      (this.locale ? " · letzte 24 Stunden" : " · last 24 hours");
    this.history.querySelector("h3").textContent = title;
    this.track.setAttribute("aria-label", title);
    this.track.replaceChildren(...segments);
    const time = new Intl.DateTimeFormat(this._hass.locale?.language, {
      hour: "2-digit", minute: "2-digit", timeZone: this._hass.config?.time_zone,
    });
    this.history.querySelector(".hv-history-labels").replaceChildren(
      ...Array.from({ length: 5 }, (_, i) => node("span", "", time.format(record.start + hours * i / 4)))
    );
    this.history.querySelector(".hv-legend").replaceChildren(...Array.from(colors, ([state, color]) => {
      const key = node("span");
      const sample = node("i");
      sample.style.background = color;
      key.append(sample, node("span", "", label(state)));
      return key;
    }));
  }
}


class HovalDashboardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    const locale = language(hass);
    const dark = usesDarkTheme(hass);
    const first = !this._hass;
    this._hass = hass;
    if (first || this.locale !== locale || this.dark !== dark) {
      this.locale = locale;
      this.dark = dark;
      this.render();
    } else if (this.statusPicker?.localName === "ha-entity-picker") {
      this.statusPicker.hass = hass;
    }
  }

  setConfig(config) {
    if (JSON.stringify(this.config) === JSON.stringify(config)) return;
    this.config = config;
    this.render();
  }

  update(changes) {
    this.config = { ...this.config, ...changes };
    this.dispatchEvent(new CustomEvent("config-changed", {
      detail: { config: this.config }, bubbles: true, composed: true,
    }));
  }

  statusEntityPicker(de) {
    const label = de ? "Entität für den Wärmepumpenstatus" : "Heat pump status entity";
    const automatic = de ? "Automatisch" : "Automatic";
    const value = this.config.status_entity || "";
    const selectStatus = entityId => {
      if (entityId !== (this.config.status_entity || "")) this.update({ status_entity: entityId });
    };
    if (this._hass && customElements.get("ha-entity-picker")) {
      const picker = node("ha-entity-picker");
      picker.hass = this._hass;
      picker.label = label;
      picker.placeholder = automatic;
      picker.value = value;
      picker.allowCustomEntity = false;
      picker.addEventListener("value-changed", event => selectStatus(event.detail.value || ""));
      this.statusPicker = picker;
      return picker;
    }

    const select = node("select");
    const entities = Object.entries(this._hass?.states || {}).map(([id, state]) => [
      id, (state.attributes.friendly_name || id) + " · " + id,
    ]).sort((a, b) => a[1].localeCompare(b[1]));
    if (value && !entities.some(([id]) => id === value)) entities.unshift([value, value]);
    select.append(new Option(automatic, ""), ...entities.map(([id, name]) => new Option(name, id)));
    select.value = value;
    select.addEventListener("change", () => selectStatus(select.value));
    const field = node("label");
    field.append(node("span", "", label), select);
    this.statusPicker = select;
    return field;
  }

  render() {
    if (!this.config) return;
    const de = this.locale || 0;
    const style = node("style", "", `
      :host { color: var(--primary-text-color); }
      .fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
      label { display: flex; flex-direction: column; gap: 4px; }
      select, input[type='text'], button {
        font: inherit; color: var(--primary-text-color); background: var(--card-background-color, Canvas);
        border: 1px solid var(--divider-color); border-radius: 6px; padding: 8px; min-width: 0;
      }
      fieldset { margin: 12px 0 0; border: 1px solid var(--divider-color); border-radius: 8px; }
      .check { display: flex; flex-direction: row; align-items: center; gap: 8px; min-height: 32px; }
      .check input { accent-color: var(--primary-color); }
      .area { display: grid; grid-template-columns: 1fr auto auto; align-items: center; gap: 6px; }
      button:disabled { opacity: .42; }
      summary { cursor: pointer; margin-block: 8px; }
      .status-help { margin: 6px 0 0; color: var(--secondary-text-color); font-size: 12px; }
      ${appearanceStyles}
    `);
    const fields = node("div", "fields");
    const title = node("input");
    title.type = "text";
    title.value = this.config.title || "";
    title.addEventListener("input", () => this.update({ title: title.value }));
    const field = (label, input) => {
      const fieldLabel = node("label");
      fieldLabel.append(node("span", "", label), input);
      return fieldLabel;
    };
    fields.append(field(de ? "Kartentitel" : "Card title", title));
    const select = (key, label, values, fallback) => {
      const input = node("select");
      input.append(...Object.entries(values).map(([id, names]) => new Option(names[de], id)));
      const value = String(this.config[key]);
      input.value = Object.hasOwn(values, value) ? value : fallback;
      input.addEventListener("change", () => this.update({ [key]: input.value }));
      fields.append(field(label, input));
    };
    select("layout", de ? "Ansicht" : "Layout", layoutLabels, "overview");
    select("columns", de ? "Spalten" : "Columns", {
      auto: ["Automatic", "Automatisch"], 1: ["One", "Eine"], 2: ["Two", "Zwei"], 3: ["Three", "Drei"],
    }, "auto");
    select("colors", de ? "Farbschema" : "Color scheme", {
      grouped: ["By area", "Je Bereich"], neutral: ["Uniform", "Einheitlich"],
    }, "grouped");

    const checkbox = (text, checked, onChange) => {
      const label = node("label", "check");
      const input = node("input");
      input.type = "checkbox";
      input.checked = checked;
      input.addEventListener("change", () => onChange(input.checked));
      label.append(input, node("span", "", text));
      return label;
    };
    const toggleItem = (key, value, checked) => {
      const items = (this.config[key] || []).filter(item => item !== value);
      this.update({ [key]: checked ? items : [...items, value] });
    };
    const history = node("fieldset");
    history.append(node("legend", "", de ? "Wärmepumpenstatus und Verlauf" : "Heat pump status and history"));
    history.append(this.statusEntityPicker(de), node("p", "status-help", de
      ? "Die ausgewählte Entität liefert den aktuellen Status und den 24-Stunden-Verlauf."
      : "The selected entity provides the current status and the 24-hour timeline."));
    history.append(checkbox(
      de ? "24-Stunden-Verlauf anzeigen" : "Show 24-hour history",
      this.config.history !== false, checked => this.update({ history: checked }),
    ));

    const order = orderGroups(this.config.order);
    const areas = node("fieldset");
    areas.append(node("legend", "", de ? "Bereiche und Reihenfolge" : "Areas and order"));
    for (const [index, group] of order.entries()) {
      const name = groups[group][de];
      const row = node("div", "area");
      row.append(checkbox(name, !this.config.hidden_groups?.includes(group), checked =>
        toggleItem("hidden_groups", group, checked)
      ));
      for (const [step, arrow, action] of [
        [-1, "↑", de ? "nach oben verschieben" : "move up"], [1, "↓", de ? "nach unten verschieben" : "move down"],
      ]) {
        const button = node("button", "", arrow);
        button.type = "button";
        button.setAttribute("aria-label", name + " · " + action);
        const next = index + step;
        button.disabled = next < 0 || next >= order.length;
        button.addEventListener("click", () => {
          const updated = [...order];
          [updated[index], updated[next]] = [updated[next], updated[index]];
          this.update({ order: updated });
          this.render();
          const buttons = this.shadowRoot.querySelectorAll(".area");
          const moved = buttons[next].querySelectorAll("button")[step === -1 ? 0 : 1];
          (moved.disabled ? buttons[next].querySelector("input") : moved).focus();
        });
        row.append(button);
      }
      areas.append(row);
    }

    const values = node("fieldset");
    values.append(node("legend", "", de ? "Messwerte" : "Readings"));
    for (const group of order) {
      const choices = node("details");
      choices.dataset.group = group;
      choices.open = this.shadowRoot.querySelector("details[data-group='" + group + "']")?.open ?? false;
      choices.append(node("summary", "", groups[group][de]));
      for (const metric of metricOrder.filter(key => metrics[key][2] === group)) {
        choices.append(checkbox(metrics[metric][de], !this.config.hidden_metrics?.includes(metric), checked =>
          toggleItem("hidden_metrics", metric, checked)
        ));
      }
      values.append(choices);
    }
    const appearance = appearanceFields(this.config.appearance, overviewColors, de, this.dark,
      settings => this.update({ appearance: settings }));
    this.shadowRoot.replaceChildren(style, fields, appearance, history, areas, values);
  }
}

if (!customElements.get(cardType)) {
  customElements.define(cardType + "-editor", HovalDashboardEditor);
  customElements.define(cardType, HovalDashboardCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: cardType,
    name: "Hoval TopTronic E",
    description: "Live heat pump, storage, and heating circuit readings in three layouts.",
    preview: true,
    documentationURL: "https://github.com/Bene2103/ha-hoval-modbus#dashboard-card",
  });
}
