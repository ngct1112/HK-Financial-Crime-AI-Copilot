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

    // 1) Free news retrieval (GDELT, no key)
    const q = encodeURIComponent(`"${entity}" (fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)`);
    const gdelt = await fetch(`https://api.gdeltproject.org/api/v2/doc/doc?query=${q}&mode=artlist&format=json&maxrecords=50&timespan=3months&sort=hybridrel`);
    let articles = [];
    try { articles = (await gdelt.json()).articles || []; } catch { articles = []; }
    const sources = articles.slice(0, 30).map(a => ({
      title: a.title, url: a.url, domain: a.domain, seen_date: a.seendate,
    }));
    const numbered = sources.map((a, i) => `[${i + 1}] ${a.title} — ${a.domain} (${a.seen_date}) ${a.url}`).join("\n");

    // 2) DeepSeek structured report (key stays in Worker secrets)
    const resp = await fetch("https://api.deepseek.com/chat/completions", {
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
    if (!resp.ok) return new Response(JSON.stringify({ error: "LLM request failed", status: resp.status }), { status: 502, headers: cors });
    const data = await resp.json();
    const report = JSON.parse(data.choices[0].message.content);
    report.entity = entity;
    report.articles_reviewed = sources.length;
    report.sources = sources;
    report.guardrail = "Decision support only — allegations are not proof; verify identity and facts before acting.";
    return new Response(JSON.stringify(report), { headers: cors });
  },
};
