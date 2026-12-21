import {
  role, settings, readouts, l, node, numeric, domain, temperature, detect, circuits, fixedValues, resolve,
  stableOptions, supportedLimits, validRange, curveValid, complete, curveSlope, previewTarget, drawPlot,
} from "./dashboard/heating-curve-model.js";
import { applyAppearance, appearanceFields, appearanceStyles, curveColors, usesDarkTheme } from "./dashboard/appearance.js";

const cardType = "hoval-heating-curve-card";
const css = new URL("./dashboard/heating-curve.css", import.meta.url);

class HovalHeatingCurveCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.shadowRoot.innerHTML = `
      <link rel="stylesheet" href="${css}">
      <ha-card class="hk-card">
        <header class="hk-header">
          <h2></h2>
          <label class="hk-circuit" hidden><span></span><select></select></label>
        </header>
        <p class="hk-empty" role="status" hidden></p>
        <div class="hk-content" hidden>
          <div class="hk-measures" aria-live="polite"></div>
          <figure class="hk-chart">
            <svg data-plot role="img"></svg>
            <p class="hk-missing" hidden></p>
            <figcaption class="hk-legend">
              <span><i class="hk-key hk-key-saved"></i><span data-label="saved"></span></span>
              <span><i class="hk-key hk-key-preview"></i><span data-label="preview"></span></span>
              <span><i class="hk-key hk-key-live"></i><span data-label="actual"></span></span>
            </figcaption>
          </figure>
          <form class="hk-form" novalidate>
            <div class="hk-fields"></div>
            <p class="hk-error" role="alert" hidden></p>
            <footer class="hk-actions">
              <span role="status"></span>
              <div><button type="button" data-discard></button><button type="submit" class="hk-apply"></button></div>
            </footer>
          </form>
          <details class="hk-entities">
            <summary><span data-label="entities"></span><span data-assignment></span></summary>
            <dl class="hk-entity-fields"></dl>
          </details>
        </div>
      </ha-card>`;
    const query = selector => this.shadowRoot.querySelector(selector);
    this.heading = query("h2");
    this.picker = query(".hk-circuit");
    this.circuitSelect = query("select");
    this.empty = query(".hk-empty");
    this.content = query(".hk-content");
    this.plot = query("[data-plot]");
    this.missing = query(".hk-missing");
    this.form = query("form");
    this.error = query(".hk-error");
    this.status = query(".hk-actions [role='status']");
    this.discard = query("[data-discard]");
    this.apply = query("[type='submit']");
    this.drafts = new Map();
    this.measureNodes = new Map();
    this.sourceNodes = new Map();
    this.fields = new Map();
    this.resize = new ResizeObserver(() => this.draw());
    this.circuitSelect.addEventListener("change", () => {
      this.active = this.circuitSelect.value;
      this.feedback = undefined;
      this.schedule();
    });
    this.form.addEventListener("submit", event => {
      event.preventDefault();
      void this.save();
    });
    this.discard.addEventListener("click", () => {
      this.drafts.delete(this.active);
      this.feedback = undefined;
      this.render();
    });
    this.buildFields();
  }

  static getStubConfig() { return {}; }

  static getConfigElement() { return document.createElement(cardType + "-editor"); }

  setConfig(config) {
    if (JSON.stringify(this.config) === JSON.stringify(config)) return;
    if (this.config?.circuit !== config.circuit) this.active = config.circuit;
    this.config = config;
    applyAppearance(this, config.appearance, curveColors);
    this.schedule();
  }

  set hass(hass) {
    this._hass = hass;
    this.schedule();
  }

  connectedCallback() {
    this.resize.observe(this.plot);
    this.schedule();
  }

  disconnectedCallback() {
    this.resize.disconnect();
    cancelAnimationFrame(this.frame);
    this.frame = undefined;
  }

  getGridOptions() { return {columns:12,rows:"auto",min_columns:6}; }

  getCardSize() { return 9; }

  schedule() {
    if (!this.isConnected || this.frame !== undefined) return;
    this.frame = requestAnimationFrame(() => { this.frame = undefined; this.render(); });
  }

  text(en,de) { return l(this._hass,en,de); }

  format(value) {
    return Number.isFinite(value) ? this.formatter.format(value) + " °C" : "–";
  }

  buildFields() {
    const metrics = this.shadowRoot.querySelector(".hk-measures");
    for (const key of [...readouts,"estimate","slope"]) {
      const row = node("div"), title = node("span"), value = node("strong");
      row.append(title,value);
      metrics.append(row);
      this.measureNodes.set(key,{title,value});
    }
    const fields = this.form.querySelector(".hk-fields");
    for (const keys of [["cold_out","cold_flow"],["warm_out","warm_flow"],["limit"]]) {
      const section = node("fieldset");
      const legend = node("legend");
      section.append(legend);
      for (const key of keys) {
        const wrapper = node("label");
        const title = node("span"), input = node("input"), unit = node("span"), output = node("output");
        input.type = "number";
        const entry = node("span","hk-input");
        entry.append(input,unit);
        wrapper.append(title,entry,output);
        section.append(wrapper);
        input.addEventListener("input", () => this.edit(key,input.valueAsNumber));
        this.fields.set(key,{title,input,entry,unit,output,section,legend});
      }
      fields.append(section);
    }
    const sources = this.shadowRoot.querySelector(".hk-entity-fields");
    for (const key of [...readouts,...settings]) {
      const item = node("div"), title = node("dt"), value = node("dd");
      item.append(title,value);
      sources.append(item);
      this.sourceNodes.set(key,{title,value});
    }
  }

  edit(key,value) {
    const entityId = this.bindings[key];
    const draft = this.drafts.get(this.active) ?? new Map();
    const previous = draft.get(key);
    const base = previous?.id === entityId ? previous.base : numeric(this._hass.states[entityId]);
    if (value === base) draft.delete(key);
    else draft.set(key,{id:entityId,base,value});
    this.drafts.set(this.active,draft);
    this.feedback = undefined;
    this.render();
  }

  render() {
    const hass = this._hass;
    if (!this.config || !hass) return;
    const language = hass.locale?.language || hass.language;
    this.formatter = new Intl.NumberFormat(language, {maximumFractionDigits:1});
    this.style.colorScheme = hass.themes?.darkMode === undefined ? "light dark" : (hass.themes.darkMode ? "dark" : "light");
    this.heading.textContent = this.config.title || this.text("Heating curve","Heizkennlinie");
    this.picker.querySelector("span").textContent = this.text("Heating circuit","Heizkreis");
    const groups = detect(hass);
    const choices = circuits(hass,this.config,groups);
    if (!choices.some(([key]) => key === this.active)) this.active = choices[0]?.[0];
    stableOptions(this.circuitSelect,choices,this.active);
    this.circuitSelect.disabled = this.saving;
    this.picker.hidden = choices.length < 2;
    this.empty.hidden = Boolean(this.active);
    this.empty.textContent = this.text(
      "No heating circuit found. Assign entities or fixed values in the card editor.",
      "Kein Heizkreis gefunden. Im Karteneditor kannst du Entitäten oder feste Werte zuordnen."
    );
    this.content.hidden = !this.active;
    if (!this.active) return;

    this.bindings = resolve(this.config,groups,this.active);
    const fixed = fixedValues(this.config,this.active);
    const changes = this.drafts.get(this.active) ?? new Map();
    for (const [key, pending] of changes) if (pending.id !== this.bindings[key]) changes.delete(key);
    const saved = {}, draft = {};
    let editable = false;
    for (const [key,field] of this.fields) {
      const id = this.bindings[key];
      const state = hass.states[id];
      const raw = numeric(state);
      const pending = changes.get(key);
      const value = pending ? pending.value : raw;
      saved[key] = fixed[key] ?? temperature(raw,state);
      draft[key] = fixed[key] ?? temperature(value,state);
      const writable = supportedLimits(state,id);
      editable ||= writable;
      field.title.textContent = key === "limit" ? this.text("Heating limit","Heizgrenze") :
        key.endsWith("_out") ? this.text("Outdoor","Außen") : this.text("Flow","Vorlauf");
      field.legend.textContent = key.startsWith("cold") ? this.text("Design point","Auslegungspunkt") :
        key.startsWith("warm") ? this.text("Base point","Fußpunkt") : this.text("Limit","Begrenzung");
      field.entry.hidden = !writable;
      field.input.disabled = !writable || raw === undefined || Boolean(this.saving);
      field.output.hidden = writable;
      field.output.textContent = this.format(saved[key]);
      if (writable) {
        const { min,max,step,unit_of_measurement:unit } = state.attributes;
        field.input.min = min;
        field.input.max = max;
        field.input.step = step;
        field.unit.textContent = unit || "°C";
        if (field.input.valueAsNumber !== value && (Number.isFinite(value) || !field.input.value)) {
          field.input.value = Number.isFinite(value) ? String(value) : "";
        }
        if (!pending && raw === undefined) field.input.value = "";
      }
    }
    this.form.querySelector(".hk-actions").hidden = !editable;
    this.form.hidden = !settings.some(key => this.bindings[key] || Object.hasOwn(fixed,key));
    const reading = key => {
      const state = hass.states[this.bindings[key]];
      return temperature(numeric(state),state);
    };
    this.curve = {saved,draft,outdoor:reading("outdoor"),actual:reading("actual")};
    const values = {
      outdoor:this.curve.outdoor, actual:this.curve.actual, target:reading("target"),
      estimate:previewTarget(draft,this.curve.outdoor),
    };
    for (const [key,{title,value}] of this.measureNodes) {
      title.textContent = key === "estimate" ? this.text("Flow · linear preview","Vorlauf · lineare Vorschau") :
        this.text(...role[key]);
      if (key !== "slope") value.textContent = this.format(values[key]);
    }
    const slope = curveSlope(draft);
    this.measureNodes.get("slope").value.textContent = Number.isFinite(slope)
      ? new Intl.NumberFormat(language, {maximumFractionDigits:2}).format(slope) : "–";
    const labels = {
      saved:Object.keys(fixed).length ? this.text("Reference curve","Referenzkurve") :
        this.text("Controller settings","Reglereinstellung"),
      preview:this.text("Draft curve","Vorschaukurve"),
      actual:this.text("Actual flow","Vorlauf Ist"),
      entities:this.text("Entities","Entitäten"),
    };
    for (const [key,value] of Object.entries(labels)) {
      this.shadowRoot.querySelector("[data-label=" + key + "]").textContent = value;
    }
    const overrides = this.config.entities?.[this.active] ?? {};
    this.shadowRoot.querySelector("[data-assignment]").textContent = Object.keys(overrides).length || Object.keys(fixed).length
      ? this.text("Manual selections","Manuell angepasst") : this.text("Automatically assigned","Automatisch zugeordnet");
    for (const [key,{title,value}] of this.sourceNodes) {
      title.textContent = this.text(...role[key]);
      value.textContent = Object.hasOwn(fixed,key)
        ? this.text("Fixed value","Fester Wert") + " · " + this.format(fixed[key])
        : this.bindings[key] || "–";
    }
    const issue = this.validate(changes,draft);
    const feedback = this.feedback;
    this.error.hidden = !issue && !feedback?.error;
    this.error.textContent = issue || feedback?.error || "";
    this.status.textContent = this.saving ? this.text("Applying settings…","Einstellungen werden übernommen…") :
      changes.size ? this.text("Unsaved changes","Offene Änderungen") : (feedback?.message || "");
    this.apply.textContent = this.text("Apply settings","Einstellungen übernehmen");
    this.discard.textContent = this.text("Discard","Verwerfen");
    this.apply.disabled = Boolean(this.saving || issue || !changes.size);
    this.discard.disabled = Boolean(this.saving || !changes.size);
    this.draw();
  }

  draw() {
    if (!this.curve) return;
    const {saved,draft,outdoor,actual} = this.curve;
    drawPlot(this.plot,saved,draft,outdoor,actual,this._hass,value => this.format(value));
    this.missing.hidden = complete(saved) || complete(draft);
    this.missing.textContent = curveValid(draft) ? this.text(
      "A curve appears when the outdoor and flow temperatures at both points are available.",
      "Die Kurve erscheint, sobald Außen- und Vorlauftemperatur für beide Punkte verfügbar sind."
    ) : this.text(
      "Check the order of the outdoor and flow temperatures at both points.",
      "Prüfe die Reihenfolge der Außen- und Vorlauftemperaturen an beiden Punkten."
    );
  }

  validate(changes, draft) {
    if (!changes.size) return "";
    const ids = settings.map(key => this.bindings[key]).filter(Boolean);
    if (new Set(ids).size < ids.length) {
      return this.text("Assign separate entities to the different curve settings.","Ordne den Kurveneinstellungen unterschiedliche Entitäten zu.");
    }
    for (const [key,{id,base,value}] of changes) {
      const state = this._hass.states[id];
      if (!supportedLimits(state,id) || numeric(state) === undefined || !validRange(value,state)) {
        return this.text("Check the value and availability for ","Prüfe Wert und Verfügbarkeit für ") + this.text(...role[key]) + ".";
      }
      if (numeric(state) !== base) {
        return this.text("A value changed in Home Assistant. Discard the draft and enter it again.",
          "Ein Wert wurde in Home Assistant geändert. Verwirf den Entwurf und gib ihn erneut ein.");
      }
    }
    return curveValid(draft) ? "" : this.text(
      "Check the order of the outdoor and flow temperatures at both points.",
      "Prüfe die Reihenfolge der Außen- und Vorlauftemperaturen an beiden Punkten."
    );
  }

  async save() {
    const changes = this.drafts.get(this.active);
    if (this.saving || !changes?.size || this.validate(changes,this.curve.draft)) return;
    const queue = [...changes];
    // Order each changed pair so the intermediate setting remains valid.
    for (const [cold,warm,incompatible] of [
      ["cold_out","warm_out",(a,b) => a >= b],
      ["cold_flow","warm_flow",(a,b) => a < b],
    ]) {
      const first = queue.findIndex(([key]) => key === cold);
      const second = queue.findIndex(([key]) => key === warm);
      if (first < 0 || second < 0) continue;
      const coldValue = this.curve.draft[cold], warmValue = this.curve.draft[warm];
      const warmOld = this.curve.saved[warm], coldOld = this.curve.saved[cold];
      if ((first < second && incompatible(coldValue,warmOld)) ||
        (second < first && incompatible(coldOld,warmValue))) {
        [queue[first],queue[second]] = [queue[second],queue[first]];
      }
    }
    this.saving = true;
    this.feedback = undefined;
    this.render();
    let count = 0;
    try {
      for (const [key,{id,base,value}] of queue) {
        const current = this._hass.states[id];
        if (this.bindings[key] !== id || !supportedLimits(current,id) ||
          numeric(current) !== base || !validRange(value,current)) throw Error(id);
        await this._hass.callService(domain(id),"set_value",{value},{entity_id:id});
        changes.delete(key);
        count += 1;
      }
      this.feedback = {message:this.text("Settings applied","Einstellungen übernommen")};
    } catch {
      const prefix = count === 1 ? this.text("One setting applied. ","Eine Einstellung wurde übernommen. ") :
        count > 1 ? this.text(count + " settings applied. ",count + " Einstellungen wurden übernommen. ") : "";
      this.feedback = {error:prefix + this.text(
        "An update could not be confirmed. Check the current values before retrying.",
        "Eine Änderung konnte nicht bestätigt werden. Prüfe die aktuellen Werte vor einem neuen Versuch."
      )};
    } finally {
      this.saving = false;
      this.render();
    }
  }
}


class HovalHeatingCurveEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
  }

  set hass(hass) {
    this._hass = hass;
    const groups = detect(hass);
    this.dark = usesDarkTheme(hass);
    const signature = JSON.stringify([hass.language, hass.locale?.language, this.dark, ...groups]);
    if (signature !== this.groupsSignature) {
      this.groupsSignature = signature;
      this.groups = groups;
      this.render();
    }
    for (const picker of this.shadowRoot.querySelectorAll("ha-entity-picker")) picker.hass = hass;
  }

  setConfig(config) {
    if (JSON.stringify(this.config) === JSON.stringify(config)) return;
    this.config = config;
    this.render();
  }

  text(en,de) { return l(this._hass,en,de); }

  changeSource(key,source) {
    const entities = {...this.config.entities};
    const fixed_values = {...this.config.fixed_values};
    const bindings = {...entities[this.active]};
    const fixed = {...fixed_values[this.active]};
    const field = this.shadowRoot.querySelector("[data-setting='" + key + "']");
    if (Object.hasOwn(source,"id")) {
      if (source.id) {
        bindings[key] = source.id;
        delete fixed[key];
        const input = field?.querySelector("input[type='number']");
        if (input) input.value = "";
      } else {
        delete bindings[key];
      }
    } else if (Number.isFinite(source.value)) {
      fixed[key] = source.value;
      delete bindings[key];
      const picker = field?.querySelector("[data-entity-picker]");
      if (picker) picker.value = "";
    } else {
      delete fixed[key];
    }
    if (Object.keys(bindings).length) entities[this.active] = bindings;
    else delete entities[this.active];
    if (Object.keys(fixed).length) fixed_values[this.active] = fixed;
    else delete fixed_values[this.active];
    this.update({entities,fixed_values});
  }

  update(changes) {
    this.config = {...this.config,...changes};
    this.dispatchEvent(new CustomEvent("config-changed",{
      detail:{config:this.config},bubbles:true,composed:true,
    }));
  }

  entityPicker(key,value,label) {
    const domains = readouts.includes(key) ? ["sensor","number","input_number"] : ["number","input_number","sensor"];
    if (customElements.get("ha-entity-picker")) {
      const picker = node("ha-entity-picker");
      picker.dataset.entityPicker = "";
      picker.hass = this._hass;
      picker.label = label;
      picker.placeholder = this.text("Automatic","Automatisch");
      picker.value = value || "";
      picker.allowCustomEntity = false;
      picker.includeDomains = domains;
      picker.entityFilter = entity => {
        const id = typeof entity === "string" ? entity : entity?.entity_id;
        const state = entity?.attributes ? entity : this._hass.states[id];
        return state && temperature(0,state) !== undefined;
      };
      picker.addEventListener("value-changed",event => {
        const selected = event.detail.value || "";
        if (selected !== (this.config.entities?.[this.active]?.[key] || "")) {
          this.changeSource(key,{id:selected});
        }
      });
      return picker;
    }

    const wrap = node("label");
    wrap.append(node("span","",label));
    const select = node("select");
    select.dataset.entityPicker = "";
    select.setAttribute("aria-label",label);
    const choices = Object.entries(this._hass.states || {}).filter(([id,state]) =>
      domains.includes(domain(id)) && temperature(0,state) !== undefined &&
      (numeric(state) !== undefined || state.attributes.unit_of_measurement)
    ).map(([id,state]) => [id, (state.attributes.friendly_name || id) + " · " + id])
      .sort((a,b) => a[1].localeCompare(b[1]));
    if (value && !choices.some(([id]) => id === value)) choices.unshift([value,value]);
    stableOptions(select,[["",this.text("Automatic","Automatisch")],...choices],value);
    select.addEventListener("change",() => this.changeSource(key,{id:select.value}));
    wrap.append(select);
    return wrap;
  }

  render() {
    if (!this.config || !this._hass) return;
    const groups = this.groups ?? new Map();
    const choices = circuits(this._hass,this.config,groups,true);
    if (!choices.some(([key]) => key === this.active)) {
      this.active = choices.some(([key]) => key === this.config.circuit) ? this.config.circuit : choices[0]?.[0];
    }
    const select = node("select");
    stableOptions(select,choices,this.active);
    select.addEventListener("change",() => { this.active = select.value; this.render(); });
    const label = node("label");
    label.append(node("span","",this.text("Heating circuit","Heizkreis")),select);
    const text = node("p","help",this.text(
      "For each curve setting, choose an entity or enter a fixed value in °C. Leave both empty for automatic assignment.",
      "Wähle für jeden Kennlinienparameter eine Entität oder gib einen festen Wert in °C ein. Lass beide Felder für die automatische Zuordnung leer."
    ));
    const fields = node("div","fields");
    const fixed = fixedValues(this.config,this.active);
    for (const [key,label] of Object.entries(role)) {
      const group = node("div");
      group.dataset.setting = key;
      const automatic = groups.get(this.active)?.entities[key];
      const labelText = this.text(...label);
      const picker = this.entityPicker(key,this.config.entities?.[this.active]?.[key],labelText);
      const source = node("small","source",this.text("Automatic","Automatisch") + " · " + (automatic || "–"));
      group.append(picker,source);
      if (settings.includes(key)) {
        const fixedLabel = node("label","fixed-value",this.text("Fixed value (°C)","Fester Wert (°C)"));
        const input = node("input");
        input.type = "number";
        input.step = "any";
        input.setAttribute("aria-label",this.text("Fixed value · ","Fester Wert · ") + labelText);
        input.value = fixed[key] ?? "";
        input.addEventListener("change",() => {
          if (input.validity.valid) this.changeSource(key,{value:input.valueAsNumber});
        });
        fixedLabel.append(input);
        group.append(fixedLabel);
      }
      fields.append(group);
    }
    const style = node("style","",`
      :host { color:var(--primary-text-color); font:14px/1.45 system-ui,sans-serif; }
      label { display:grid; gap:4px; }
      .fields { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr)); gap:12px; }
      .fields > div { min-width:0; }
      select, input[type="number"] { min-height:40px; min-width:0; max-width:100%; padding:6px; border:1px solid var(--divider-color);
        border-radius:6px; font:inherit; background:var(--card-background-color,Canvas); color:var(--primary-text-color); }
      .fixed-value { margin-top:5px; font-size:12px; }
      .help,.source { color:var(--secondary-text-color); overflow-wrap:anywhere; }
      .source { display:block; margin-top:3px; }
      ${appearanceStyles}
    `);
    const appearance = appearanceFields(this.config.appearance, curveColors, this.text(false,true), this.dark,
      settings => this.update({appearance:settings}));
    this.shadowRoot.replaceChildren(style,appearance,label,text,fields);
  }
}

if (!customElements.get(cardType)) {
  customElements.define(cardType + "-editor",HovalHeatingCurveEditor);
  customElements.define(cardType,HovalHeatingCurveCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type:cardType,
    name:"Hoval Heating Curve",
    description:"View and adjust Hoval heating curves by heating circuit.",
    preview:true,
    documentationURL:"https://github.com/Bene2103/ha-hoval-modbus#heating-curve-card",
  });
}
