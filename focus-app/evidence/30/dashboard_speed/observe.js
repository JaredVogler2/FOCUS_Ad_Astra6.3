// Timestamp in the page, independent of Playwright's polling and auto-waits.
(() => {
  performance.setResourceTimingBufferSize(1000);
  const q = selector => document.querySelector(selector);

  function watch(previous = null) {
    const start = previous ? performance.now() : 0;
    const board = location.hash.startsWith("#team-lead");
    const selector = board ? "[data-testid=ranked-actions]" : "[data-testid=performance-jobs]";
    let first;
    let resolve;
    window.sample = new Promise((done, fail) => {
      resolve = done;
      setTimeout(() => fail(new Error("No drawable result within 15s")), 15000);
    });
    function frame() {
      const view = q("#view-host [data-view]");
      if (!view || view === previous) return requestAnimationFrame(frame);
      const rows = view.querySelectorAll(selector + " tbody tr");
      const marker = board ? rows[0] : view.querySelector("[data-testid=period-result] .period-value");
      if (!marker?.checkVisibility()) return requestAnimationFrame(frame);
      // Record after one opportunity for the browser to draw each milestone.
      if (first === undefined) {
        first = null;
        requestAnimationFrame(() => { first = performance.now() - start; });
      }
      if (!rows.length || !rows[0].checkVisibility()) return requestAnimationFrame(frame);
      requestAnimationFrame(() => {
        const complete = performance.now() - start;
        const requests = performance.getEntriesByType("resource");
        if (!previous) requests.push(...performance.getEntriesByType("navigation"));
        const api = requests.filter(r => new URL(r.name).pathname.startsWith("/api/v1/"));
        const sum = (entries, key) => entries.reduce((s, r) => s + r[key], 0);
        resolve({
          useful_ms: +first.toFixed(1), rows_ms: +complete.toFixed(1),
          transfer_bytes: sum(requests, "transferSize"), api_body_bytes: sum(api, "decodedBodySize"),
          requests: requests.length, api_requests: api.length, rows: rows.length,
          dom_elements: document.getElementsByTagName("*").length
        });
      });
    }
    requestAnimationFrame(frame);
  }
  watch();
  addEventListener("click", e => {
    if (e.target.closest('a[href*="job_page=2"]')) {
      performance.clearResourceTimings();
      watch(q("#view-host [data-view]"));
    }
  }, true);
})();
