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
