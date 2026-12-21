const role = {
  outdoor: ["Outdoor temperature", "Außentemperatur"],
  actual: ["Actual flow", "Vorlauf Ist"],
  target: ["Controller target", "Vorlauf Soll (Regler)"],
  cold_out: ["Design point · outdoor", "Auslegungspunkt · Außen"],
  cold_flow: ["Design point · flow", "Auslegungspunkt · Vorlauf"],
  warm_out: ["Base point · outdoor", "Fußpunkt · Außen"],
  warm_flow: ["Base point · flow", "Fußpunkt · Vorlauf"],
  limit: ["Heating limit", "Heizgrenze"],
  slope: ["Slope · linear preview", "Steilheit · lineare Vorschau"],
};

const settings = ["cold_out", "cold_flow", "warm_out", "warm_flow", "limit"];
const readouts = ["outdoor", "actual", "target"];
const manual = "manual";

const l = (hass, en, de) =>
  (hass?.language || hass?.locale?.language || "en").toLowerCase().startsWith("de") ? de : en;

function node(tag, name, text) {
  const element = document.createElement(tag);
  if (name) element.className = name;
  if (text !== undefined) element.textContent = text;
  return element;
}

function numeric(state) {
  if (!state?.state || !Number.isFinite(Number(state.state))) return undefined;
  return Number(state.state);
}

function domain(entityId) { return entityId?.split(".")[0]; }

function writable(state, id) {
  if (!state || !["number", "input_number"].includes(domain(id))) return false;
  const { min, max, step } = state.attributes;
  return Number.isFinite(min) && Number.isFinite(max) && Number.isFinite(step) && min < max && step > 0;
}

function temperature(value, state) {
  if (!Number.isFinite(value)) return undefined;
  const unit = state?.attributes?.unit_of_measurement;
  if (unit === "°F") return (value - 32) * 5 / 9;
  return !unit || unit === "°C" ? value : undefined;
}

function detect(hass) {
  const groups = new Map(), outdoor = new Map();
  for (const [id, state] of Object.entries(hass?.states || {})) {
    const { hoval_gateway_id: gateway, hoval_gateway_name: gatewayName, hoval_unit: unit,
      hoval_circuit: circuit, hoval_curve_metric: metric } = state.attributes;
    if (!gateway || !Object.hasOwn(role, metric)) continue;
    if (metric === "outdoor") {
      if (!outdoor.has(gateway)) outdoor.set(gateway, []);
      outdoor.get(gateway).push({ id, state, unit });
      continue;
    }
    if (!Number.isInteger(circuit) || !Number.isInteger(unit)) continue;
    const key = gateway + "/" + unit + "/" + circuit;
    if (!groups.has(key)) groups.set(key, { gateway, gatewayName, unit, circuit, entities: {} });
    const entities = groups.get(key).entities;
    const previous = entities[metric];
    // Choose the writable control over its read-only mirror. Keep its identity
    // stable when a live state temporarily becomes unavailable.
    if (!previous || Number(writable(state,id)) > Number(writable(hass.states[previous],previous)) ||
      (writable(state,id) === writable(hass.states[previous],previous) && id < previous)) {
      entities[metric] = id;
    }
  }
  for (const group of groups.values()) {
    const choices = [...(outdoor.get(group.gateway) || [])].sort((a,b) =>
      Number(numeric(b.state) !== undefined) - Number(numeric(a.state) !== undefined) ||
      Number(b.unit === group.unit) - Number(a.unit === group.unit) || a.unit - b.unit || a.id.localeCompare(b.id)
    );
    if (choices[0]) group.entities.outdoor = choices[0].id;
  }
  return groups;
}

function circuits(hass, config, groups, includeManual = false) {
  const ids = new Set([...groups.keys(), ...Object.keys(config.entities || {}),
    ...Object.keys(config.fixed_values || {}).filter(key => Object.keys(fixedValues(config,key)).length),
  ]);
  if (includeManual) ids.add(manual);
  const known = [...ids].sort((a,b) => {
    const score = key => {
      const fixed = fixedValues(config,key);
      return settings.filter(field =>
        config.entities?.[key]?.[field] || groups.get(key)?.entities[field] || Object.hasOwn(fixed,field)
      ).length;
    };
    return score(b) - score(a) || a.localeCompare(b, undefined, { numeric: true });
  });
  return known.map(key => {
    const group = groups.get(key);
    if (!group && key === manual) return [key, l(hass,"Manual assignment","Manuelle Zuordnung")];
    const [gateway,unit,number] = key.split("/");
    const name = group?.gatewayName || gateway;
    return [key, l(hass,"Circuit ","Heizkreis ") + number + " · " + (name || "") + " · Unit " + unit];
  });
}

function fixedValues(config, circuit) {
  const configured = config.fixed_values?.[circuit] ?? {};
  const entities = config.entities?.[circuit] ?? {};
  return Object.fromEntries(settings.filter(key => !entities[key] && Number.isFinite(configured[key]))
    .map(key => [key,configured[key]]));
}

function resolve(config, groups, circuit) {
  const entities = { ...groups.get(circuit)?.entities, ...config.entities?.[circuit] };
  for (const key of Object.keys(fixedValues(config,circuit))) delete entities[key];
  return entities;
}

function stableOptions(select, choices, selected) {
  const signature = JSON.stringify(choices);
  if (select.signature !== signature) {
    select.signature = signature;
    select.replaceChildren(...choices.map(([value,label]) => new Option(label,value)));
  }
  if (select.value !== selected) select.value = selected || "";
}

function supportedLimits(state, id) {
  return writable(state,id) && temperature(0,state) !== undefined;
}

function validRange(value, state) {
  const { min, max, step } = state.attributes;
  const steps = (value - min) / step;
  return Number.isFinite(value) && value >= min - 1e-8 && value <= max + 1e-8 &&
    Math.abs(steps - Math.round(steps)) < 1e-6;
}

function curveValid(values) {
  return !(Number.isFinite(values.cold_out) && Number.isFinite(values.warm_out) && values.cold_out >= values.warm_out) &&
    !(Number.isFinite(values.cold_flow) && Number.isFinite(values.warm_flow) && values.cold_flow < values.warm_flow);
}

function complete(values) {
  return settings.slice(0,4).every(key => Number.isFinite(values[key])) && curveValid(values);
}

function curveSlope(points) {
  if (!complete(points)) return undefined;
  return (points.cold_flow - points.warm_flow) / (points.warm_out - points.cold_out);
}

function previewTarget(points, outdoor) {
  if (!complete(points) || !Number.isFinite(outdoor) || outdoor < points.cold_out || outdoor > points.warm_out ||
    (Number.isFinite(points.limit) && outdoor >= points.limit)) return undefined;
  const position = (outdoor - points.cold_out) / (points.warm_out - points.cold_out);
  return points.cold_flow + position * (points.warm_flow - points.cold_flow);
}


function drawPlot(plot, saved, draft, outdoor, actual, hass, format) {
  const width = Math.round(plot.getBoundingClientRect().width);
  const height = Math.round(plot.getBoundingClientRect().height);
  if (!width || !height) return;
  const text = (en,de) => l(hass,en,de);
  const colors = name => "var(--hk-" + name + ")";
  const ns = "http://www.w3.org/2000/svg";
  function mark(tag, attrs, value) {
    const element = document.createElementNS(ns,tag);
    for (const [key,data] of Object.entries(attrs)) element.setAttribute(key,data);
    if (value !== undefined) element.textContent = value;
    plot.append(element);
  }
  const line = (x1,y1,x2,y2,stroke,attrs={}) => mark("line",{x1,y1,x2,y2,stroke,...attrs});
  const label = (value,x,y,attrs={}) => mark("text",{x,y,fill:colors("muted"),...attrs},value);
  const observations = [saved,draft].filter(complete);
  const xValues = observations.flatMap(points => [points.cold_out,points.warm_out,points.limit]);
  if (Number.isFinite(outdoor)) xValues.push(outdoor);
  const yValues = observations.flatMap(points => [points.cold_flow,points.warm_flow]);
  if (Number.isFinite(actual)) yValues.push(actual);
  const xMin = Math.floor(Math.min(-20,...xValues.filter(Number.isFinite))/5)*5;
  const xMax = Math.ceil(Math.max(25,...xValues.filter(Number.isFinite))/5)*5 + 2;
  const yMin = Math.floor(Math.min(15,...yValues)/5)*5;
  const yMax = Math.ceil(Math.max(40,...yValues)/5)*5 + 5;
  if (!Number.isFinite(xMax-xMin) || !Number.isFinite(yMax-yMin)) {
    plot.replaceChildren();
    return;
  }
  const left=34,right=width-13,top=24,bottom=height-34;
  const x = value => left+(value-xMin)/(xMax-xMin)*(right-left);
  const y = value => bottom-(value-yMin)/(yMax-yMin)*(bottom-top);
  plot.replaceChildren();
  plot.setAttribute("viewBox",[0,0,width,height].join(" "));
  const region = complete(draft) ? draft : saved;
  const estimate = previewTarget(region,outdoor);
  plot.setAttribute("aria-label", text("Heating curve. Preview target: ","Heizkennlinie. Vorschau-Sollwert: ") + format(estimate));
  if (Number.isFinite(region.limit) && region.limit < xMax) {
    const cutoff = Math.max(left,x(region.limit));
    mark("rect",{x:cutoff,y:top,width:right-cutoff,height:bottom-top,fill:"var(--hk-plot-region, var(--hk-panel))"});
    line(cutoff,top,cutoff,bottom,colors("line"),{"stroke-dasharray":"3 4"});
    if (right-cutoff > 74) label(text("Heating limit","Heizgrenze"),cutoff+5,top+12);
  }
  const yStep = Math.max(5,Math.ceil((yMax-yMin)/35)*5);
  const xStep = Math.max(width < 440 ? 10 : 5,Math.ceil((xMax-xMin)/60)*5);
  for (let tick=Math.ceil(yMin/yStep)*yStep; tick<=yMax; tick+=yStep) {
    line(left,y(tick),right,y(tick),colors("grid"));
    label(tick,left-7,y(tick)+4,{"text-anchor":"end"});
  }
  for (let tick=Math.ceil(xMin/xStep)*xStep; tick<=xMax; tick+=xStep) {
    line(x(tick),top,x(tick),bottom,colors("grid"));
    label(tick,x(tick),bottom+15,{"text-anchor":"middle"});
  }
  line(left,top,left,bottom,colors("line"));
  line(left,bottom,right,bottom,colors("line"));
  label(text("Flow (°C)","Vorlauf (°C)"),left,13);
  label(text("Outdoor temperature (°C)","Außentemperatur (°C)"),(left+right)/2,height-3,{"text-anchor":"middle"});
  if (Number.isFinite(outdoor)) line(x(outdoor),top,x(outdoor),bottom,colors("actual"),{"stroke-dasharray":"3 4","stroke-opacity":".65"});
  for (const [points,tone,style] of [
    [saved,"saved",{"stroke-dasharray":"5 5","stroke-width":2}],
    [draft,"accent",{"stroke-width":2.8}],
  ]) {
    if (complete(points)) {
      line(x(points.cold_out),y(points.cold_flow),x(points.warm_out),y(points.warm_flow),colors(tone),{"stroke-linecap":"round",...style});
    }
  }
  if (complete(region)) {
    mark("circle",{cx:x(region.cold_out),cy:y(region.cold_flow),r:5,fill:colors("accent")});
    mark("circle",{cx:x(region.warm_out),cy:y(region.warm_flow),r:5,fill:colors("bg"),stroke:colors("accent"),"stroke-width":"2.4"});
  }
  if (Number.isFinite(estimate)) mark("circle",{cx:x(outdoor),cy:y(estimate),r:4.2,fill:colors("accent"),stroke:colors("bg"),"stroke-width":"1.5"});
  if (Number.isFinite(actual) && Number.isFinite(outdoor)) mark("circle",{cx:x(outdoor),cy:y(actual),r:4.2,fill:colors("actual"),stroke:colors("bg"),"stroke-width":"1.5"});
}


export { role, settings, readouts, manual, l, node, numeric, domain, writable, temperature, detect, circuits, fixedValues, resolve, stableOptions, supportedLimits, validRange, curveValid, complete, curveSlope, previewTarget, drawPlot };
