import {api, fmtUtcAsSite} from "./core.js?v=1";
import {el, failure, icon, label, stateCard, TEXT} from "./views/common.js?v=1";
import {registry} from "./views/registry.js?v=1";

const main = document.getElementById("main");
const host = document.getElementById("view-host");
const side = document.getElementById("side-nav");
const rail = document.querySelector(".rail");
const drawer = document.getElementById("nav-drawer");
const menu = document.getElementById("menu-toggle");
const bottom = document.querySelector(".bottom-nav");
const tabs = document.querySelector(".view-selector");
const meta = document.getElementById("header-meta");
const switcher = document.querySelector(".switch-layout");
const shell = document.querySelector(".shell");
const narrow = matchMedia("(max-width: 860px)");
const compact = document.documentElement.dataset.layout === "classic";
const more = {id: "more", icon: "more", label: "More"};
let context;
let modules;
let token = 0;
let active;
let collapsed = false;

function navLink(view, type) {
  const node = el("a", type);
  node.dataset.target = view.id;
  node.href = "#" + view.id;
  if (type !== "view-chip") node.append(icon(view.icon));
  node.append(el("span", null, type === "quick-link" ? view.mobile_label || view.label : view.label));
  if (type === "view-chip") {
    node.setAttribute("role", "tab");
    node.setAttribute("aria-controls", host.id);
    node.id = "tab-" + view.id;
  }
  return node;
}

function groupedLinks(views, type) {
  const groups = new Map();
  for (const view of views) {
    if (!groups.has(view.group)) {
      const section = el("section", "nav-group");
      section.append(el("h2", null, view.group));
      groups.set(view.group, section);
    }
    groups.get(view.group).append(navLink(view, type));
  }
  return [...groups.values()];
}

function contextHeader(response) {
  const {data} = response;
  const sourceId = data.source?.run_id;
  const planId = data.plans?.EXECUTABLE?.plan_id;
  const summary = el("details", "header-source");
  const ids = el("div", "publication-ids");
  summary.append(el("summary", null, "Plan details"), ids);
  for (const [name, id] of [["Source", sourceId], ["Plan", planId]]) {
    const item = el("span", null, name + " " + (id || TEXT.unknown));
    item.title = name + " " + (id || TEXT.unknown);
    ids.append(item);
  }
  summary.addEventListener("keydown", event => {
    if (event.key === "Escape") summary.open = false;
  });
  summary.addEventListener("focusout", () => { summary.open = false; });
  const scope = data.scope;
  const scopeText = scope?.teams?.length ? scope.teams.join(", ") : label(scope?.label);
  const scopeName = el("strong", "scope-name", scopeText);
  scopeName.title = scopeText;
  const asOf = fmtUtcAsSite(response.as_of_utc);
  const date = el("span", "as-of", asOf ? "As of " + asOf : "As of time unknown");
  meta.replaceChildren(scopeName, date, summary);
  meta.setAttribute("aria-busy", "false");
}

function navigation(views) {
  side.querySelector(".side-list").replaceChildren(...groupedLinks(views, "nav-link"));
  const quick = views.filter(v => v.mobile_label).sort((a, b) => a.mobile_order - b.mobile_order);
  bottom.replaceChildren(...[...quick, more].map(v => navLink(v, "quick-link")));
  tabs.replaceChildren(...[...views, more].map(v => navLink(v, "view-chip")));
}

function setCurrent(id, hash) {
  for (const link of switcher.querySelectorAll("a")) {
    link.setAttribute("href", link.pathname + "#" + hash);
  }
  for (const link of [...side.querySelectorAll("[data-target]"), ...bottom.children]) {
    if (link.dataset.target === id) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  revealActiveView();
  for (const chip of tabs.children) {
    const selected = chip.dataset.target === id;
    chip.setAttribute("aria-selected", String(selected));
    chip.tabIndex = selected ? 0 : -1;
    if (selected) {
      host.setAttribute("aria-labelledby", chip.id);
    }
  }
}

function revealActiveView() {
  const selected = side.querySelector("[aria-current]");
  if (!selected || !side.clientHeight) return;
  const frame = side.getBoundingClientRect();
  const row = selected.getBoundingClientRect();
  if (row.top < frame.top || row.bottom > frame.bottom) {
    side.scrollTop += row.top - frame.top - side.clientHeight / 2;
  }
}

function revealActiveTab() {
  const chip = tabs.querySelector("[aria-selected=true]");
  if (!chip || !tabs.clientWidth) return;
  if (chip.offsetLeft < tabs.scrollLeft ||
      chip.offsetLeft + chip.offsetWidth > tabs.scrollLeft + tabs.clientWidth) {
    tabs.scrollLeft = chip.offsetLeft - (tabs.clientWidth - chip.offsetWidth) / 2;
  }
}

new ResizeObserver(revealActiveTab).observe(tabs);

function busy(value) {
  for (const target of [host, main]) target.setAttribute("aria-busy", String(value));
}

function swap(container) {
  host.replaceChildren(container);
  busy(false);
  const heading = container.querySelector("h1");
  heading.tabIndex = -1;
  heading.focus({preventScroll: true});
  window.scrollTo(0, 0);
  revealActiveTab();
}

function setNav() {
  if (drawer.open) drawer.close();
  const mobile = narrow.matches;
  (mobile ? drawer : rail).append(side);
  shell.classList.toggle("collapsed", !mobile && collapsed);
  menu.setAttribute("aria-expanded", String(!mobile && !collapsed));
  menu.hidden = compact && !mobile;
}
setNav();
narrow.addEventListener("change", setNav);
menu.addEventListener("click", () => {
  if (narrow.matches) {
    drawer.showModal();
    revealActiveView();
    menu.setAttribute("aria-expanded", "true");
  } else {
    collapsed = !collapsed;
    setNav();
    revealActiveView();
  }
});
drawer.addEventListener("close", () => {
  if (narrow.matches) menu.setAttribute("aria-expanded", "false");
});
drawer.querySelector("button").addEventListener("click", () => drawer.close());
side.addEventListener("click", event => {
  if (drawer.open && event.target.closest("a")) drawer.close();
});

tabs.addEventListener("keydown", event => {
  const list = [...tabs.children];
  const index = list.indexOf(event.target);
  const keys = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: list.length - 1};
  if (event.key === " ") {
    event.preventDefault();
    event.target.click();
  } else if (Object.hasOwn(keys, event.key)) {
    event.preventDefault();
    list[(keys[event.key] + list.length) % list.length].focus();
  }
});

document.querySelector(".skip").addEventListener("click", event => {
  event.preventDefault();
  main.focus();
});

function renderMore(container) {
  container.append(el("h1", null, "All workspaces"));
  const links = el("nav", "more-links");
  links.setAttribute("aria-label", "All workspaces");
  links.append(...groupedLinks(context.data.views, "more-link"));
  container.append(links);
}

async function route() {
  if (!modules) return;
  const mine = ++token;
  active?.abort();
  active = new AbortController();
  const signal = active.signal;
  const hash = location.hash.slice(1);
  const key = hash.split("?")[0];
  const openInbox = !key && modules.has("inbox") &&
    context.data.identity.grants.some(grant => grant === "ME" || grant === "fulfillment");
  const view = key === "more" || modules.has(key) ? key : openInbox ? "inbox" : "team-lead";
  const params = new URLSearchParams(key === view ? hash.slice(key.length + 1) : "");
  const container = el("section", "view");
  container.dataset.view = view;
  const address = key === view ? hash : view;
  if (address !== hash) history.replaceState(null, "", "#" + view);
  busy(true);
  host.replaceChildren(stateCard("loading"));
  const client = {
    context, signal,
    get: (path, timeout) => api(path, {signal: timeout ? AbortSignal.any([signal, timeout]) : signal}),
    post: (path, body) => api(path, {body, signal}),
    refresh: () => signal.aborted ? undefined : boot()
  };
  try {
    if (view === "more") renderMore(container);
    else await modules.get(view).render(container, params, client);
  } catch (error) {
    const title = context.data.views.find(v => v.id === view)?.label || more.label;
    container.replaceChildren(el("h1", null, title), failure(error));
    container.dataset.state = "error";
  }
  if (mine !== token || location.hash !== "#" + address) return;
  // Some views retain pickers when a read fails. Reflect the top-level alert
  // on the view without changing the status for unrelated secondary cards.
  if (!container.dataset.state && container.querySelector(":scope > [role=alert]")) {
    container.dataset.state = "error";
  }
  setCurrent(view, address);
  swap(container);
}

async function boot() {
  const mine = ++token;
  active?.abort();
  modules = null;
  busy(true);
  meta.setAttribute("aria-busy", "true");
  host.replaceChildren(stateCard("loading"));
  const problem = el("div");
  problem.append(el("h1", null, "Scheduling workspace"));
  try {
    const response = await api("context");
    if (mine !== token) return;
    if (!response.data.identity.authenticated) {
      const card = stateCard("blocked", [{code: "UNAUTHENTICATED", message: TEXT.signin}]);
      const login = el("a", "button primary", "Sign in");
      login.href = document.querySelector(".workspace-brand").href;
      card.append(login);
      problem.append(card);
    } else {
      context = response;
      modules = registry(response.data.views);
      contextHeader(response);
      navigation(response.data.views);
      return route();
    }
  } catch (error) {
    problem.append(failure(error));
  }
  if (mine !== token) return;
  navigation([]);
  meta.replaceChildren();
  meta.setAttribute("aria-busy", "false");
  swap(problem);
}

window.addEventListener("hashchange", route);
boot();
