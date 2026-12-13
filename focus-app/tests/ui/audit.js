// Composite the painted backgrounds from the nearest ancestor to the canvas.
// Include overflow content that can be reached by scrolling a table.
() => {
  const failures = new Map(), pairs = new Map();
  const rgb = s => (s.match(/[\d.]+/g) || []).map(Number);
  function composite(a, b) {
    const alpha = a[3] ?? 1;
    return b.map((v,i) => alpha*a[i] + (1-alpha)*v);
  }
  function luminance(rgb) {
    const [r,g,b] = rgb.map(c => c/255).map(c => c<=.04045 ? c/12.92 : ((c+.055)/1.055)**2.4);
    return .2126*r+.7152*g+.0722*b;
  }
  const white = [255,255,255];
  function inspect(el, canvas) {
    const s = getComputedStyle(el);
    if (s.display === "none" || el.hidden || s.visibility === "hidden" || s.opacity === "0" ||
      el.classList.contains("sr-only") || el.matches("option,script,style,title,desc")) return;
    const bg = composite(rgb(s.backgroundColor), canvas);
    const isSvg = el instanceof SVGElement;
    // Inactive controls are exempt from WCAG 1.4.3.
    if (!el.matches(":disabled") && el.getClientRects().length && (
        [...el.childNodes].some(n=>n.nodeType === 3 && n.textContent.trim()) ||
        el.matches("input,textarea,select") && el.value)) {
      const fg = composite(rgb(isSvg ? s.fill : s.color), bg);
      const [high,low] = [luminance(fg),luminance(bg)].sort((a,b)=>b-a);
      const ratio = (high+.05)/(low+.05);
      const large = parseFloat(s.fontSize)>=24 || (parseFloat(s.fontSize)>=18.66 && +s.fontWeight>=700);
      const threshold = large ? 3 : 4.5;
      const pair = [fg.map(Math.round).join(","),bg.map(Math.round).join(","),threshold].join("/");
      const previous = pairs.get(pair);
      pairs.set(pair, {ratio: +ratio.toFixed(3), nodes: (previous?.nodes||0)+1});
      if (!Number.isFinite(ratio) || ratio < threshold)
        failures.set(pair, {pair, ratio, element: el.tagName + "." + el.getAttribute("class"),
          text: (el.textContent || "").trim().slice(0,50)});
    }
    for (const child of el.children) inspect(child, bg);
  }
  inspect(document.documentElement, white);
  const root = document.documentElement;
  const host = document.querySelector("#view-host");
  return {
    overflow: root.scrollWidth - root.clientWidth,
    headings: document.querySelectorAll("h1").length,
    error: host.querySelector('[data-state="error"]')?.textContent.slice(0,200),
    status: host.querySelector("[data-view]")?.dataset.state ?? "ready",
    contrast: Object.fromEntries(pairs), failures: [...failures.values()],
    facts: [...host.querySelectorAll("[data-metric], td[data-value]")].map(el=>el.textContent.trim())
  };
}
