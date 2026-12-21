const common = {
  background: ["Card background", "Kartenhintergrund", "#ffffff", "#171e23"],
  text: ["Text", "Text", "#1c292f", "#f1f5f7"],
};

export const overviewColors = {
  ...common,
  pump: ["Heat pump", "Wärmepumpe", "#006860", "#67e6d5"],
  storage: ["Storage and solar", "Speicher und Solar", "#875100", "#ffd074"],
  floor: ["Heating circuits", "Heizkreise", "#6750a4", "#c8b3fb"],
  supply: ["Flow line", "Vorlaufleitung", "#bd510b", "#ff9b57"],
  return: ["Return line", "Rücklaufleitung", "#007698", "#63c8f3"],
};

export const curveColors = {
  ...common,
  text: ["Text", "Text", "#172a30", "#f0f7f8"],
  saved: ["Controller curve", "Reglerkennlinie", "#485e66", "#aebfc6"],
  curve: ["Heating curve", "Heizkennlinie", "#006a61", "#6de1cb"],
  actual: ["Actual flow temperature", "Vorlauf-Isttemperatur", "#a4530c", "#ffad64"],
};

function color(value) {
  return typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value) ? value : undefined;
}

function transparency(settings) {
  const value = settings?.transparency;
  if (Number.isFinite(value)) return Math.max(0, Math.min(100, Math.round(value)));
  return settings?.transparent === true ? 100 : 0;
}

export function usesDarkTheme(hass) {
  return hass.themes?.darkMode ?? matchMedia("(prefers-color-scheme: dark)").matches;
}

function contrast(hex) {
  const [red, green, blue] = hex.slice(1).match(/../g).map(pair => {
    const channel = parseInt(pair, 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.179 ? "#000000" : "#ffffff";
}

export function applyAppearance(card, settings, palette) {
  const percent = transparency(settings);
  card.style.setProperty("--hoval-background-opacity", (100 - percent) + "%");
  card.toggleAttribute("data-transparent-background", percent === 100);
  for (const key of Object.keys(palette)) {
    const value = color(settings?.[key]);
    const property = "--hoval-color-" + key;
    if (value) card.style.setProperty(property, value);
    else card.style.removeProperty(property);
  }
  const curve = color(settings?.curve);
  if (curve) card.style.setProperty("--hoval-color-on-curve", contrast(curve));
  else card.style.removeProperty("--hoval-color-on-curve");
}

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

export const appearanceStyles = `
  .hoval-appearance { margin: 12px 0; min-width: 0; border: 1px solid var(--divider-color);
    border-radius: 8px; padding: 8px 10px 12px; }
  .hoval-appearance .appearance-slider { display: grid; grid-template-columns: minmax(0, 1fr) auto;
    align-items: center; gap: 4px 8px; margin-bottom: 8px; }
  .hoval-appearance .appearance-slider input { grid-column: 1 / -1; width: 100%; margin: 0;
    min-height: 28px; accent-color: var(--primary-color); }
  .hoval-appearance .appearance-slider output { font-variant-numeric: tabular-nums; }
  .hoval-colors { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 210px), 1fr)); gap: 8px 12px; }
  .hoval-color { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 4px 8px; }
  .hoval-color input[type="color"] { box-sizing: border-box; height: 36px; width: 52px; padding: 3px;
    background: var(--card-background-color, Canvas); border: 1px solid var(--divider-color); border-radius: 6px; }
  .hoval-color button { font: inherit; color: var(--primary-text-color); background: var(--card-background-color, Canvas);
    padding: 6px 8px; border: 1px solid var(--divider-color); border-radius: 6px; }
  .hoval-color button:disabled { opacity: .48; }
`;

export function appearanceFields(settings, palette, german, dark, onChange) {
  const current = { ...settings };
  const text = (en, de) => german ? de : en;
  const panel = element("fieldset");
  panel.className = "hoval-appearance";
  const sliderRow = element("div");
  sliderRow.className = "appearance-slider";
  const slider = element("input");
  slider.id = "hoval-background-transparency";
  slider.type = "range";
  slider.min = "0";
  slider.max = "100";
  slider.step = "1";
  slider.value = String(transparency(current));
  const sliderLabel = element("label", text("Background transparency", "Hintergrundtransparenz"));
  sliderLabel.htmlFor = slider.id;
  const amount = element("output");
  amount.setAttribute("for", slider.id);
  const refreshAmount = () => {
    amount.value = slider.value + "%";
    slider.setAttribute("aria-valuetext", amount.value);
  };
  slider.addEventListener("input", refreshAmount);
  slider.addEventListener("change", refreshAmount);
  refreshAmount();
  sliderRow.append(sliderLabel, amount, slider);
  const pickers = element("div");
  pickers.className = "hoval-colors";

  for (const [key, [en, de, light, night]] of Object.entries(palette)) {
    const wrapper = element("div");
    wrapper.className = "hoval-color";
    const label = element("label", text(en, de));
    const input = element("input");
    input.type = "color";
    label.append(input);
    const clear = element("button", text("Default", "Standard"));
    clear.type = "button";
    clear.setAttribute("aria-label", text("Restore default color for " + en, "Standardfarbe wiederherstellen · " + de));
    const refresh = () => {
      input.value = color(current[key]) || (dark ? night : light);
      input.disabled = key === "background" && slider.valueAsNumber === 100;
      clear.disabled = !color(current[key]);
    };
    input.addEventListener("change", () => {
      current[key] = input.value;
      refresh();
      onChange({ ...current });
    });
    clear.addEventListener("click", () => {
      delete current[key];
      refresh();
      onChange({ ...current });
    });
    if (key === "background") {
      slider.addEventListener("input", refresh);
      slider.addEventListener("change", refresh);
    }
    refresh();
    wrapper.append(label, clear);
    pickers.append(wrapper);
  }
  slider.addEventListener("change", () => {
    delete current.transparent;
    current.transparency = slider.valueAsNumber;
    onChange({ ...current });
  });
  panel.append(element("legend", text("Colors and background", "Farben und Hintergrund")), sliderRow, pickers);
  return panel;
}
