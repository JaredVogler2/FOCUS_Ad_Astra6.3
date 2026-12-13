import {el, label, TEXT} from "./common.js?v=1";
import {panel, table} from "./widgets.js?v=1";

// A certified empty list and absent evidence must never have the same message.
export function records(host, id, title, copy, rows, columns, map) {
  const {card, top} = panel(title, copy);
  if (rows?.length) card.append(table(id, title, columns, rows, map));
  else card.append(el("p", "no-data", rows ? TEXT.empty : "Unknown · evidence unavailable"));
  host.append(card);
  return top;
}

export function scoreText(row) {
  if (row.status === "neutral") return "No score — neutral";
  if (row.score == null || row.status === "unknown") {
    const cause = row.status_reasons?.map(label).join(", ");
    return "No score — unknown" + (cause ? " (" + cause + ")" : "");
  }
  return [row.score, row.grade].filter(Boolean).join(" · ");
}

export function reference(key) {
  if (!key) return TEXT.unknown;
  const value = el("details", "reference");
  value.append(el("summary", null, key.slice(0, 13) + "…"), el("code", null, key));
  return value;
}
