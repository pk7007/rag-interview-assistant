"""Build the offline Beacon market comparison from the research files."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCOPES = {
    "interview": "Direct · interview",
    "assessment": "Adjacent · assessment",
    "practice": "Adjacent · practice",
}
ALIASES = {
    "exponent": "aced",
    "criteria corp": "criteria",
    "pillar": "jobvite ai interview companion",
}
CORROBORATION = {
    "AIApply": "https://support.aiapply.co/en/articles/15083417-running-and-reviewing-a-mock-interview",
    "ParakeetAI": "https://www.parakeet-ai.com/mock-interview",
    "Bossed.ai": "https://bossed.ai/pricing",
    "Aced": "https://www.tryexponent.com/practice/behavioral-mock-interviews",
}


def collect() -> list[dict]:
    """Retain distinct observations and sources when a product crosses categories."""
    products = {}
    for group, scope in SCOPES.items():
        path = ROOT / "docs" / f"compare-{group}.json"
        for row in json.loads(path.read_text(encoding="utf-8-sig")):
            name = row["name"].strip()
            key = re.sub(r"\s+", " ", name.casefold())
            key = re.sub(r"[^\w]", "", ALIASES.get(key, key))
            source = urlsplit(row["url"])
            if source.scheme != "https" or not source.hostname:
                raise ValueError(f"Invalid source for {name}")
            product = products.setdefault(key, {"name": name, "items": []})
            product["items"].append(
                {
                    **row,
                    "scope": scope,
                    "action": row["decision"].split()[0],
                    "extra": CORROBORATION.get(name),
                }
            )
    return sorted(products.values(), key=lambda product: product["name"].casefold())


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Beacon | Interview market comparison</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#faf9f5;color:#182d34;font:16px/1.5 system-ui,sans-serif}
main,header>div{width:min(1220px,94%);margin:auto}
header{background:#133c42;color:white;padding:34px 0}
header small{letter-spacing:.14em;color:#b0d9cf}
h1{font-size:clamp(2rem,4vw,3.75rem);letter-spacing:-.04em;line-height:1.08;margin:.4em 0}
p{margin:.4em 0;max-width:85ch}
form,.bar{display:flex;align-items:end;gap:12px;flex-wrap:wrap;margin:24px 0 12px}
label{flex:1 1 160px;font-size:14px;font-weight:600}
label:first-child{flex:2 1 235px}
input,select,button{display:block;width:100%;padding:10px;border:1px solid #859899;
background:white;color:inherit;font:inherit;border-radius:5px;margin-top:4px;height:46px}
button{width:auto;cursor:pointer;background:#165754;color:white;padding-inline:18px}
:focus-visible{outline:3px solid #ca6400;outline-offset:3px}
summary{cursor:pointer;color:#075d58;text-decoration:underline}
.bar{justify-content:space-between;align-items:start}
.bar details{max-width:76ch}
h2{font-size:1.25em;background:#deebe6;padding:10px 14px;margin:26px 0 0}
article{display:grid;grid-template-columns:20% 37% 43%;padding:18px 0;
border-bottom:1px solid #ced7d6}
article>*{padding:0 14px;overflow-wrap:anywhere}
h3{margin:0;font-size:1.05em}
small{display:block;color:#4b6267;font-size:13px}
a{color:#075d58;font-size:14px;display:inline-block;margin:6px 14px 0 0}
strong{color:#00634d}
.defer{color:#90411a}
footer{padding:30px 0}
.verdict{display:flex;flex-wrap:wrap;gap:20px;padding:22px 0;border-bottom:1px solid #859899}
.verdict>div{flex:1 1 250px}.verdict b{display:block;font-size:2rem;color:#133c42}
.verdict p{font-size:16px}.verdict details{flex-basis:100%}
@media(max-width:740px){article{display:block}article>*{margin-bottom:10px}}
@media print{form,summary{display:none}article{break-inside:avoid}a:after{content:attr(href)}}
</style></head><body>
<header><div><small>BEACON &nbsp; / &nbsp; RESEARCH &nbsp; / &nbsp; 21 DEC 2026</small>
<h1>Interview market comparison</h1>
<p id="overview"></p>
<p>Prioritize independent panel review, links to evidence and clear scoring criteria.
Defer automated candidate ranking and video capture until their benefits and risks are tested.</p>
</div></header>
<main>
<section class="verdict" aria-label="Build review, 22 December 2026">
<div><b>9 / 10</b><strong>Supervised demo</strong>
<p>Reviewers raised the local demo rating from 7 after mobile testing, independent
score entry and a simulated model outage. Human agreement on AI grades is unknown.</p></div>
<div><b>16 / 19</b><strong>First-result matches</strong>
<p>On separate synthetic queries, answer search missed three paraphrases. It returned
nothing for seven of eight queries with no relevant answer.</p></div>
<div><b>2 reviewers</b><strong>Separate scores retained</strong>
<p>Both saved and reopened scores in Chrome with and without Ollama.
Score first hides feedback until reveal. It is a voluntary display choice.</p></div>
<details><summary>How we scored the demo and chose the changes</summary>
<p>22 December 2026 · Engineering judgment, two points per dimension. Candidate flow
2, panel review 1.75, reliability 1.75, retrieval evidence 1.75 and operations 1.75.
The sample is synthetic and the queue runs in one process.</p>
<p>We chose a short communication exercise so candidates can rehearse the interface
without seeing bank solutions. We prioritized independent score entry over automated
ranking, and evidence review over collecting audio or video.</p>
<p>Open on the project computer while services are running.</p>
<a href="http://127.0.0.1:5173/">Candidate demo</a>
<a href="http://127.0.0.1:5173/panel">Panel sign-in</a>
<a href="http://127.0.0.1:8000/docs">API documentation</a>
</details></section>
<form id="filters">
<label>Search<input type="search" placeholder="Product, feature or recommendation"></label>
<label>Scope<select id="scope"><option value="">All scopes</option></select></label>
<label>Category<select id="category"><option value="">All categories</option></select></label>
<label>Decision<select id="action"><option value="">All decisions</option></select></label>
<button type="reset">Reset</button></form>
<div class="bar"><b id="count" aria-live="polite"></b>
<details><summary>Scope, sources and limitations</summary>
<p>Direct products support employer interviews. Adjacent products cover assessments or
candidate preparation. This selected sample cannot establish market share or demand.</p>
<p>Each product appears under its first matching category, with interview evidence first.
Products spanning categories keep separate observations. Filters apply to each observation.
Adopt means test the idea in Beacon. Keep means retain an existing approach. Defer means
postpone. These judgments concern features, not vendor endorsements.</p>
<p>Sources include vendor descriptions, case studies and competitor comparisons. Some
describe older offerings. Spot checks do not verify every claim or current availability.
Features are reported capabilities. They do not establish effectiveness, accuracy or fairness.
The ParakeetAI comparison page was inaccessible during review. Both affected entries
include additional product sources. Source links require internet access.</p>
</details></div>
<div id="results"></div><footer>Beacon · Interview research</footer></main>
<script type="application/json" id="data">__DATA__</script>
<script>
const $ = id => document.getElementById(id)
const products = JSON.parse($('data').textContent)
const items = products.flatMap(p=>p.items)
const direct = products.filter(p=>p.items.some(i=>i.scope.startsWith('Direct'))).length
$('overview').textContent = products.length+' products · '+direct+' direct · '+
  (products.length-direct)+' adjacent only · '+items.length+' observations'
const form = $('filters')
const fields = Array.from(form.querySelectorAll('select'))
for(const field of fields){
  for(const v of [...new Set(items.map(i=>i[field.id]))].sort())field.add(new Option(v,v))
}
function add(parent, tag, value){
  const node=document.createElement(tag)
  if(value)node.textContent=value
  parent.append(node)
  return node
}
function render(){
  const q=form.querySelector('input').value.trim().toLowerCase()
  const groups=new Map()
  let total=0
  for(const p of products){
    const matches=p.items.filter(i=>fields.every(f=>!f.value||f.value===i[f.id]) &&
      [p.name,i.category,i.feature,i.decision,i.url].join(' ').toLowerCase().includes(q))
    if(!matches.length)continue
    const c=matches[0].category
    if(!groups.has(c))groups.set(c,[])
    groups.get(c).push({name:p.name,matches})
    total++
  }
  $('count').textContent=total+' of '+products.length+' products'
  const out=$('results')
  out.replaceChildren()
  if(!total)add(out,'p','No matches. Try another term or reset the filters.')
  for(const [c,rows] of [...groups].sort(([a],[b])=>a.localeCompare(b))){
    add(out,'h2',c+' · '+rows.length)
    for(const row of rows){
      const card=add(out,'section')
      row.matches.forEach((i,index)=>{
        const line=add(card,'article')
        const title=add(line,'div')
        if(!index)add(title,'h3',row.name)
        add(title,'small',i.scope)
        if(index)add(title,'small',i.category)
        const evidence=add(line,'div',i.feature)
        const links=add(evidence,'div')
        for(const url of [i.extra,i.url].filter(Boolean)){
          const a=add(links,'a',new URL(url).hostname.replace(/^www[.]/,'')+' ↗')
          a.href=url
          a.target='_blank'
          a.rel='noopener noreferrer'
        }
        const decision=add(line,'div')
        add(decision,'strong',i.action).className=i.action.toLowerCase()
        decision.append(i.decision.slice(i.action.length))
      })
    }
  }
}
form.oninput=render
form.onreset=()=>setTimeout(render,0)
form.onsubmit=e=>e.preventDefault()
render()
</script></body></html>"""


if __name__ == "__main__":
    payload = json.dumps(collect(), ensure_ascii=False).replace("<", "\\u003c")
    target = ROOT / "artifacts" / "Beacon-market.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")
