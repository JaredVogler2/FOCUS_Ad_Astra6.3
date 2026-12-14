"""Generate a self-contained two-shift explanation from the archived studies."""

import json
from pathlib import Path

from .credit import report

HERE = Path(__file__).parent


def render():
    archive = json.loads((HERE / "credit.json").read_bytes())
    if report() != archive:
        raise ValueError("STALE_POINTS")
    rows = archive["histories"]
    if len(rows) != 57 or rows[0]["first"] != "BG" or rows[0]["second"] != "AD":
        raise ValueError("UNEXPECTED_HISTORIES")
    data = json.dumps(rows, separators=(",", ":")).replace("<", r"\u003c")
    return TEMPLATE.replace("__HISTORIES__", data)


TEMPLATE = """<!doctype html>
<html lang=en>
<meta charset=utf-8>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>FOCUS • Two shifts, one score</title>
<style>
*{box-sizing:border-box}
:root{--ink:#11283f;--mute:#4b6076;--line:#d6e1e5;--sea:#086858;--fog:#eff4f5;--amber:#905000}
body{background:var(--fog);margin:0;color:var(--ink);font:15px/1.48 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{background:#10283e;color:white}
nav,main{width:min(1088px,92%);margin:auto}
nav,.spread,.share,footer{display:flex;align-items:center;justify-content:space-between;gap:12px}
nav{padding:16px 0;font-weight:650;letter-spacing:.02em}
nav span{display:flex;align-items:center;gap:10px}
nav b{font-size:18px;letter-spacing:.13em}nav small{font-size:13px;color:#90e2ce}
main{padding:32px 0}
h1,h2,p{margin:0}h1{font-size:clamp(28px,4.3vw,44px);letter-spacing:-.048em;line-height:1.12}h2{font-size:19px;letter-spacing:-.025em}
p,footer{color:var(--mute)}
.intro{margin:9px 0 24px;font-size:16px;max-width:72ch}
button,select{font:inherit;color:var(--ink);background:white;border-radius:7px;border:1px solid #a6b9c4;cursor:pointer;min-height:42px;padding:9px 14px}
button{font-weight:600;font-size:14px}
button[aria-pressed=true]{background:#173b53;color:white;border-color:#173b53}
button:hover,select:hover{box-shadow:0 0 0 1px #287c79}
:focus-visible{outline:3px solid #008b72;outline-offset:3px}
.buttons{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 18px}
section{background:white;padding:24px;border:1px solid var(--line);border-radius:14px}
.top,.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.grid{margin-top:18px;align-items:start}
.caption{text-transform:uppercase;color:var(--sea);letter-spacing:.09em;font-weight:750;font-size:12px}
label{display:block;font-size:14px;font-weight:650}
select{display:block;width:100%;margin:8px 0;font-weight:600}
.hint,footer{font-size:13px}.hint{min-height:21px}
#handoff{border-top:1px solid var(--line);padding-top:15px;margin-top:15px;color:var(--ink)}
.score{background:#10374a;border-color:#10374a;color:white}
.score p,.score .caption{color:#c4e7e3}
#score{font-size:62px;letter-spacing:-.06em;line-height:1.28}
.unit{font-size:20px;color:#c4e7e3}
#loss{font-size:29px;letter-spacing:-.04em}
.track{height:14px;background:#315468;border-radius:4px;display:flex;overflow:hidden;margin:6px 0 16px}
.track i{display:block}
#s1{background:#5ed5b6;min-width:0}#s2{background:#91bcff;min-width:0}
#segments{display:flex;gap:20px;flex-wrap:wrap;font-size:14px}
.subhead{padding:17px 0 8px;margin-top:17px;border-top:1px solid #376074}
.subhead span{font-size:13px}
ul{margin:12px 0 0;padding:0;list-style:none}
li{display:grid;grid-template-columns:72px 1fr 44px;align-items:center;gap:10px;font-weight:650;font-size:14px;min-height:32px}
li b{text-align:right}li i{height:12px;display:block;border-radius:3px;background:#396c99}li[data-gate] i{background:#148474}
li div{background:#eef3f5;border-radius:3px}
#description{margin-top:14px}
#wrong{color:var(--amber)}#explain{color:#633c07;background:#fff4df;border-radius:7px;padding:12px;margin:14px 0}
#facts{font-size:14px}
footer{border-top:1px solid #cbd9de;margin-top:24px;padding:16px 0;align-items:start}footer div{max-width:75ch}
@media(max-width:800px){.grid{grid-template-columns:1fr}section{padding:19px}main{padding-top:24px}}
@media(max-width:560px){nav small{font-size:12px}nav b{font-size:15px}.top{grid-template-columns:1fr;gap:12px}nav span{gap:6px}.buttons{gap:6px}button{padding:7px 10px;font-size:13px}.spread,footer{flex-wrap:wrap}.spread{gap:6px}.grid{gap:12px;margin-top:12px}#segments{gap:6px 14px}#score{font-size:52px}.intro{font-size:15px}#loss{font-size:25px}}
</style>
<header><nav><span><svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true"><path fill="#6ce0bf" d="M2 7L30 2 15 30 12 16 2 7Z"/><path fill="#10283e" d="M12 16 24 7 15 21Z"/></svg><b>FOCUS</b></span><small>50 aircraft · Synthetic study</small></nav></header>
<main>
<h1>Two shifts, one score</h1>
<p class=intro>Choose what each crew finished. See how a missed job affects all 50 deliveries when aircraft compete for the same inspection slots.</p>
<div class=buttons aria-label="Examples">
<button id=plan>Complete both plans</button><button id=carry>Miss B in shift 1</button><button id=trade>Substitute E in shift 2</button><button id=gate>Miss the prerequisite</button>
</div>
<section>
<div class=top>
<div><label for=first>Shift 1 · Last 60 minutes</label><select id=first></select><p class=hint>Planned B and G · 60 standard minutes</p></div>
<div><label for=second>Shift 2 · First 80 minutes</label><select id=second></select><p class=hint id=next></p></div>
</div>
<p id=handoff></p>
</section>
<div class=grid>
<div>
<section class=score aria-live=polite>
<div class=caption>Combined performance</div>
<div><strong id=score></strong> <span class=unit>/ 100</span></div>
<div class=track aria-hidden=true><i id=s1></i><i id=s2></i></div>
<div id=segments></div>
<div class="subhead spread"><span>Extra projected fleet penalty</span><strong id=loss></strong></div>
<p id=facts></p>
</section>
<section style="margin-top:16px">
<h2>Count a delayed delivery once</h2>
<p style="margin-top:6px" id=math></p>
<p id=explain></p>
<p class=hint>The original forecast was $558,745.50. Values use exact per-minute rates and round for display. These are projections.</p>
</section>
</div>
<section>
<h2>How the jobs share the score</h2>
<div class=buttons><button id=share>Share joint credit</button><button id=order>Predecessor first</button></div>
<div class="spread hint"><span>Verified work</span><span>Points</span></div>
<ul id=bars></ul>
<div class="spread" style="border-top:1px solid #d6e1e5;margin-top:12px;padding-top:12px"><b>Combined</b><b id=total></b></div>
<p id=description></p>
<p class=hint style="margin-top:14px">The scheduler assigns work. These points explain a completed set of jobs. They carry no fixed value for dispatch or individual performance.</p>
</section>
</div>
<footer><div>One score for the period. Lower fleet penalties take priority. At equal cost, the score rewards verified standard minutes and following the frozen plan. Each aircraft retains its own dependencies.</div><b>57 feasible histories</b></footer>
</main>
<script>
const rows=__HISTORIES__, el=id=>document.getElementById(id), show=(id,str)=>el(id).textContent=str;
const first=el('first'), second=el('second'), presets={plan:['BG','AD'],carry:['G','AD'],trade:['BG','E'],gate:['B','DE']};
let method='shared';
const name=value=>value?value.split('').join(' + '):'No jobs completed';
const mins=value=>[...value].reduce((a,k)=>a+({A:20,B:40,C:30,D:60,E:15,F:10,G:20}[k]),0);
function fill(box,keys,value){
 box.replaceChildren(...Array.from(new Set(keys)).sort().map(k=>new Option(k?name(k)+'  ·  '+mins(k)+' min':name(k),k)));
 box.value=value;
}
function choose(a,b){
 first.value=a;
 const available=rows.filter(r=>r.first===a);
 fill(second,available.map(r=>r.second),b??available[0].next_plan);
 update();
}
function update(){
 const row=rows.find(r=>r.first===first.value&&r.second===second.value),gate=row.first.includes('G');
 for(const [id,[a,b]] of Object.entries(presets))el(id).setAttribute('aria-pressed',a===row.first&&b===row.second);
 el('share').setAttribute('aria-pressed',method==='shared');
 el('order').setAttribute('aria-pressed',method==='ordered');
 show('handoff',gate?'Line 1201  ·  G finished. A can start at the shift boundary.':'Line 1201  ·  G is unfinished. A waits for its reserved backup slot. The second crew receives a revised plan.');
 show('next','Planned '+name(row.next_plan)+' · '+mins(row.next_plan)+' standard minutes');
 show('score',row.period);show('loss','$'+row.loss);
 const parts=row[method].display;
 const byShift=jobs=>[...jobs].reduce((s,k)=>s+Math.round(+parts[k]*10),0)/10;
 const x=byShift(row.first),y=byShift(row.second);
 el('s1').style.width=x+'%';el('s2').style.width=y+'%';
 show('segments','Shift 1 jobs  '+x.toFixed(1)+' pts   ·   Shift 2 jobs  '+y.toFixed(1)+' pts');
 show('facts',row.planned+' of '+row.expected+' planned standard minutes verified, plus '+row.extra+' eligible extra minutes.');
 show('math','Shift 1 added $'+row.first_loss+'. Shift 2 added $'+row.second_loss+'.');
 show('explain',row.first_loss==='0.00'?'No added cost carried over from the first shift. The final increase is $'+row.loss+'.':'Adding both forecasts against the original plan gives $'+row.wrong_sum+'. That counts the first shift’s increase twice.');
 const bars=el('bars');bars.replaceChildren();
 for(const job of row.first+row.second){
  const item=document.createElement('li'),track=document.createElement('div'),bar=document.createElement('i'),value=document.createElement('b');
  if(job==='G'||job==='A')item.setAttribute('data-gate','');
  bar.style.width=parts[job]+'%';track.append(bar);value.textContent=parts[job];
  item.append('Job '+job,track,value);bars.append(item);
 }
 show('total',row.period);
 show('description',!bars.children.length?'No completed jobs to credit.':row.second.includes('A')?(method==='shared'?'G enabled A. The pair earns credit only when both jobs can be verified. Sharing the gain recognizes the work that opened the way for A.':'Every explanation adds G before A. This gives A most of the benefit of completing the pair. The combined score stays the same.'):'The two methods agree because the completed jobs contain no dependent pair. Each bar shows the average contribution to this result.');
}
fill(first,rows.map(r=>r.first),'BG');
first.onchange=()=>choose(first.value);second.onchange=update;
for(const [id,jobs] of Object.entries(presets))el(id).onclick=()=>choose(...jobs);
el('share').onclick=()=>{method='shared';update()};
el('order').onclick=()=>{method='ordered';update()};
choose(...presets.plan);
</script>
</html>
"""


if __name__ == "__main__":
    (HERE / "period.html").write_text(render())
