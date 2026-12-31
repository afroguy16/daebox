import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

function makeMessage(rawEmail, { to = "akpan@agent.example.com", from = "noreply@github.com", subject = "Verify" } = {}) {
  const forwarded = [];
  const headers = new Map([
    ["subject", subject],
    ["message-id", "<header-id@github.com>"],
  ]);
  return {
    to,
    from,
    raw: new TextEncoder().encode(rawEmail),
    headers: { get: (k) => headers.get(k.toLowerCase()) || null },
    async forward(addr) {
      forwarded.push(addr);
    },
    _forwarded: forwarded,
  };
}

test("forwards parsed email with webhook secret and message_id", async () => {
  const originalFetch = globalThis.fetch;
  let capturedUrl = null;
  let capturedInit = null;
  globalThis.fetch = async (url, init) => {
    capturedUrl = url;
    capturedInit = init;
    return new Response(JSON.stringify({ status: "stored" }), { status: 200 });
  };

  try {
    const raw = [
      "From: noreply@github.com",
      "To: akpan@agent.example.com",
      "Subject: Verify your account",
      "Message-ID: <abc-123@github.com>",
      "Content-Type: text/plain; charset=utf-8",
      "",
      "Your code is 482910.",
    ].join("\r\n");

    const msg = makeMessage(raw);
    await worker.email(msg, {
      INBOX_WEBHOOK_URL: "https://inbox.example.com/api/ingest",
      INBOX_WEBHOOK_SECRET: "secret-123",
      MASTER_FORWARD_EMAIL: "ops@example.com",
    });

    assert.equal(capturedUrl, "https://inbox.example.com/api/ingest");
    assert.equal(capturedInit.method, "POST");
    assert.equal(capturedInit.headers["X-Webhook-Secret"], "secret-123");
    const body = JSON.parse(capturedInit.body);
    assert.equal(body.recipient, "akpan@agent.example.com");
    assert.equal(body.sender, "noreply@github.com");
    assert.equal(body.subject, "Verify your account");
    assert.equal(body.message_id, "<abc-123@github.com>");
    assert.match(body.text_body, /482910/);
    assert.deepEqual(msg._forwarded, ["ops@example.com"]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("throws when webhook rejects request", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response("Unauthorized", { status: 401 });

  try {
    const msg = makeMessage("Subject: Hi\r\n\r\nHello");
    await assert.rejects(
      () =>
        worker.email(msg, {
          INBOX_WEBHOOK_URL: "https://inbox.example.com/api/ingest",
          INBOX_WEBHOOK_SECRET: "bad",
        }),
      /Inbox webhook rejected \(401\): Unauthorized/
    );
    assert.deepEqual(msg._forwarded, []);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("forwards trusted Cloudflare SPF and DKIM results", async () => {
  const originalFetch = globalThis.fetch;
  let capturedBody;
  globalThis.fetch = async (_url, init) => {
    capturedBody = JSON.parse(init.body);
    return new Response("{}", { status: 200 });
  };

  try {
    const raw = [
      "Authentication-Results: mx.cloudflare.net; spf=pass smtp.mailfrom=example.net; dkim=fail header.d=example.net",
      "From: sender@example.net",
      "To: akpan@agent.example.com",
      "Subject: Results",
      "",
      "Message body",
    ].join("\r\n");
    await worker.email(makeMessage(raw), { INBOX_WEBHOOK_URL: "https://inbox.example.com/api/ingest", INBOX_WEBHOOK_SECRET: "secret" });
    assert.equal(capturedBody.spf_result, "pass");
    assert.equal(capturedBody.dkim_result, "fail");
    assert.deepEqual(capturedBody.spf_results, [
      { result: "pass", properties: { "smtp.mailfrom": "example.net" } },
    ]);
    assert.deepEqual(capturedBody.dkim_results, [
      { result: "fail", properties: { "header.d": "example.net" } },
    ]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("preserves every SPF and DKIM result from the trusted header in header order", async () => {
  const originalFetch = globalThis.fetch;
  let capturedBody;
  globalThis.fetch = async (_url, init) => {
    capturedBody = JSON.parse(init.body);
    return new Response("{}", { status: 200 });
  };

  try {
    const raw = [
      "Authentication-Results: mx.cloudflare.net; spf=pass smtp.helo=mail.example.net; dkim=fail header.d=one.example.net header.s=one; spf=softfail smtp.mailfrom=sender@example.net; dkim=pass header.d=two.example.net header.s=two",
      "From: sender@example.net",
      "To: akpan@agent.example.com",
      "Subject: Multiple results",
      "",
      "Message body",
    ].join("\r\n");
    await worker.email(makeMessage(raw), { INBOX_WEBHOOK_URL: "https://inbox.example.com/api/ingest", INBOX_WEBHOOK_SECRET: "secret" });
    assert.equal(capturedBody.spf_result, "pass");
    assert.equal(capturedBody.dkim_result, "fail");
    assert.deepEqual(capturedBody.spf_results, [
      { result: "pass", properties: { "smtp.helo": "mail.example.net" } },
      { result: "softfail", properties: { "smtp.mailfrom": "sender@example.net" } },
    ]);
    assert.deepEqual(capturedBody.dkim_results, [
      { result: "fail", properties: { "header.d": "one.example.net", "header.s": "one" } },
      { result: "pass", properties: { "header.d": "two.example.net", "header.s": "two" } },
    ]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("does not trust unverified or later Authentication-Results headers", async () => {
  const originalFetch = globalThis.fetch;
  let capturedBody;
  globalThis.fetch = async (_url, init) => {
    capturedBody = JSON.parse(init.body);
    return new Response("{}", { status: 200 });
  };

  try {
    const untrusted = [
      "Authentication-Results: attacker.example; spf=pass; dkim=pass",
      "Authentication-Results: mx.cloudflare.net; spf=pass; dkim=pass",
      "",
      "Message body",
    ].join("\r\n");
    await worker.email(makeMessage(untrusted), { INBOX_WEBHOOK_URL: "https://inbox.example.com/api/ingest", INBOX_WEBHOOK_SECRET: "secret" });
    assert.equal(capturedBody.spf_result, "unavailable");
    assert.equal(capturedBody.dkim_result, "unavailable");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
