"""Build a self-contained, read-only comparison from the synthetic joint study."""

import json
from itertools import product
from pathlib import Path

HERE = Path(__file__).parent


def render(data):
    if (
        data["synthetic"] is not True
        or data["adopted"] is not False
        or data["aircraft"] != 50
        or data["plan"] != "ABD"
        or data["budgets"] != {"T1": 60, "T2": 60}
        or data["minutes"] != {"A": 20, "B": 40, "C": 30, "D": 60, "E": 15, "F": 10}
    ):
        raise ValueError("Expected the synthetic shared QA study")
    menus = data["teams"]
    keys = {a + b for a, b in product(menus["T1"], menus["T2"])}
    if len(keys) != 30 or keys != data["outcomes"].keys():
        raise ValueError("Missing team choices")
    # Embed only the published display fields. All point calculations stay in the study.
    ui = {k: data[k] for k in ("teams", "minutes", "stats")}
    ui["rows"] = {}
    for key, row in data["outcomes"].items():
        item = {k: row[k] for k in ("display", "loss_usd", "separate_usd", "job_points")}
        item["teams"] = {
            k: {field: record[field] for field in ("display", "review")}
            for k, record in row["teams"].items()
        }
        ui["rows"][key] = item
    payload = json.dumps(ui, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return PAGE.replace("__STUDY__", payload.replace("<", r"\u003c"))


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>FOCUS · Two teams, one QA calendar</title>
<style>
*{box-sizing:border-box}
:root{--navy:#122944;--blue:#185ac3;--teal:#087969;--muted:#516680;--hair:#d7e1eb;--orange:#994a08}
body{margin:0;background:#f2f6fa;color:var(--navy);font:14px/1.45 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{background:#fff;border-bottom:1px solid var(--hair)}
main,header>div{max-width:1130px;padding-inline:clamp(14px,3vw,40px);margin:auto}
header>div,.row,.brand,.presets,.job,.outcome,.number{display:flex;align-items:center;gap:10px}
header>div,.row{justify-content:space-between}
header>div{height:64px}
.brand{font-size:17px;font-weight:780;letter-spacing:.09em}
.brand span{color:var(--muted);font-size:13px;font-weight:540;letter-spacing:0;padding-left:14px;margin-left:4px;border-left:1px solid var(--hair)}
.pill{display:inline-block;border-radius:6px;background:#fff1d9;color:#884606;padding:4px 9px;font-weight:650;font-size:12px}
h1,h2,p{margin:0}
h1{font-size:clamp(26px,3.2vw,37px);letter-spacing:-.047em;line-height:1.15;margin:26px 0 7px}
h2{font-size:17px;letter-spacing:-.02em;line-height:1.25}
p,small,.label{color:var(--muted)}
small,.label{font-size:12px}
.presets{margin:21px 0 16px;flex-wrap:wrap;gap:7px}
.presets span{margin-right:5px;font-weight:650;font-size:13px}
button,select{font:inherit;background:white;border:1px solid #aabbd0;color:var(--navy);border-radius:8px;cursor:pointer;min-height:37px}
button{padding:7px 14px;font-size:13px;font-weight:620}
button:hover,select:hover{border-color:var(--blue);color:var(--blue)}
button[aria-pressed=true]{color:#fff;background:var(--blue);border-color:var(--blue)}
button:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #518df0;outline-offset:3px}
.grid{display:grid;grid-template-columns:1fr 1.1fr;gap:16px;grid-template-areas:"work score" "review jobs"}
section,details{background:white;min-width:0;border:1px solid var(--hair);border-radius:15px;padding:20px 22px;box-shadow:0 3px 5px #11264303}
.work{grid-area:work}
.review{grid-area:review}
.jobs{grid-area:jobs}
.team{margin-top:15px}
.team label{font-weight:650}
select{display:block;margin-top:6px;width:100%;min-height:41px;padding:7px 12px;font-weight:550}
.meter{height:5px;border-radius:6px;overflow:hidden;background:#e8eef6;margin-top:8px}
.meter i{display:block;height:100%;background:var(--blue);border-radius:8px}
.team2 .meter i{background:var(--teal)}
.work>p,.jobs>p,.review>p{margin-top:14px;font-size:12px}
.hero{grid-area:score;background:linear-gradient(114deg,#102440,#183d63);border:0;color:white;display:flex;flex-direction:column;justify-content:center;gap:18px}
.hero small,.hero p{color:#c4d6e9}
.hero h2{color:#f9fdff}
.outcome{gap:clamp(15px,2.5vw,34px)}
.ring{display:grid;place-items:center;flex:0 0 131px;height:131px;position:relative}
.ring svg{position:absolute;inset:0;width:100%;height:100%;transform:rotate(-90deg);fill:none;stroke-width:8}
.ring div{text-align:center}
#score,#loss{display:block;font-weight:680;line-height:1.18;letter-spacing:-.045em}
#score{font-size:37px;color:#83efda}
#loss{font-size:clamp(26px,3vw,34px);margin:4px 0 2px}
.warning{border-top:1px solid #ffffff36;padding-top:12px;font-size:13px}
.warning strong{color:white}
.checks{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin:16px 0 11px}
.check{border-radius:9px;padding:11px 13px;background:#edf7f5;color:#066757}
.check.hold{background:#fff3df;color:var(--orange)}
.check b,.check span{display:block}
.check span{font-size:12px;font-weight:610}
.check b{font-size:19px;letter-spacing:-.025em;margin-top:2px}
#why{font-size:13px;margin:0;color:#324962}
#shares{margin:13px 0 0}
.job{min-height:35px;font-size:13px}
.job span:first-child{flex:0 0 100px;font-weight:620}
.job small{font-weight:450;margin-left:6px}
.job .meter{flex:auto;height:9px;margin:0}
.job b{flex:0 0 60px;text-align:right}
details{margin-top:16px;padding-block:15px}
summary{cursor:pointer;font-weight:650;color:var(--blue)}
details p{margin-top:10px;font-size:13px;max-width:95ch}
footer{padding:15px 0 25px;color:var(--muted);font-size:12px}
@media(max-width:790px){
 .grid{grid-template-areas:"score" "work" "review" "jobs";grid-template-columns:1fr;gap:12px}
 main,header>div{max-width:580px}
 .hero{gap:12px}.ring{flex-basis:104px;height:104px}#score{font-size:29px}
 .presets{display:grid;grid-template-columns:1fr 1fr;margin:16px 0 12px}
 .presets span{display:none}
 section,details{padding:16px}
 .team{margin-top:12px}
 header>div{height:54px}
 h1{margin-top:18px}
}
@media(max-width:430px){
 .brand span{display:none}
 .ring{flex-basis:88px;height:88px}#score{font-size:24px}#loss{font-size:23px}
 .hero p,.hero small,.label{font-size:11px}
 .hero h2{font-size:16px}.warning{font-size:12px}
 .check{padding:9px}.check b{font-size:17px}
 .presets button{font-size:12px;padding:6px}
 .job{gap:6px}
}
@media(max-width:360px){
 section{padding:13px}.ring{flex-basis:78px;height:78px}#loss,#score{font-size:21px}
 .outcome{gap:11px}.check b{font-size:15px}.jobs .row{display:block}
}
</style>
</head>
<body>
<header><div>
<div class="brand"><svg width="29" height="29" viewBox="0 0 32 32" aria-hidden="true">
<rect width="32" height="32" rx="8" fill="#195cc6"/><path d="M6 17 26 6 17 26l-2-8z" fill="#fff"/><path d="M15 18 26 6l-9 20z" fill="#75e3d6"/>
</svg>FOCUS<span>Fleet points lab</span></div>
<span class="pill">Synthetic study</span>
</div></header>
<main>
<h1>Two teams, one QA calendar</h1>
<p>Choose the work each team finishes. All 50 aircraft compete for the same inspection slots.</p>
<div class="presets" role="group" aria-label="Example outcomes">
<span>Try a scenario</span>
<button data-first="AB" data-second="D">Original plan</button>
<button data-first="AC" data-second="E">Both teams switch</button>
<button data-first="B" data-second="E">B and E only</button>
<button data-first="" data-second="">No completions</button>
</div>
<div class="grid">
<section class="work">
<div class="row"><h2>Completed jobs</h2><span class="label">100-minute window</span></div>
<div class="team">
<div class="row"><label for="team1">Team 1</label><span class="label">Plan A + B</span></div>
<select name="team1" id="team1"></select>
<div class="meter" aria-hidden="true"><i id="work1"></i></div>
</div>
<div class="team team2">
<div class="row"><label for="team2">Team 2</label><span class="label">Plan D</span></div>
<select name="team2" id="team2"></select>
<div class="meter" aria-hidden="true"><i id="work2"></i></div>
</div>
<p>Each team has 60 labor minutes. Time cannot move between teams. QA starts at minute 100.</p>
</section>
<section class="hero" aria-live="polite">
<div class="row"><h2>Joint score</h2><small>Shared QA · 50 aircraft</small></div>
<div class="outcome">
<div class="ring"><svg viewBox="0 0 110 110" aria-hidden="true"><circle cx="55" cy="55" r="49" stroke="#335370"/>
<circle id="arc" cx="55" cy="55" r="49" pathLength="100" stroke="#76e4ce"/></svg>
<div><b id="score"></b><small>out of 100</small></div></div>
<div><p>Fleet penalty above plan</p><strong id="loss"></strong><small>Projected for all aircraft</small></div>
</div>
<div class="warning"><p>Adding separate estimates gives <strong id="separate"></strong>.</p><p id="contrast"></p></div>
</section>
<section class="review">
<h2>Team review</h2>
<div class="checks">
<div id="status1" class="check"><span>Team 1</span><b id="points1"></b></div>
<div id="status2" class="check"><span>Team 2</span><b id="points2"></b></div>
</div>
<p id="why"></p>
<p>Each team is checked against its own plan. These results cannot be added to get the joint score.</p>
</section>
<section class="jobs">
<div class="row"><h2>Where the points came from</h2><span class="label">Earned share</span></div>
<div id="shares"></div>
<p>Each job’s points depend on what else was completed. The shares add up to the joint score.</p>
</section>
</div>
<details>
<summary>How the study works</summary>
<p>Six ready jobs compete for labor on two teams. Unfinished jobs move to reserved backup times. Each combination uses the same 50 aircraft, deadlines and 56 available inspection slots. The study finds the least costly feasible inspection schedule for each combination.</p>
<p>Lower fleet penalties earn a higher score range. Within a range, verified output counts for 80% and plan adherence for 20%. Each completed job earns its average contribution across every possible order of the completed set.</p>
<p>Each separate estimate changes one team’s work while assuming the other follows its plan. When both teams switch, they can compete for different QA slots. The combined effect can be larger or smaller than the sum of those estimates.</p>
<p id="stats"></p>
</details>
<footer>Offline experiment · Synthetic forecasts only · No personal grades or changes to dispatch</footer>
<noscript>Enable JavaScript to compare the recorded choices offline.</noscript>
</main>
<script id="study" type="application/json">__STUDY__</script>
<script>
"use strict";
const el=id=>document.getElementById(id);
const data=JSON.parse(el("study").textContent);
const set=(id,text)=>{el(id).textContent=text};
const jobs=key=>[...key].join(" + ")||"No jobs";
const presets=document.querySelectorAll(".presets button");
const minutes=key=>[...key].reduce((sum,k)=>sum+data.minutes[k],0);
for(const i of [1,2]){
 const picker=el("team"+i);
 for(const k of data.teams["T"+i]) picker.add(new Option(jobs(k)+" · "+minutes(k)+" of 60 min",k));
 picker.addEventListener("change",show);
}
function pick(a,b){
 el("team1").value=a;el("team2").value=b;show();
}
for(const b of presets)b.addEventListener("click",()=>pick(b.dataset.first,b.dataset.second));
function show(){
 const a=el("team1").value,b=el("team2").value;
 const r=data.rows[a+b];
 for(const button of presets)button.setAttribute("aria-pressed",String(a===button.dataset.first&&b===button.dataset.second));
 set("score",r.display);
 el("arc").setAttribute("stroke-dasharray",r.display+" 100");
 set("loss","$"+r.loss_usd);
 set("separate","$"+r.separate_usd);
 const amount=x=>Number(x.replaceAll(",",""));
 const larger=amount(r.separate_usd)>amount(r.loss_usd);
 set("contrast",r.separate_usd===r.loss_usd?"Both estimates agree for this choice.":
  "That "+(larger?"overstates":"understates")+" the cost because both teams share QA slots.");
 let reason="With these jobs, the shared QA schedule supports both teams’ original priorities.";
 for(const i of [1,2]){
  el("work"+i).style.width=100*minutes(i===1?a:b)/60+"%";
  const t=r.teams["T"+i];
  set("points"+i,t.review?"Withheld":t.display+" / 100");
  el("status"+i).classList.toggle("hold",!!t.review);
  if(t.review==="BETTER_THAN_PLAN")reason="With Team 2 doing "+jobs(b)+", A + C now costs less than A + B across the fleet. Team 1’s original plan is no longer the best choice. Its score needs review.";
  if(t.review==="ORDER_CHANGED")reason="The shared QA slots now favor C over B, reversing Team 1’s original ranking. Team 1’s score needs review.";
 }
 set("why",reason);
 const list=el("shares");list.replaceChildren();
 if(!a&&!b)list.textContent="No work earned points in this window.";
 for(const [k,v] of Object.entries(r.job_points)){
  const row=document.createElement("div"),label=document.createElement("span"),team=document.createElement("small");
  const meter=document.createElement("div"),bar=document.createElement("i"),value=document.createElement("b");
  row.className="job"+(b.includes(k)?" team2":"");
  label.textContent="Job "+k;team.textContent=b.includes(k)?"Team 2":"Team 1";label.append(team);
  meter.className="meter";meter.setAttribute("aria-hidden","true");
  bar.style.width=v+"%";meter.append(bar);
  value.textContent=v+" pts";row.append(label,meter,value);list.append(row);
 }
}
const stats=data.stats;
set("stats","Across 30 combinations, adding separate estimates overstated "+stats.overstated+" outcomes and understated "+stats.understated+". Of 60 team checks, "+stats.retained+" retained their scores. The other checks require review.");
pick("AC","E");
</script>
</body>
</html>
"""


if __name__ == "__main__":
    (HERE / "joint.html").write_text(
        render(json.loads((HERE / "joint.json").read_bytes())), encoding="utf-8"
    )
