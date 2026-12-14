"""Build an offline, synthetic crew decision viewer from audited exact results."""

import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from tools.scoring_lab.joint import Share

from .joint_study import dollars, tenths

HERE = Path(__file__).parent


def render():
    inputs = json.loads((HERE / "loan.json").read_bytes())
    period = json.loads((HERE / "period.json").read_bytes())
    if not inputs["synthetic"] or inputs["approved"] or inputs["aircraft"] != 50:
        raise ValueError("SYNTHETIC_ONLY")
    if not period["synthetic"] or period["adopted"]:
        raise ValueError("SYNTHETIC_ONLY")
    data = {}
    for exp in inputs["experiments"]:
        plan = exp["shared_plan"]
        rows = {}
        for key, choice in exp["outcomes"].items():
            if key != "".join(sorted(key)) or not set(key) <= set("ABCDEF"):
                raise ValueError("INVALID_JOB")
            display = Decimal(choice["display"])
            parts = {k: Share(Fraction(v), Fraction()) for k, v in choice["shares"].items()}
            rows[key] = {
                "score": str(display),
                "premium": dollars(Fraction(choice["extra_cents"])),
                "points": tenths(parts, display),
                "crew": choice["choices"],
            }
        data[exp["transfer_minutes"]] = {
            "plan": plan,
            "fixed": exp["fixed_plan"],
            "rows": rows,
            "order": sorted(rows, key=lambda k: (-Fraction(exp["outcomes"][k]["points"]), k)),
        }
    pairs = period["pairs"]["different_cost"]
    return (
        PAGE.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("<", r"\u003c"))
        .replace("__COUNT__", f"{pairs:,}")
        .replace("__NAIVE__", f"{period['methods']['average']['reversed']:,}")
        .replace("__ROUND__", str(period["methods"]["displayed"]["tied"]))
    )


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>FOCUS · Shared mechanics and fleet points</title>
<style>
*{box-sizing:border-box} :root{--ink:#112c43;--teal:#096a59;--blue:#285594;--dim:#4b6275;--line:#d9e2e8;--paper:#fff}
body{margin:0;background:#f3f6f7;color:var(--ink);font:16px/1.45 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{background:var(--ink);color:#fff}main,.top{max-width:1130px;margin:auto;padding:0 28px}.top,.between{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.top{min-height:60px;font-size:14px}.top b{letter-spacing:.14em;font-size:17px}.top span{color:#b8e6dc}
h1,h2,h3,p{margin:0}h1{font-size:clamp(27px,3.6vw,41px);letter-spacing:-.04em;line-height:1.15;margin:26px 0 9px}
h2{font-size:19px;letter-spacing:-.025em}h3,label,.label{display:block;font-size:13px;font-weight:680;color:var(--dim)}p{color:var(--dim);max-width:88ch}
section{background:white;border:1px solid var(--line);border-radius:14px;padding:22px;min-width:0}
.controls,.layout,.metrics{display:grid;gap:16px}.controls{grid-template-columns:1fr 1.25fr auto;align-items:end;margin-top:22px}
select,button{font:inherit;color:var(--ink);border-radius:7px;border:1px solid #a5b8c6;padding:10px 12px;background:white;cursor:pointer;min-height:44px;max-width:100%}
select{margin-top:5px;width:100%}button{font-size:14px;font-weight:600}button:hover{background:#f0f8fb}
button.primary{color:white;background:var(--ink);border-color:var(--ink)}:focus-visible{outline:3px solid #ce7700;outline-offset:3px}
.buttons{display:flex;gap:8px;flex-wrap:wrap}.layout{grid-template-columns:1.25fr 1fr;margin:16px 0}
.metrics{grid-template-columns:1fr 1fr;gap:6px;border-bottom:1px solid var(--line);padding-bottom:17px;margin-bottom:15px}
strong{display:block;font-size:clamp(24px,3vw,35px);line-height:1.3;letter-spacing:-.04em;color:var(--teal)}
#loss{color:var(--ink)}.hint,.tiny,footer{font-size:14px;line-height:1.5;color:var(--dim)}.hint{margin-top:7px}.tiny{font-size:13px}
.track{display:flex;height:42px;background:#edf1f4;border-radius:6px;overflow:hidden;margin-top:7px}.piece{display:grid;place-items:center;color:white;background:var(--blue);font-weight:650;border-right:1px solid white}
.alt .piece{background:var(--teal)}.track .walk{background:repeating-linear-gradient(120deg,#c1cbd4 0 3px,#e0e6ea 3px 6px);color:var(--ink)}.lane{margin:17px 0 10px}
#plan{color:var(--teal);font-size:14px}.share{display:grid;grid-template-columns:23px 1fr 50px;gap:10px;align-items:center;margin:10px 0;font-size:14px}
.share b:last-child{text-align:right}.bar{background:#edf1f4;height:10px;border-radius:8px;overflow:hidden}.fill{height:100%;background:var(--teal)}
#shares{margin:12px 0}.note{background:#ecf6f3;border-radius:9px;padding:14px;margin-top:17px;font-size:14px;color:#145648}
details{background:white;border:1px solid var(--line);border-radius:12px;padding:16px 22px}summary{cursor:pointer;font-weight:650}details p{margin-top:10px;font-size:14px}
footer{padding:18px 0 30px}#staff{font-size:14px}#crews{min-height:38px}.label{margin-top:9px}
@media(max-width:900px){.controls{grid-template-columns:1fr 1fr}.buttons{grid-column:1/-1}.layout{grid-template-columns:1fr 1fr}}
@media(max-width:720px){.layout,.controls{grid-template-columns:1fr}.top,main{padding:0 14px}section,details{padding:15px}.controls{gap:10px}.top{font-size:12px}.top b{font-size:15px}.metrics{grid-template-columns:1fr 1.35fr}.buttons button{flex-grow:1;font-size:13px}.hint{font-size:13px}h1{margin-top:19px}}
@media(max-width:375px){.metrics{grid-template-columns:1fr}.top{gap:4px}.buttons button{padding:8px}.top span{max-width:65%}}
</style></head><body>
<header><div class="top"><b>FOCUS</b><span>Synthetic study · 50 aircraft</span></div></header>
<main>
<h1>Two mechanics, one fleet score</h1>
<p>Both mechanics have 60 minutes. M1 can do A, B and C. M2 can cover either team. All 50 aircraft share one inspection calendar.</p>
<section class="controls" aria-label="Compare work">
<div><label for="walk">Travel between aircraft</label><select id="walk"><option value="0">No travel time</option><option value="5" selected>5 minutes</option><option value="10">10 minutes</option></select></div>
<div><label for="done">Verified jobs completed</label><select id="done"></select></div>
<div class="buttons"><button id="fixed">Keep separate teams</button><button class="primary" id="best">Use shared plan</button></div>
</section>
<div class="layout">
<section><div class="between"><h2>Mechanic assignments</h2><b id="plan"></b></div>
<p class="hint">Striped segments show travel. Gray space is unused time. Job lengths are standard minutes.</p>
<div id="lanes"></div>
<div id="crews"><label for="staff">Feasible ways to cover this work</label><select id="staff"></select></div>
<div class="note" id="note"></div>
</section>
<section aria-live="polite"><div class="metrics"><div><h3>Joint points</h3><strong id="score"></strong></div><div><h3>Extra fleet penalty</h3><strong id="loss"></strong></div></div>
<h2>How the jobs contributed</h2><div id="shares"></div>
<p class="hint">Each job gets its average contribution across all orders of completed work. These shares add up to the score. They change with the other jobs and are unsuitable for ranking mechanics.</p>
</section></div>
<details><summary>How the score works across jobs and reporting periods</summary>
<p>Within this study, the cheapest feasible fleet outcomes receive the highest point range. Verified output and adherence set the result inside that range using 80% and 20% weights. Unfinished jobs keep their backup slots. Extra penalty measures projected cost above the best shared plan, using per-minute rates after the two-day grace period.</p>
<p>The separate-team button shows the jobs selected when M2 could only do D, E and F. We compare that work against the shared plan. If qualifications or availability change after the plan freezes, hold the comparison for review. Preserve the original performance record.</p>
<p>In a separate test of two independent delivery groups, averaging scores favored higher cost in __NAIVE__ of __COUNT__ comparisons. Scoring the entire period once avoided every reversal. Rounding to tenths hid __ROUND__ differences. Repeated forecasts for the same aircraft require review to prevent double counting.</p>
</details>
<footer>Research only · No live assignments or personnel grades. Costs are conditional estimates. All results are precomputed and available offline.</footer>
</main>
<script>
const data=__DATA__,get=id=>document.getElementById(id),minutes={A:20,B:40,C:30,D:60,E:15,F:10};
function option(el,value,label){el.add(new Option(label,value))}
function write(tag,cls,text,parent){let el=document.createElement(tag);el.className=cls;el.textContent=text;parent.append(el);return el}
function split(jobs){return jobs.split('').join(' + ')||'No jobs'}
function draw(){
 const walk=+get('walk').value,exp=data[walk],key=get('done').value,row=exp.rows[key],crew=row.crew[+get('staff').value];
 get('lanes').replaceChildren();
 for(let person of ['M1','M2']){
  const jobs=crew[person].split(''),load=jobs.reduce((n,j)=>n+minutes[j],0)+walk*Math.max(0,jobs.length-1);
  let lane=write('div','lane'+(person==='M2'?' alt':''),'',get('lanes'));
  let head=write('div','between','',lane);write('b','',person+' · '+split(crew[person]),head);write('span','tiny',load+' / 60 min',head);
  let track=write('div','track','',lane);
  for(let [i,j] of jobs.entries()){
   if(i&&walk){let travel=write('div','walk','',track);travel.style.width=walk*100/60+'%';travel.title=walk+' min travel'}
   let piece=write('div','piece',j,track);piece.style.width=minutes[j]*100/60+'%';piece.title=j+' · '+minutes[j]+' min';
  }
 }
 get('plan').textContent='Shared plan · '+exp.plan;
 get('note').textContent=key===exp.plan?'Both mechanics cover the best shared plan. Any other staffing option for the same verified jobs earns the same score.':key===exp.fixed?'This is the best work mix with separate teams. Try the shared plan to see what M2 can unlock. The comparison assumes M2 was available to both teams before the plan froze.':'The inspection handoff stays at minute 100. Unfinished jobs use reserved later slots. Changing who does a job preserves the score when the same jobs reach inspection on time.';
 get('score').textContent=row.score;get('loss').textContent='$'+row.premium;
 let area=get('shares');area.replaceChildren();
 if(!key)write('p','hint','No verified completions. No points to allocate.',area);
 for(let [job,points] of Object.entries(row.points)){
   let line=write('div','share','',area);write('b','',job,line);
   let base=write('div','bar','',line);write('div','fill','',base).style.width=points+'%';write('b','',points,line);
 }
}
function choose(key){
 get('done').value=key;const exp=data[get('walk').value],row=exp.rows[key],staff=get('staff');
 staff.replaceChildren();row.crew.forEach((c,i)=>option(staff,i,'M1 · '+(c.M1||'idle')+'     /     M2 · '+(c.M2||'idle')));
 staff.disabled=row.crew.length===1;draw()
}
function reset(){
 const exp=data[get('walk').value];get('done').replaceChildren();
 for(let key of exp.order)option(get('done'),key,split(key)+(key===exp.plan?'  (shared plan)':key===exp.fixed?'  (separate teams)':''));
 choose(exp.fixed)
}
get('walk').onchange=reset;get('done').onchange=()=>choose(get('done').value);get('staff').onchange=draw;
get('best').onclick=()=>choose(data[get('walk').value].plan);get('fixed').onclick=()=>choose(data[get('walk').value].fixed);reset()
</script></body></html>
"""


if __name__ == "__main__":
    (HERE / "crew.html").write_text(render(), encoding="utf-8")
