// Free Cloudflare Worker proxy: holds API keys server-side (v7).
// v7 cost protection (all free Cloudflare Cache API, no KV/billing):
//  - research reports cached 24h per entity, so repeat clicks cost $0
//  - simple per-IP daily counter (30 uncached researches/day) -> 429
// Deploy: wrangler deploy ; wrangler secret put DEEPSEEK_API_KEY
// Optional solid-news upgrade: wrangler secret put GUARDIAN_API_KEY
// (free developer key from https://open-platform.theguardian.com/access/)
// Without the Guardian secret the worker still works via HKMA + fallbacks.
// The GitHub Pages demo calls this worker; keys never reach browser or repo.
const ALLOWED_ORIGIN = "https://ngct1112.github.io";
const ADVERSE = "(fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)";
const TYPE_RANK = { regulator: 0, news: 1, community: 2, encyclopaedia: 3 };

const src = (title, url, publisher, date, type, snippet = "") => {
  let domain = ""; try { domain = new URL(url).hostname; } catch {}
  return { title, url, domain, publisher, date, seen_date: date, type, snippet: snippet.slice(0, 300) };
};
const getJson = async (url, headers = {}) => (await fetch(url, { headers })).json();

async function guardian(entity, env) {
  if (!env.GUARDIAN_API_KEY) return []; // optional: works before the key is added
  try {
    const q = encodeURIComponent(`"${entity}" AND ${ADVERSE}`);
    const d = await getJson(
      `https://content.guardianapis.com/search?q=${q}&show-fields=trailText&order-by=relevance&page-size=20&api-key=${env.GUARDIAN_API_KEY}`);
    return (d.response?.results || []).map(r => src(
      r.webTitle, r.webUrl, "The Guardian", (r.webPublicationDate || "").slice(0, 10), "news",
      (r.fields?.trailText || "").replace(/<[^>]+>/g, ""))).filter(a => a.title);
  } catch { return []; }
}

async function hkma(entity) {
  const tokens = entity.toLowerCase().match(/[a-z0-9]+/g)?.filter(t => t.length > 2) || [];
  if (!tokens.length) return [];
  const need = tokens.length >= 2 ? 2 : 1;
  const from = new Date(Date.now() - 730 * 864e5).toISOString().slice(0, 10);
  try {
    const pages = await Promise.all([0, 100, 200, 300, 400].map(offset =>
      getJson(`https://api.hkma.gov.hk/public/press-releases?lang=en&from_date=${from}&pagesize=100&offset=${offset}`)
        .then(d => d.result?.records || []).catch(() => [])));
    return pages.flat()
      .filter(r => tokens.filter(t => (r.title || "").toLowerCase().includes(t)).length >= need)
      .slice(0, 10)
      .map(r => src(r.title, r.link, "HKMA (Hong Kong Monetary Authority)", r.date || "", "regulator"));
  } catch { return []; }
}

async function bing(entity) {
  try {
    const q = encodeURIComponent(`"${entity}" ${ADVERSE}`);
    const rss = await (await fetch(`https://www.bing.com/news/search?q=${q}&format=rss`,
      { headers: { "User-Agent": "Mozilla/5.0" } })).text();
    const pick = (block, tag) => {
      const m = block.match(new RegExp(`<${tag}>(?:<!\\[CDATA\\[)?([\\s\\S]*?)(?:\\]\\]>)?</${tag}>`));
      return m ? m[1].replace(/&amp;/g, "&").replace(/&quot;/g, '"').trim() : "";
    };
    return rss.split("<item>").slice(1, 31).map(block => {
      let link = pick(block, "link");
      try { link = new URL(link).searchParams.get("url") || link; } catch {}
      let domain = ""; try { domain = new URL(link).hostname; } catch {}
      return src(pick(block, "title"), link, domain || "Bing News", pick(block, "pubDate"), "news");
    }).filter(a => a.title);
  } catch { return []; }
}

async function gdelt(entity) {
  try {
    const q = encodeURIComponent(`"${entity}" ${ADVERSE}`);
    const d = await getJson(`https://api.gdeltproject.org/api/v2/doc/doc?query=${q}&mode=artlist&format=json&maxrecords=50&timespan=3months&sort=hybridrel`);
    return (d.articles || []).slice(0, 30).map(a => src(a.title, a.url, a.domain, a.seendate, "news"));
  } catch { return []; }
}

async function hackerNews(entity) {
  try {
    const d = await getJson(`https://hn.algolia.com/api/v1/search?query=${encodeURIComponent(entity + " fraud sanctions investigation")}&tags=story&hitsPerPage=15`);
    return (d.hits || []).filter(h => h.title).map(h => src(
      h.title, h.url || `https://news.ycombinator.com/item?id=${h.objectID}`,
      "Hacker News", (h.created_at || "").slice(0, 10), "community"));
  } catch { return []; }
}

async function wikipedia(entity) {
  try {
    const d = await getJson(`https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=${encodeURIComponent(entity)}&format=json&srlimit=10`,
      { "User-Agent": "HK-FinCrime-Copilot/6.0 (portfolio)" });
    return (d.query?.search || []).map(r => src(
      r.title, `https://en.wikipedia.org/wiki/${encodeURIComponent(r.title.replace(/ /g, "_"))}`,
      "Wikipedia", (r.timestamp || "").slice(0, 10), "encyclopaedia",
      r.snippet.replace(/<[^>]+>/g, "")));
  } catch { return []; }
}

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

    // Cache: same entity within 24h returns instantly and costs nothing.
    const cache = caches.default;
    const cacheKey = new Request("https://cache.local/research/" +
      encodeURIComponent(entity.toLowerCase().replace(/\s+/g, " ")));
    const cached = await cache.match(cacheKey);
    if (cached) {
      const body = await cached.text();
      return new Response(body, { headers: { ...cors, "X-Cache": "HIT" } });
    }
    // Per-IP daily rate limit on uncached research (protects the API balance).
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const day = new Date().toISOString().slice(0, 10);
    const rlKey = new Request(`https://cache.local/rl/${day}/${encodeURIComponent(ip)}`);
    const rlHit = await cache.match(rlKey);
    const used = rlHit ? parseInt(await rlHit.text(), 10) || 0 : 0;
    if (used >= 30) {
      return new Response(JSON.stringify({
        error: "Daily free research limit reached for your connection (30/day). " +
               "Name screening is unlimited — please try research again tomorrow." }),
        { status: 429, headers: cors });
    }
    await cache.put(rlKey, new Response(String(used + 1),
      { headers: { "Cache-Control": "public, max-age=86400" } }));

    // 1) Solid sources first: Guardian (if key set) + HKMA regulator releases.
    //    Bing/GDELT/HN/Wikipedia only fill gaps (<5 sources).
    let sources = [...await guardian(entity, env), ...await hkma(entity)];
    if (sources.length < 5) sources.push(...await bing(entity));
    if (sources.length < 5) sources.push(...await gdelt(entity));
    if (sources.length < 5) sources.push(...await hackerNews(entity));
    if (sources.length < 5) sources.push(...await wikipedia(entity));
    const seen = new Set();
    sources = sources.filter(a => {
      const key = a.title.toLowerCase().replace(/\W+/g, "").slice(0, 80);
      if (!key || seen.has(key)) return false;
      seen.add(key); return true;
    }).sort((a, b) => (TYPE_RANK[a.type] - TYPE_RANK[b.type]) ||
      String(b.date).localeCompare(String(a.date))).slice(0, 20);
    const numbered = sources.map((a, i) =>
      `[${i + 1}] (${a.type}) ${a.title} — ${a.publisher} (${a.date}) ${a.snippet} ${a.url}`).join("\n");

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
              { role: "system", content: "You are an AML due-diligence analyst assistant. Use ONLY the provided articles, cite every finding as [n], label allegations as allegations, grade identity confidence, and output JSON only with keys: entity, overall_risk (LOW/MEDIUM/HIGH/UNKNOWN), identity_confidence (HIGH/MEDIUM/LOW), summary, findings [{category, description, status, date, citations}], recommended_actions, limitations. Regulator and news sources outweigh encyclopaedia/community sources; treat the latter as identity background only and note source dates, newest findings first." },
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
    const body = JSON.stringify(report);
    await cache.put(cacheKey, new Response(body,
      { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=86400" } }));
    return new Response(body, { headers: { ...cors, "X-Cache": "MISS" } });
  },
};
