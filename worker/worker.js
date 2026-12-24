// Free Cloudflare Worker proxy: holds the DeepSeek key server-side.
// Deploy: wrangler deploy ; wrangler secret put DEEPSEEK_API_KEY
// The GitHub Pages demo calls this worker; the key never reaches the browser or repo.
const ALLOWED_ORIGIN = "https://ngct1112.github.io";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = {
      "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
      "Access-Control-Allow-Methods": "GET, OPTIONS",
      "Content-Type": "application/json",
    };
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });
    if (url.pathname !== "/research") {
      return new Response(JSON.stringify({ error: "not found" }), { status: 404, headers: cors });
    }
    const entity = (url.searchParams.get("entity") || "").trim().slice(0, 120);
    if (!entity) return new Response(JSON.stringify({ error: "entity required" }), { status: 400, headers: cors });

    // 1) Free news retrieval: Bing News RSS (primary), GDELT (fallback)
    let sources = [];
    try {
      const bq = encodeURIComponent(`"${entity}" (fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)`);
      const rss = await (await fetch(`https://www.bing.com/news/search?q=${bq}&format=rss`, {headers: {"User-Agent": "Mozilla/5.0"}})).text();
      const items = rss.split("<item>").slice(1, 31);
      const pick = (block, tag) => {
        const m = block.match(new RegExp(`<${tag}>(?:<!\\[CDATA\\[)?([\\s\\S]*?)(?:\\]\\]>)?</${tag}>`));
        return m ? m[1].replace(/&amp;/g, "&").replace(/&quot;/g, '"').trim() : "";
      };
      sources = items.map(block => {
        let link = pick(block, "link");
        try { link = new URL(link).searchParams.get("url") || link; } catch {}
        let domain = ""; try { domain = new URL(link).hostname; } catch {}
        return {title: pick(block, "title"), url: link, domain, seen_date: pick(block, "pubDate")};
      }).filter(a => a.title);
    } catch { sources = []; }
    if (!sources.length) {
      try {
        const q = encodeURIComponent(`"${entity}" (fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)`);
        const gdelt = await fetch(`https://api.gdeltproject.org/api/v2/doc/doc?query=${q}&mode=artlist&format=json&maxrecords=50&timespan=3months&sort=hybridrel`);
        const articles = (await gdelt.json()).articles || [];
        sources = articles.slice(0, 30).map(a => ({title: a.title, url: a.url, domain: a.domain, seen_date: a.seendate}));
      } catch { sources = []; }
    }
    if (!sources.length) {
      // Fallbacks that allow datacenter IPs: Hacker News Algolia + Wikipedia
      try {
        const hn = await (await fetch(`https://hn.algolia.com/api/v1/search?query=${encodeURIComponent(entity + " fraud sanctions investigation")}&tags=story&hitsPerPage=15`)).json();
        sources = (hn.hits || []).filter(h => h.title).map(h => ({title: h.title, url: h.url || `https://news.ycombinator.com/item?id=${h.objectID}`, domain: "news.ycombinator.com", seen_date: h.created_at || ""}));
      } catch {}
    }
    if (!sources.length) {
      try {
        const wp = await (await fetch(`https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=${encodeURIComponent(entity)}&format=json&srlimit=10`, {headers: {"User-Agent": "HK-FinCrime-Copilot/4.1 (portfolio)"}})).json();
        sources = (wp.query?.search || []).map(r => ({title: r.title + " — " + r.snippet.replace(/<[^>]+>/g, ""), url: `https://en.wikipedia.org/wiki/${encodeURIComponent(r.title.replace(/ /g, "_"))}`, domain: "en.wikipedia.org", seen_date: r.timestamp || ""}));
      } catch {}
    }
    const numbered = sources.map((a, i) => `[${i + 1}] ${a.title} — ${a.domain} (${a.seen_date}) ${a.url}`).join("\n");

    // 2) DeepSeek structured report (key stays in Worker secrets), one retry
    let resp;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        resp = await fetch("https://api.deepseek.com/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${env.DEEPSEEK_API_KEY}` },
      body: JSON.stringify({
        model: "deepseek-chat", temperature: 0.1,
        response_format: { type: "json_object" },
        messages: [
          { role: "system", content: "You are an AML due-diligence analyst assistant. Use ONLY the provided articles, cite every finding as [n], label allegations as allegations, grade identity confidence, and output JSON only with keys: entity, overall_risk (LOW/MEDIUM/HIGH/UNKNOWN), identity_confidence (HIGH/MEDIUM/LOW), summary, findings [{category, description, status, date, citations}], recommended_actions, limitations." },
          { role: "user", content: `Entity: ${entity}\n\nArticles:\n${numbered || "(no articles retrieved)"}` },
        ],
      }),
    });
        if (resp.ok) break;
      } catch { resp = null; }
    }
    if (!resp || !resp.ok) return new Response(JSON.stringify({ error: "LLM request failed", status: resp ? resp.status : 0 }), { status: 502, headers: cors });
    let report;
    try {
      const data = await resp.json();
      report = JSON.parse(data.choices[0].message.content);
    } catch {
      return new Response(JSON.stringify({ error: "LLM returned unparseable report, please retry" }), { status: 502, headers: cors });
    }
    report.entity = entity;
    report.articles_reviewed = sources.length;
    report.sources = sources;
    report.guardrail = "Decision support only — allegations are not proof; verify identity and facts before acting.";
    return new Response(JSON.stringify(report), { headers: cors });
  },
};
