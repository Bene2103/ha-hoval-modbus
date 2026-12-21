const cardType = "hoval-dashboard-card";

const metrics = {
  operation: ["Operating mode", "Betriebsart", "mdi:heat-pump"],
  generator: ["Heat generator", "Wärmeerzeuger", "mdi:thermometer"],
  target: ["Target temperature", "Solltemperatur", "mdi:thermometer-chevron-up"],
  outdoor: ["Outdoor temperature", "Außentemperatur", "mdi:weather-partly-cloudy"],
  hot_water: ["Hot water", "Warmwasser", "mdi:water-thermometer"],
  flow: ["Heating circuit", "Heizkreis", "mdi:radiator"],
  electric_power: ["Electrical power", "Elektrische Leistung", "mdi:lightning-bolt-outline"],
  collector: ["Solar collector", "Solarkollektor", "mdi:solar-power"],
  solar_power: ["Solar output", "Solarleistung", "mdi:sun-wireless-outline"],
  solar_storage: ["Solar storage", "Solarspeicher", "mdi:water-boiler"],
};
const metricOrder = Object.keys(metrics);

function isAvailable(entity) {
  return entity.state !== "unavailable" && entity.state !== "unknown";
}

class HovalDashboardCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { --hoval-accent: var(--primary-color, #007d78); display: block; }
        ha-card { overflow: hidden; }
        .hero {
          display: flex; flex-wrap: wrap; align-items: center; gap: 12px;
          padding: 18px 20px; border-bottom: 1px solid var(--divider-color);
          background: color-mix(in srgb, var(--hoval-accent) 9%, transparent);
        }
        .hero img { inline-size: 46px; block-size: 46px; flex: none; }
        h2 { margin: 0; font-size: 1.25rem; line-height: 1.25; flex: 1 1 160px; }
        select {
          max-inline-size: 100%; color: var(--primary-text-color); font: inherit;
          background: var(--card-background-color, Canvas); border: 1px solid var(--divider-color);
          border-radius: 8px; padding: 6px 8px;
        }
        .metrics {
          padding: 14px; display: grid; gap: 10px;
          grid-template-columns: repeat(auto-fit, minmax(min(100%, 145px), 1fr));
        }
        .metric {
          background: var(--secondary-background-color, transparent);
          color: var(--primary-text-color); border: 1px solid var(--divider-color);
          border-radius: 12px; min-inline-size: 0; text-align: start;
          display: grid; gap: 5px; padding: 12px; cursor: pointer; font: inherit;
        }
        .metric:hover { border-color: var(--hoval-accent); }
        .metric:focus-visible, select:focus-visible { outline: 2px solid var(--hoval-accent); }
        .label { display: flex; align-items: center; gap: 8px; color: var(--secondary-text-color); }
        .label ha-icon { color: var(--hoval-accent); --mdc-icon-size: 18px; flex: none; }
        .value { font-size: 1.3rem; line-height: 1.2; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
        .metric[data-unavailable] .value { color: var(--secondary-text-color); }
        .empty { margin: 0; padding: 16px 20px; color: var(--secondary-text-color); }
        [hidden] { display: none !important; }
      </style>
      <ha-card>
        <header class="hero">
          <img src="/hoval_modbus/icon.png" alt="">
          <h2></h2>
          <select hidden></select>
        </header>
        <div class="metrics" hidden></div>
        <p class="empty" role="status"></p>
      </ha-card>
    `;
    this.titleElement = this.shadowRoot.querySelector("h2");
    this.gatewaySelect = this.shadowRoot.querySelector("select");
    this.grid = this.shadowRoot.querySelector(".metrics");
    this.empty = this.shadowRoot.querySelector(".empty");
    this.tiles = new Map();
    this.gatewaySelect.addEventListener("change", () => {
      this.gatewayId = this.gatewaySelect.value;
      this.renderReadings();
    });
  }

  static getStubConfig() { return {}; }

  setConfig(config) {
    this.config = config;
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this.frame) {
      this.frame = requestAnimationFrame(() => {
        this.frame = undefined;
        this.render();
      });
    }
  }

  getGridOptions() { return { columns: 12, rows: "auto", min_columns: 6 }; }

  getCardSize() { return Math.max(2, 1 + Math.ceil(this.tiles.size / 2) * 2); }

  render() {
    if (!this.config || !this._hass) return;
    const language = this._hass.language || this._hass.locale?.language || "en";
    this.german = language.toLowerCase().startsWith("de");
    this.titleElement.textContent = this.config.title || (this.german ? "Hoval Wärmepumpe" : "Hoval Heat Pump");
    this.gatewaySelect.setAttribute("aria-label", this.german ? "Modbus-Gateway" : "Modbus gateway");

    this.gateways = new Map();
    for (const entity of Object.values(this._hass.states || {})) {
      const { hoval_gateway_id: gatewayId, hoval_gateway_name: gatewayName, hoval_metric: metric,
        hoval_circuit: circuit, hoval_unit: unit } = entity.attributes;
      if (!gatewayId || !Object.hasOwn(metrics, metric)) continue;
      if (!this.gateways.has(gatewayId)) {
        this.gateways.set(gatewayId, { name: gatewayName || gatewayId, readings: new Map() });
      }

      const readings = this.gateways.get(gatewayId).readings;
      const key = circuit ? `${metric}-${circuit}` : metric;
      const previous = readings.get(key);
      if (!previous || (isAvailable(entity) && !isAvailable(previous.entity)) ||
        (isAvailable(entity) === isAvailable(previous.entity) &&
          (unit < previous.unit || (unit === previous.unit && entity.entity_id < previous.entity.entity_id)))) {
        readings.set(key, { metric, circuit, unit, entity });
      }
    }

    const choices = [...this.gateways].map(([id, gateway]) => [id, gateway.name]);
    const signature = JSON.stringify(choices);
    if (signature !== this.gatewaySignature) {
      this.gatewaySignature = signature;
      this.gatewaySelect.replaceChildren(...choices.map(([id, name]) => new Option(name, id)));
    }
    if (!this.gateways.has(this.gatewayId)) this.gatewayId = choices[0]?.[0];
    this.gatewaySelect.hidden = choices.length < 2;
    this.gatewaySelect.value = this.gatewayId || "";
    this.renderReadings();
  }

  renderReadings() {
    const readings = this.gateways.get(this.gatewayId)?.readings ?? new Map();
    const ordered = [...readings].sort(([, a], [, b]) =>
      metricOrder.indexOf(a.metric) - metricOrder.indexOf(b.metric) ||
      (a.circuit || 0) - (b.circuit || 0)
    );
    for (const [key, tile] of this.tiles) {
      if (!readings.has(key)) {
        tile.remove();
        this.tiles.delete(key);
      }
    }

    for (const [index, [key, reading]] of ordered.entries()) {
      const { metric, circuit, entity } = reading;
      const [english, german, icon] = metrics[metric];
      let tile = this.tiles.get(key);
      if (!tile) {
        tile = this.createTile(icon);
        this.tiles.set(key, tile);
      }
      tile.dataset.entityId = entity.entity_id;
      tile.toggleAttribute("data-unavailable", !isAvailable(entity));
      const label = this.german ? german : english;
      const title = circuit ? `${label} ${circuit} · ${this.german ? "Vorlauf" : "Flow"}` : label;
      const value = isAvailable(entity)
        ? this._hass.formatEntityState?.(entity) ?? [entity.state, entity.attributes.unit_of_measurement].filter(Boolean).join(" ")
        : "–";
      if (tile.labelElement.textContent !== title) tile.labelElement.textContent = title;
      if (tile.valueElement.textContent !== value) tile.valueElement.textContent = value;
      if (this.grid.children[index] !== tile) this.grid.insertBefore(tile, this.grid.children[index] ?? null);
    }
    this.grid.hidden = readings.size === 0;
    this.empty.hidden = readings.size > 0;
    this.empty.textContent = this.german
      ? "Die Hoval-Sensoren erscheinen hier, sobald das Gateway Messwerte liefert."
      : "Hoval sensors will appear here when the gateway returns readings.";
  }

  createTile(icon) {
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "metric";
    const label = document.createElement("span");
    label.className = "label";
    const symbol = document.createElement("ha-icon");
    symbol.setAttribute("icon", icon);
    symbol.setAttribute("aria-hidden", "true");
    tile.labelElement = document.createElement("span");
    label.append(symbol, tile.labelElement);
    tile.valueElement = document.createElement("strong");
    tile.valueElement.className = "value";
    tile.append(label, tile.valueElement);
    tile.addEventListener("click", () => this.dispatchEvent(new CustomEvent("hass-more-info", {
      detail: { entityId: tile.dataset.entityId }, bubbles: true, composed: true,
    })));
    return tile;
  }
}

if (!customElements.get(cardType)) {
  customElements.define(cardType, HovalDashboardCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: cardType,
    name: "Hoval TopTronic E",
    description: "Live temperatures, operating mode, and power from your Hoval heat pump.",
    preview: true,
    documentationURL: "https://github.com/Bene2103/ha-hoval-modbus#dashboard-card",
  });
}
