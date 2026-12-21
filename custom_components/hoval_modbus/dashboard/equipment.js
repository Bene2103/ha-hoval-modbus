const svgNS = "http://www.w3.org/2000/svg";

export function equipment(area, { solar, hasVessel, buffer, circuits }) {
  const wrap = document.createElement("div");
  wrap.className = "hv-equipment";
  const graphic = document.createElementNS(svgNS, "svg");
  graphic.setAttribute("viewBox", "0 0 164 108");
  graphic.setAttribute("aria-hidden", "true");
  if (area === "pump") {
    graphic.innerHTML = `
      <defs>
      <linearGradient id="hv-pump-steel" x2="0" y2="1">
      <stop stop-color="var(--hv-hardware-top)"/>
      <stop offset="1" stop-color="var(--hv-hardware-bottom)"/></linearGradient></defs>
      <rect class="hv-base" x="16" y="86" width="130" height="7" rx="3"/>
      <rect class="hv-hardware-face" style="fill:url(#hv-pump-steel)" x="19" y="23" width="124" height="62" rx="9"/>
      <path class="hv-hardware-detail hv-hardware-muted" d="M24 32h113m-43 9v32m7-30h27m-27 8h27m-27 8h27m-27 8h27M36 85v5m91-5v5"/>
      <circle class="hv-hardware-detail hv-hardware-muted" cx="62" cy="52" r="24"/>
      <circle class="hv-base" cx="62" cy="52" r="20"/>
      <g class="hv-fan">
      <path fill="currentColor" d="M62 49c-7-8-4-16 4-16 5 0 8 4 5 9l-6 8c9-3 15 1 13 8-2 6-7 7-11 3l-5-7c-2 10-10 13-15 7-4-5-1-10 5-11Z"/></g>
      <circle class="hv-hardware-face" cx="62" cy="52" r="3.5"/>
      <circle fill="currentColor" cx="130" cy="76" r="2"/>
      <circle class="hv-port hv-outline-warm" cx="143" cy="47" r="3"/>
      <circle class="hv-port hv-outline-cool" cx="143" cy="61" r="3"/>`;
  } else if (area === "storage" && !hasVessel) {
    graphic.innerHTML = `
      <g class="hv-outline-warm">
        <circle class="hv-hardware-face" cx="113" cy="27" r="13"/>
        <path class="hv-hardware-detail" d="M113 9v5m0 26v5m-18-18h5m26 0h5"/>
        <path class="hv-hardware-face" d="M37 39h53l24 44H20z"/>
        <path class="hv-hardware-detail" d="M31 54h67m-74 15h83M52 39l-10 44m28-44 4 44m9-44 17 44"/>
      </g>`;
    wrap.append(graphic);
    return wrap;
  } else if (area === "storage") {
    graphic.innerHTML = `
      <defs>
      <linearGradient id="hv-tank-hot" x2="1" y2="0">
      <stop stop-color="var(--hv-hardware-bottom)"/>
      <stop offset=".52" stop-color="color-mix(in srgb, var(--hv-forward) 28%, var(--hv-panel))"/>
      <stop offset="1" stop-color="var(--hv-hardware-bottom)"/></linearGradient>
      <linearGradient id="hv-tank-cool" x2="1" y2="0">
      <stop stop-color="var(--hv-hardware-bottom)"/>
      <stop offset=".5" stop-color="color-mix(in srgb, var(--hv-return) 29%, var(--hv-panel))"/>
      <stop offset="1" stop-color="var(--hv-hardware-bottom)"/></linearGradient></defs>
      <rect class="hv-base" x="20" y="88" width="119" height="6" rx="3"/>
      <rect class="hv-hardware-face hv-outline-warm" style="fill:url(#hv-tank-hot)" x="33" y="27" width="38" height="61" rx="11"/>
      <ellipse class="hv-hardware-detail hv-outline-warm" cx="52" cy="34" rx="17" ry="5" opacity=".65"/>
      <path class="hv-hardware-detail hv-outline-warm" d="M42 54c5-8 15-8 21 0s-4 9-12 12 4 6 11 1M71 46h14M33 62h-11"/>
      <circle class="hv-port hv-outline-warm" cx="22" cy="62" r="3"/>` +
      (buffer ? `
      <rect class="hv-hardware-face hv-outline-cool" style="fill:url(#hv-tank-cool)" x="85" y="40" width="35" height="48" rx="10"/>
      <ellipse class="hv-hardware-detail hv-outline-cool" cx="102.5" cy="47" rx="15" ry="4" opacity=".65"/>
      <path class="hv-hardware-detail hv-outline-cool" d="M91 63h22m-21 8h20m8 5h17"/>
      <circle class="hv-port hv-outline-cool" cx="137" cy="76" r="3"/>` : "") +
      (solar ? `
      <g class="hv-outline-warm">
      <circle class="hv-hardware-face" cx="128" cy="22" r="10"/>
      <circle class="hv-hardware-detail" cx="128" cy="22" r="3.5"/>
      <path class="hv-hardware-detail" d="M128 14v2m0 12v2m-8-8h2m12 0h2m-14-6 2 2m8 8 2 2m0-12-2 2m-8 8-2 2M117 28H81v9h-8"/></g>` : "");
  } else {
    const second = circuits > 1;
    const coils = `
      <path class="hv-hardware-detail hv-outline-warm" d="M26 25h96a5 5 0 1 1 0 10H49a5 5 0 0 0 0 10h39"/>
      <path class="hv-hardware-detail hv-outline-cool" d="M88 45h45"/>
      <circle class="hv-port hv-outline-warm" cx="26" cy="25" r="2.6"/>
      <circle class="hv-port hv-outline-cool" cx="133" cy="45" r="2.6"/>`;
    graphic.innerHTML = `
      <defs>
      <pattern id="hv-floor-grid" width="13" height="13" patternUnits="userSpaceOnUse">
      <path d="M0 13V0h13" fill="none" stroke="var(--hv-line)" opacity=".55"/></pattern></defs>
      <rect class="hv-base" x="16" y="87" width="132" height="7" rx="3"/>
      <rect class="hv-hardware-face" x="19" y="16" width="126" height="72" rx="7"/>
      <rect x="21" y="18" width="122" height="68" rx="6" fill="url(#hv-floor-grid)"/>
      <path class="hv-hardware-detail hv-hardware-muted" d="M27 52h110"/>` +
      coils + (second ? '<g transform="translate(0 33)">' + coils + '</g>' : "");
  }
  const portPositions = {pump:[19, 143, 47, 61], storage:[22, 137, 46, 76], floor:[19, 145, 27, 79]};
  const [left, right, warm, cool] = portPositions[area];
  for (const [side, x] of [["left", left], ["right", right]]) {
    for (const [type, y] of [["warm", warm], ["cool", cool]]) {
      const port = document.createElementNS(svgNS, "circle");
      port.setAttribute("class", "hv-port hv-outline-" + type);
      port.setAttribute("cx", x);
      port.setAttribute("cy", y);
      port.setAttribute("r", 2);
      port.setAttribute("data-port", side + "-" + type);
      graphic.append(port);
    }
  }
  wrap.append(graphic);
  return wrap;
}

export function drawPipes(panels, legend) {
  const layer = panels.querySelector(".hv-pipe-layer");
  if (!layer) return;
  const bounds = panels.getBoundingClientRect();
  if (!bounds.width || !bounds.height) return;
  layer.setAttribute("viewBox", `0 0 ${bounds.width} ${bounds.height}`);
  layer.replaceChildren();
  const outlet = area => panels.querySelector('[data-area="' + area + '"]:not([data-solar-only]) .hv-equipment svg');
  const chain = ["pump", "storage", "floor"].map(outlet).filter(Boolean);
  for (let index = 1; index < chain.length; index += 1) {
    const from = chain[index - 1].getBoundingClientRect();
    const to = chain[index].getBoundingClientRect();
    const forward = to.left >= from.left;
    const sameRow = Math.abs(to.top - from.top) < 28;
    for (const type of ["warm", "cool"]) {
      const path = document.createElementNS(svgNS, "path");
      const fromSide = sameRow && forward ? "right" : "left";
      const toSide = sameRow && !forward ? "right" : "left";
      const a = chain[index - 1].querySelector('[data-port="' + fromSide + "-" + type + '"]').getBoundingClientRect();
      const b = chain[index].querySelector('[data-port="' + toSide + "-" + type + '"]').getBoundingClientRect();
      const ax = a.left + a.width / 2 - bounds.left;
      const bx = b.left + b.width / 2 - bounds.left;
      const ay = a.top + a.height / 2 - bounds.top;
      const by = b.top + b.height / 2 - bounds.top;
      const lane = type === "warm" ? 6 : 13;
      const middle = (ax + bx) / 2 + (type === "warm" ? -4 : 4);
      path.setAttribute("d", sameRow
        ? ["M", ax, ay, "H", middle, "V", by, "H", bx].join(" ")
        : ["M", ax, ay, "H", lane, "V", by, "H", bx].join(" "));
      path.setAttribute("class", "hv-pipe " + type);
      const backing = path.cloneNode();
      backing.setAttribute("class", "hv-pipe-back");
      layer.append(backing, path);
      const length = path.getTotalLength();
      if (length > 64) {
        const sign = type === "warm" ? 1 : -1;
        const point = path.getPointAtLength(length * .51);
        const ahead = path.getPointAtLength(length * .51 + sign * 2);
        const heading = Math.atan2(ahead.y - point.y, ahead.x - point.x) * 180 / Math.PI;
        const arrow = document.createElementNS(svgNS, "path");
        arrow.setAttribute("class", "hv-flow-arrow " + type);
        arrow.setAttribute("d", "M-4 -3L2 0L-4 3L-2 0Z");
        arrow.setAttribute("transform", "translate(" + point.x + " " + point.y + ") rotate(" + heading + ")");
        layer.append(arrow);
      }
    }
  }
  legend.hidden = chain.length < 2;
}
