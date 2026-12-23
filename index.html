<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HK Financial Crime AI Copilot — Alex Ng</title>
<style>
  :root { color-scheme: light dark; --accent:#0b5cad; }
  body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; margin:0; line-height:1.55; }
  main { max-width: 860px; margin: 0 auto; padding: 32px 20px 64px; }
  h1 { font-size: 1.9rem; margin-bottom: .2rem; }
  .sub { opacity:.8; margin-top:0; }
  section { border:1px solid #8884; border-radius:14px; padding:18px; margin:18px 0; }
  input, button { font: inherit; padding: 9px 12px; border-radius: 9px; border:1px solid #8888; }
  input { width: min(420px, 100%); box-sizing: border-box; }
  button { background: var(--accent); color:#fff; border:none; cursor:pointer; }
  .band { font-weight:700; padding:2px 8px; border-radius:999px; color:#fff; }
  .ESCALATE{background:#b3261e}.REVIEW{background:#e65100}.MONITOR{background:#8d6e00}.CLEAR{background:#2e7d32}
  code { background:#8882; padding:1px 5px; border-radius:5px; }
  footer { opacity:.75; font-size:.92rem; }
</style>
</head>
<body>
<main>
  <h1>HK Financial Crime AI Copilot</h1>
  <p class="sub">Explainable name screening, transaction risk scoring and a cited policy assistant — by <strong>Alex Ng</strong>, Hong Kong. Synthetic data only. Free, no API keys.</p>

  <section>
    <h2>🔎 Name screening</h2>
    <p>Try a Mandarin romanisation against the Cantonese watchlist entry, e.g. <code>Chen Tai Man</code> or <code>Mei Ling Wang</code>.</p>
    <input id="name" value="Chen Tai Man" aria-label="Customer name">
    <button id="screenBtn">Screen</button>
    <div id="screenOut" aria-live="polite"></div>
  </section>

  <section>
    <h2>⚠️ Transaction risk</h2>
    <p>Amount (HK$): <input id="amount" type="number" value="98500" style="width:140px">
       Country: <input id="country" value="MM" style="width:70px">
       Tx in 24h: <input id="velocity" type="number" value="12" style="width:80px">
       <button id="riskBtn">Score</button></p>
    <div id="riskOut" aria-live="polite"></div>
  </section>

  <section>
    <h2>📚 Policy assistant (cited RAG-lite)</h2>
    <input id="question" value="When must a name match be escalated?" aria-label="Policy question">
    <button id="askBtn">Ask</button>
    <div id="askOut" aria-live="polite"></div>
  </section>

  <footer>Portfolio demonstration of method — not a production screening system. Source, tests and design notes are in the GitHub repository.</footer>
</main>
<script>
const WATCHLIST = [
  ["Chan Tai Man","synthetic-sanctions"],["Wong Mei Ling","synthetic-pep"],
  ["Cheung Ka Ho","synthetic-sanctions"],["Lam Siu Ming","synthetic-adverse-media"],
  ["Kwok Wai Keung","synthetic-sanctions"],["Ng Chi Keung","synthetic-pep"],
  ["Ho Ka Yan","synthetic-adverse-media"],["Lee Wing Sze","synthetic-sanctions"]
];
const ALIAS = {chen:"chan",wang:"wong",zhang:"cheung",lin:"lam",wu:"ng",guo:"kwok",li:"lee",he:"ho",xie:"tse",liu:"lau",zhou:"chow",liang:"leung",zeng:"tsang",yuan:"yuen"};
const tokens = s => s.toLowerCase().replace(/[^a-z0-9 ]/g," ").split(/\s+/).filter(Boolean).map(t=>ALIAS[t]||t);
function sim(a,b){ if(a===b) return 1; const m=a.length,n=b.length,dp=Array.from({length:m+1},(_,i)=>[i,...Array(n).fill(0)]);
  for(let j=0;j<=n;j++)dp[0][j]=j;
  for(let i=1;i<=m;i++)for(let j=1;j<=n;j++)dp[i][j]=Math.min(dp[i-1][j]+1,dp[i][j-1]+1,dp[i-1][j-1]+(a[i-1]===b[j-1]?0:1));
  return 1-dp[m][n]/Math.max(m,n); }
const band = s => s>=0.9?"ESCALATE":s>=0.78?"REVIEW":s>=0.65?"MONITOR":"CLEAR";
document.getElementById("screenBtn").onclick = () => {
  const c = tokens(document.getElementById("name").value);
  const rows = WATCHLIST.map(([name,list])=>{
    const w = tokens(name);
    const same = [...c].sort().join(" ")===[...w].sort().join(" ");
    const score = same ? 0.97 : c.reduce((s,t)=>s+Math.max(...w.map(x=>sim(t,x))),0)/Math.max(c.length,1);
    return {name,list,score};
  }).filter(r=>r.score>=0.65).sort((a,b)=>b.score-a.score);
  document.getElementById("screenOut").innerHTML = rows.length
    ? rows.map(r=>`<p><span class="band ${band(r.score)}">${band(r.score)}</span> <strong>${r.name}</strong> (${r.list}) — score ${r.score.toFixed(2)}<br><small>Romanisation aliases canonicalised; order-insensitive token match.</small></p>`).join("")
    : `<p><span class="band CLEAR">CLEAR</span> No watchlist match above threshold.</p>`;
};
document.getElementById("riskBtn").onclick = () => {
  const amount=+document.getElementById("amount").value, country=document.getElementById("country").value.toUpperCase(),
        velocity=+document.getElementById("velocity").value;
  let score=0; const signals=[];
  if(amount>=90000&&amount<100000){score+=35;signals.push("amount just below HK$100k threshold (possible structuring)");}
  else if(amount>=500000){score+=20;signals.push("high-value transaction");}
  else if(amount>=100000){score+=10;signals.push("amount above HK$100k");}
  if(["KP","IR","SY","MM","RU","BY"].includes(country)){score+=30;signals.push(`counterparty in high-risk jurisdiction (${country})`);}
  if(velocity>=10){score+=15;signals.push("velocity: 10+ transactions in 24h");}
  score=Math.min(score,100);
  const b=score>=70?"ESCALATE":score>=40?"REVIEW":score>=20?"MONITOR":"CLEAR";
  document.getElementById("riskOut").innerHTML =
    `<p><span class="band ${b}">${b}</span> Risk score <strong>${score}/100</strong></p><ul>${(signals.length?signals:["no risk signals triggered"]).map(s=>`<li>${s}</li>`).join("")}</ul>`;
};
const POLICY = [
  "Customers must be screened against sanctions, PEP and adverse-media lists at onboarding and whenever lists are updated. A name-match score of 0.90 or above must be escalated to Financial Crime Compliance before any transaction is processed. Scores between 0.78 and 0.90 require analyst review with documented rationale.",
  "Hong Kong customer names appear in both Cantonese and Mandarin romanisation, for example Chan and Chen, Wong and Wang, or Cheung and Zhang. Screening must canonicalise known romanisation variants and consider surname-first and given-name-first ordering.",
  "Transactions just below the HK$100,000 reporting threshold require review for possible structuring, especially when repeated within a short period. Analysts should examine the overall pattern rather than a single transaction in isolation.",
  "Payments involving high-risk jurisdictions or shell-company-like counterparties require enhanced due diligence, including source-of-funds evidence and senior approval.",
  "AI-assisted screening and risk scoring are decision-support tools. Final decisions to block, report or exit must be made by accountable human reviewers, with thresholds and override reasons logged and reviewed quarterly."
];
document.getElementById("askBtn").onclick = () => {
  const q = new Set(document.getElementById("question").value.toLowerCase().match(/[a-z0-9]+/g)||[]);
  const ranked = POLICY.map(p=>({p,s:(p.toLowerCase().match(/[a-z0-9]+/g)||[]).filter(t=>q.has(t)).length}))
                       .sort((a,b)=>b.s-a.s);
  document.getElementById("askOut").innerHTML = ranked[0].s>1
    ? `<p>${ranked[0].p}</p><p><small>Source: synthetic policy corpus, passage ${POLICY.indexOf(ranked[0].p)+1}. Extractive answer — verify against the source document before acting.</small></p>`
    : `<p>No matching policy passage found. Escalate to Compliance rather than guessing.</p>`;
};
document.getElementById("screenBtn").click();
document.getElementById("riskBtn").click();
document.getElementById("askBtn").click();
</script>
</body>
</html>
