"""Build an offline explorer of the saved single-mechanic checkpoint experiment."""

import json
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from .joint_study import dollars, tenths

HERE = Path(__file__).parent


def render():
    study = json.loads((HERE / "checkpoints.json").read_bytes())
    source = json.loads((HERE / "slots.json").read_bytes())
    rows = []
    for row in study["rows"]:
        portions = {
            job: SimpleNamespace(points=Fraction(value)) for job, value in row["shares"].items()
        }
        shares = tenths(portions, Fraction(row["display"]))
        rows.append(
            {
                "v": row["verified"],
                "score": row["display"],
                "loss": dollars(Fraction(row["extra_cents"])),
                "points": shares,
                "qa": [source["qa_starts"][i] for i in row["slots"]],
            }
        )
    data = {
        "rows": rows,
        "steps": study["steps"],
        "goal": study["goal"],
        "pair": study["equal_effort"],
        "base": dollars(Fraction(study["best_cents"])),
        "lines": [l["line"] for l in source["lines"]],
    }
    return TEMPLATE.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("<", r"\u003c"))


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>FOCUS · Verified progress</title>
<style>
*{box-sizing:border-box}
:root{--ink:#10283e;--muted:#526678;--green:#006d61;--blue:#315baa;--line:#dce4e8;--amber:#90420b}
body{margin:0;font:15px/1.45 system-ui,sans-serif;color:var(--ink);background:#eff4f5;font-variant-numeric:tabular-nums}
header,.result{background:var(--ink);color:white}
main,.brand{width:min(1080px,94%);margin:auto}
.brand,.row,.choices,.nav,.legend,.key,.pair{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.brand{height:54px;font-weight:800;letter-spacing:2px}
.brand span{margin-left:auto;font-size:13px;color:#d6e4ef;letter-spacing:0;font-weight:500}
main{padding:22px 0 30px}
h1,h2,p{margin:0}
h1{font-size:clamp(25px,3vw,34px);line-height:1.2;letter-spacing:-1px}
h2{font-size:18px;letter-spacing:-.3px}
p,.legend,.key,small,footer,summary{color:var(--muted)}
p{margin-top:5px}
button{font:inherit;font-weight:600;font-size:14px;border:1px solid #cbd7de;color:inherit;background:white;border-radius:8px;min-height:36px;padding:4px 12px;cursor:pointer}
button:hover:enabled{border-color:var(--green);box-shadow:0 0 0 1px var(--green)}
button:focus-visible,summary:focus-visible{outline:3px solid #3184d2;outline-offset:2px}
.choices button[aria-pressed=true],.pick button[aria-pressed=true]{color:white;background:var(--green);border-color:var(--green)}
button:disabled{color:#84919d;background:#f3f5f6;border-color:#edf0f2;cursor:default}
.row{justify-content:space-between}
.choices{margin:18px 0 14px}
.nav{margin-left:auto;gap:12px;font-size:13px}
.nav button{padding:0;width:38px;font-size:18px}
.panels{display:grid;grid-template-columns:1.2fr 1fr;gap:16px}
article,section{border-radius:15px;border:1px solid var(--line);background:white;padding:20px}
.meter{display:flex;margin:13px 0 8px;height:10px;background:#e3e9ed;border-radius:10px;overflow:hidden}
#planned,.dot{background:var(--green)}
#other,.dot.blue{background:var(--blue)}
.legend,.key,footer,details{font-size:13px}
.legend,.key{gap:6px 15px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
.job{display:grid;grid-template-columns:106px 1fr 58px;align-items:center;gap:4px;min-height:49px;border-top:1px solid #e7edf1}
.head{min-height:34px;border:none;font-weight:600;color:var(--muted);font-size:12px;margin-top:6px}
.job>span:last-child{text-align:right}
.letter{display:inline-grid;place-items:center;font-weight:750;width:28px;height:28px;border-radius:7px;margin-right:7px;background:#dff3ee;color:var(--green)}
.off .letter{background:#e8eefc;color:var(--blue)}
.off button[aria-pressed=true]{background:var(--blue);border-color:var(--blue)}
.pick{display:flex;gap:6px}
.pick button{padding:0;width:min(30%,66px)}
.job small{display:inline-block;font-size:13px;line-height:1.25;vertical-align:middle}
.job small span{display:block;font-size:10px;font-weight:600;color:var(--green)}
.off small span{color:var(--blue)}
.points{font-size:16px;font-weight:700}
.help{font-size:13px;margin-top:9px}
.right{display:flex;flex-direction:column;gap:14px}
.result{border:none;padding:24px}
.result p{color:#cddce7;font-size:14px}
.big{font-size:54px;line-height:1.25;color:#77e4cb;letter-spacing:-2px}
.unit{font-size:17px;color:#cadce9}
hr{margin:13px 0 15px;border:0;border-top:1px solid #365064}
#loss{display:block;font-size:30px;letter-spacing:-.7px}
.insight{flex:1}
.insight p{font-size:14px}
.insight b{color:var(--green)}
section{margin-top:16px}
#detail{font-size:14px;margin:10px 0;color:var(--ink)}
#lines{display:grid;grid-template-columns:repeat(10,1fr);gap:6px}
#lines button,.key span{font-size:13px;border:0;border-radius:6px;padding:5px 9px}
#lines button{display:flex;justify-content:center;gap:7px;align-items:center}
.early{color:var(--green);background:#d9f3ec}
.late{color:var(--amber);background:#ffead8}
.same{color:#455d70;background:#edf2f5}
#lines [aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--ink)}
.key{gap:5px}
details{margin-top:15px;max-width:85ch}
summary{font-weight:650;cursor:pointer}
footer{padding:14px 3px}
@media(max-width:940px){
.panels{grid-template-columns:1.1fr 1fr}
article,section,.result{padding:15px}
.job{grid-template-columns:84px 1fr 48px}
#lines{grid-template-columns:repeat(5,1fr)}
}
@media(max-width:780px){
main{width:min(94%,600px);padding-top:16px}
.panels{grid-template-columns:1fr;gap:10px}
.nav{margin:2px auto 0;width:100%;justify-content:center}
.choices{justify-content:center;gap:5px;margin:14px 0 10px}
.choices>button{padding:4px 8px;font-size:13px}
.right{display:contents}
.result{order:-1;display:grid;grid-template-columns:.94fr 1.06fr;grid-template-rows:auto auto auto;grid-auto-flow:column;column-gap:12px;padding:14px;align-items:center}
.result hr{display:none}
.result h2{font-size:clamp(13px,3.5vw,16px)}
.result p{font-size:12px;line-height:1.4;align-self:start}
.big{font-size:clamp(28px,8vw,38px);letter-spacing:-1px}
.unit{font-size:13px}
#loss{font-size:clamp(18px,5.5vw,26px)}
.legend{gap:5px 10px}
}
@media(max-width:470px){
main{width:95%}
body{font-size:14px}
.brand span{font-size:12px}
.job{grid-template-columns:76px 1fr 43px;min-height:46px}
.letter{width:22px;margin-right:4px}
.job small,.head,.legend,.key span{font-size:12px}
article,section{padding:12px}
#lines{gap:4px}
#lines button{font-size:12px;padding:2px;gap:2px}
.choices{display:grid;grid-template-columns:1fr 1fr}
.nav{grid-column:1/-1}
.key span{padding:4px 6px}
h2{font-size:16px}
.pick{gap:4px}
}
</style>
</head>
<body>
<header><div class="brand">
<svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true"><path fill="#6ce0bf" d="M2 7L30 2 15 30 12 16 2 7Z"/><path fill="#10283e" d="M12 16 24 7 15 21Z"/></svg>
FOCUS<span>50 aircraft · Synthetic study</span></div></header>
<main>
<h1>One mechanic, 100 minutes</h1>
<p>Choose verified progress on six jobs. See how one shared inspector changes the fleet forecast and team score.</p>
<div class="choices" aria-label="Compare outcomes">
<button id="cheaper">20 min on B</button><button id="costlier">10 each on C + F</button>
<button id="plan">Frozen plan</button><button id="clear">Clear</button>
<div class="nav"><button id="prev" aria-label="Previous outcome">←</button>
<span id="number"></span><button id="next" aria-label="Next outcome">→</button></div>
</div>
<div class="panels">
<article>
<div class="row"><h2>Verified work</h2><b id="used"></b></div>
<div class="meter" aria-hidden="true"><span id="planned"></span><span id="other"></span></div>
<div class="legend"><span><i class="dot"></i><span id="on"></span></span>
<span><i class="dot blue"></i><span id="off"></span></span><span id="left"></span></div>
<div class="job head"><span>Job · Line</span><span>Standard minutes</span><span>Points</span></div>
<div id="jobs"></div>
<p class="help">Reduce a job to free up time. Each choice marks a safe stopping point. Only verified milestones count.</p>
</article>
<div class="right">
<article class="result" aria-live="polite" aria-atomic="true">
<h2>Candidate team score</h2>
<div><b class="big" id="score"></b><span class="unit"> / 100</span></div>
<p>Job points add up to this score and depend on the mix of work verified.</p>
<hr>
<h2>Extra forecast penalty</h2>
<b id="loss"></b>
<p>Above the frozen plan’s <span id="base"></span> for 50 aircraft in this scenario.</p>
</article>
<article class="insight">
<h2>Why 20 minutes matter</h2>
<p>Try the first two presets. Both finish A and D. Using the last 20 minutes on B instead of splitting them between C and F cuts the forecast penalty by <b id="gap"></b>.</p>
<p>In the first preset, B finishes at minute 560 and takes that inspection immediately. In the second, B finishes at 580 and waits until 600.</p>
</article>
</div>
</div>
<section>
<div class="row"><h2 id="moved"></h2><div class="key"><span class="early" id="earlier"></span><span class="late" id="later"></span><span class="same" id="same"></span></div></div>
<p>Select an aircraft line to compare inspection start times in minutes from noon.</p>
<div id="detail" aria-live="polite"></div>
<div id="lines"></div>
<details><summary>How this experiment works</summary>
<p>Each verified minute removes one minute of later work. Unfinished jobs resume at reserved times without extra setup. One inspector covers 50 aircraft, including 44 other lines. The display shows one minimum-cost assignment per outcome. Ties may allow other inspection times.</p>
<p>The study prices each late delivery by the minute after two full local days following planned CS744 unload. Lower fleet cost always ranks higher here. At the same cost, execution combines 80% verified output and 20% plan adherence, each capped at 100%.</p>
<p>Each job’s share averages its contribution over every order of reviewing the jobs. Multiple milestones on one job stay together. Display rounding keeps the shares equal to the team score.</p>
</details>
</section>
<footer>Offline synthetic experiment only. All outcomes are precomputed. No extra pre-shift run, live dispatch, individual grading or realized savings claim.</footer>
</main>
<script>
"use strict";
const data=__DATA__;
const el=id=>document.getElementById(id), sum=a=>a.reduce((x,y)=>x+y,0);
const byWork=new Map(data.rows.map((r,i)=>[r.v.join(),i]));
const plan=data.rows[byWork.get(data.goal.join())];
const presets={cheaper:data.pair.cheaper,costlier:data.pair.costlier,plan:data.goal,clear:[0,0,0,0,0,0]};
const letters='ABCDEF',buttons=[],lines=[];
let current,selected=1;
el('gap').textContent='$'+data.pair.gap_usd;
el('base').textContent='$'+data.base;
for(const [id,v] of Object.entries(presets)){
  el(id).onclick=()=>{selected=1;show(byWork.get(v.join()))};
}
el('next').onclick=()=>show((current+1)%data.rows.length);
el('prev').onclick=()=>show((current+data.rows.length-1)%data.rows.length);
data.steps.forEach((steps,i)=>{
  const row=document.createElement('div'),k=letters[i];
  row.className='job'+(data.goal[i]?'':' off');
  row.innerHTML='<span><span class="letter">'+k+'</span><small>'+data.lines[i]+'<span>'+(data.goal[i]?'Planned':'Off-plan')+'</span></small></span><div class="pick"></div><span class="points" id="pt'+k+'"></span>';
  el('jobs').append(row);
  for(const mins of [0,...steps]){
    const b=document.createElement('button');
    b.textContent=mins;
    b.setAttribute('aria-label','Job '+k+', '+(data.goal[i]?'planned':'off-plan')+', '+mins+' standard minutes');
    row.querySelector('.pick').append(b);
    b.onclick=()=>{
      const copy=data.rows[current].v.slice();
      copy[i]=mins;
      show(byWork.get(copy.join()));
    };
    buttons.push({b,i,mins});
  }
});
data.lines.forEach((line,i)=>{
  const b=document.createElement('button');
  b.onclick=()=>selectLine(i);
  el('lines').append(b);
  lines.push(b);
});
function selectLine(i){
  lines[selected].setAttribute('aria-pressed','false');
  selected=i;
  lines[i].setAttribute('aria-pressed','true');
  el('detail').textContent=lines[i].title;
}
function show(index){
  current=index;
  const r=data.rows[index],v=r.v,total=sum(v),planned=sum(v.filter((_,i)=>data.goal[i]));
  for(const [id,a] of Object.entries(presets))el(id).setAttribute('aria-pressed',a.join()===v.join());
  el('number').textContent='Outcome '+(index+1)+' of '+data.rows.length;
  el('used').textContent=total+' / 100 min';
  el('planned').style.width=planned+'%';
  el('other').style.width=(total-planned)+'%';
  el('on').textContent=planned+' planned';
  el('off').textContent=(total-planned)+' off-plan';
  el('left').textContent=(100-total)+' available';
  for(const {b,i,mins} of buttons){
    b.disabled=total-v[i]+mins>100;
    b.setAttribute('aria-pressed',v[i]===mins);
  }
  for(const k of letters)el('pt'+k).textContent=r.points[k]??'—';
  el('score').textContent=r.score;
  el('loss').textContent='$'+r.loss;
  let early=0,late=0;
  lines.forEach((b,i)=>{
    const n=data.lines[i],d=r.qa[i]-plan.qa[i];
    if(d>0)late++;
    if(d<0)early++;
    b.className=d<0?'early':d>0?'late':'same';
    b.textContent=n+' '+(d<0?'↑':d>0?'↓':'=');
    b.title='Line '+n+(i<6?' · Job '+letters[i]:'')+' · Frozen '+plan.qa[i]+' → Selected '+r.qa[i]+' · '+
      (d===0?'Unchanged':Math.abs(d)+' min '+(d<0?'earlier':'later'));
    b.setAttribute('aria-label',b.title);
    b.setAttribute('aria-pressed','false');
  });
  el('moved').textContent='Inspection changes · '+(early+late)+' of 50';
  el('earlier').textContent='↑ '+early+' earlier';
  el('later').textContent='↓ '+late+' later';
  el('same').textContent='= '+(50-early-late)+' same';
  selectLine(selected);
}
el('cheaper').click();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    (HERE / "checkpoints.html").write_text(render())
