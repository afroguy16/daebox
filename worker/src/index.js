import PostalMime from "postal-mime";

const AUTH_RESULTS = new Set(["pass", "fail", "softfail", "neutral", "none", "temperror", "permerror"]);

function parseCloudflareAuthResults(rawEmail) {
  const headers = rawEmail.split(/\r?\n\r?\n/, 1)[0].split(/\r?\n/);
  const unfolded = [];
  for (const line of headers) {
    if (/^[ \t]/.test(line) && unfolded.length) {
      unfolded[unfolded.length - 1] += ` ${line.trim()}`;
    } else {
      unfolded.push(line);
    }
  }

  const first = unfolded.find((line) => /^authentication-results\s*:/i.test(line));
  const unavailable = {
    spf_result: "unavailable",
    dkim_result: "unavailable",
    spf_results: [],
    dkim_results: [],
  };
  if (!first) return unavailable;

  const value = first.slice(first.indexOf(":") + 1).trim();
  const separator = value.indexOf(";");
  if (separator < 0 || value.slice(0, separator).trim().toLowerCase() !== "mx.cloudflare.net") {
    return unavailable;
  }

  const results = { ...unavailable };
  for (const clause of value.slice(separator + 1).split(";")) {
    const match = clause.match(/^\s*(spf|dkim)\s*=\s*([a-z]+)\b([\s\S]*)$/i);
    if (!match) continue;

    const method = match[1].toLowerCase();
    const result = match[2].toLowerCase();
    if (!AUTH_RESULTS.has(result)) continue;

    const properties = {};
    for (const property of match[3].matchAll(/([A-Za-z0-9._-]+)\s*=\s*("(?:[^"\\]|\\.)*"|[^\s;]+)/g)) {
      const rawValue = property[2];
      properties[property[1].toLowerCase()] = rawValue.startsWith('"')
        ? rawValue.slice(1, -1).replace(/\\(["\\])/g, "$1")
        : rawValue;
    }

    const scalarKey = method === "spf" ? "spf_result" : "dkim_result";
    const listKey = method === "spf" ? "spf_results" : "dkim_results";
    results[listKey].push({ result, properties });
    if (results[scalarKey] === "unavailable") results[scalarKey] = result;
  }
  return results;
}

export default {
  async email(message, env, ctx) {
    const rawBuffer = await new Response(message.raw).arrayBuffer();
    const parser = new PostalMime();
    const parsed = await parser.parse(rawBuffer);
    const rawEmail = new TextDecoder().decode(rawBuffer);
    const authResults = parseCloudflareAuthResults(rawEmail);

    const payload = {
      recipient: message.to || "",
      sender: message.from || "",
      subject: parsed.subject || message.headers.get("subject") || "",
      text_body: parsed.text || "",
      html_body: parsed.html || "",
      message_id: parsed.messageId || message.headers.get("message-id") || "",
      ...authResults,
    };

    const resp = await fetch(env.INBOX_WEBHOOK_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Webhook-Secret": env.INBOX_WEBHOOK_SECRET,
      },
      body: JSON.stringify(payload),
    });

    if (!resp.ok) {
      const errText = await resp.text().catch(() => "");
      throw new Error(`Inbox webhook rejected (${resp.status}): ${errText}`);
    }

    if (env.MASTER_FORWARD_EMAIL) {
      await message.forward(env.MASTER_FORWARD_EMAIL);
    }
  },
};
