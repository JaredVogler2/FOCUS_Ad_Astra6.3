// The server owns the catalog. Keep the module allowlist local so that a
// response or fragment can never name executable code.
import {present, TEXT} from "./common.js?v=1";
import * as teamLead from "./team-lead.js?v=1";
import * as management from "./management.js?v=1";
import * as myday from "./myday.js?v=1";
import * as rollups from "./rollups.js?v=1";

const implemented = new Map([
  ["rollups", rollups], ["performance", rollups],
  ["team-lead", teamLead], ["management", management], ["myday", myday], ["mechanic", myday]
]);

function placeholder(view) {
  return {
    async render(host, params, api) {
      const reason = view.withheld ?
        {code: "ECONOMICS_RESTRICTED", next_action: "Your account can still view fleet status."} :
        {
          code: "VIEW_PENDING",
          message: view.group === "Gridiron" ? "Built in stage 28" : TEXT.building,
          next_action: "Open Team Lead or Management to see published assignments and fleet delivery."
        };
      present(host, view.label, {...api.context, status: "blocked", reasons: [reason]});
    }
  };
}

export function registry(views) {
  return new Map(views.map(view => [view.id, implemented.get(view.id) || placeholder(view)]));
}
