// =====================================================================
//  CA2 middleman - Cloudflare Worker
//  Sits between your github.io page and Claude, and adds your API key.
//
//  YOUR API KEY IS NOT IN THIS FILE, AND MUST NEVER BE.
//  Add it in Cloudflare:  Worker -> Settings -> Variables and Secrets
//      -> Add -> Type: Secret -> Name: ANTHROPIC_API_KEY -> paste key
//
//  Optional (recommended) - only let your own page use this Worker:
//      Add -> Type: Text -> Name: ALLOWED_ORIGIN
//      Value: https://<your-github-username>.github.io
//      (add ",null" on the end if you also want to test from a local file)
//
//  The page sends:   POST { system: "...", messages: [...] }
//  The Worker sends back:  { reply: "..." }   or   { error: "..." }
//  (Same shape as the class brain, so the page only swaps one URL.)
// =====================================================================

const MODEL = "claude-sonnet-5-5"; // Anthropic model used for answers (Claude Sonnet 5.5)
const MAX_CHARS = 60000;           // refuse oversized requests (protects your credit)

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const allowedList = (env.ALLOWED_ORIGIN || "*").split(",").map(s => s.trim());
    const anyOrigin = allowedList.includes("*");
    const originOk = anyOrigin || allowedList.includes(origin);

    const cors = {
      "Access-Control-Allow-Origin": anyOrigin ? "*" : (originOk ? origin : allowedList[0]),
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Vary": "Origin",
    };
    const send = (obj, status = 200) =>
      new Response(JSON.stringify(obj), {
        status,
        headers: { ...cors, "Content-Type": "application/json" },
      });

    // Browser "pre-flight" check before the real POST
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    if (request.method !== "POST") return send({ error: "Send a POST request." }, 405);
    if (!originOk) return send({ error: "This website is not allowed to use this bot." }, 403);
    if (!env.ANTHROPIC_API_KEY) return send({ error: "Worker is missing the ANTHROPIC_API_KEY secret." }, 500);

    // Read and check what the page sent
    let body;
    try { body = await request.json(); }
    catch { return send({ error: "Request body must be JSON." }, 400); }

    const system = typeof body.system === "string" ? body.system : "";
    const messages = body.messages;
    if (!Array.isArray(messages) || messages.length === 0) {
      return send({ error: "Request needs a non-empty 'messages' array." }, 400);
    }
    const size = JSON.stringify(body).length;
    if (size > MAX_CHARS) {
      return send({ error: `Request too large (${size} characters, limit ${MAX_CHARS}).` }, 413);
    }

    // Forward to Claude, adding the secret key here (never in the page)
    let apiRes, data;
    try {
      apiRes = await fetch("https://api.anthropic.com/v1/messages", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-api-key": env.ANTHROPIC_API_KEY,
          "anthropic-version": "2026-10-21",
          "anthropic-beta": "server-side-fallback-2026-07-01",
        },
        body: JSON.stringify({
          model: MODEL,
          max_tokens: 8000,
          system,
          messages,
          output_config: { effort: "low" }, // short factual answers; keeps cost down
          fallbacks: "default",             // if Claude declines, retry on a fallback model
        }),
      });
      data = await apiRes.json();
    } catch (e) {
      return send({ error: "Could not reach Claude: " + e.message }, 502);
    }

    if (!apiRes.ok) {
      const msg = (data && data.error && data.error.message) || "unknown error";
      return send({ error: `Claude API error ${apiRes.status}: ${msg}` }, 502);
    }
    if (data.stop_reason === "refusal") {
      return send({ reply: "Sorry, I can't help with that question." });
    }

    // Claude's answer arrives as a list of blocks - keep only the text ones
    const text = (data.content || [])
      .filter(b => b.type === "text")
      .map(b => b.text)
      .join("\n")
      .trim();

    return send({ reply: text || "(No answer was returned - please try again.)" });
  },
};
