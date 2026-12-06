import PostalMime from "postal-mime";

export default {
  async email(message, env, ctx) {
    const rawBuffer = await new Response(message.raw).arrayBuffer();
    const parser = new PostalMime();
    const parsed = await parser.parse(rawBuffer);

    const payload = {
      recipient: message.to || "",
      sender: message.from || "",
      subject: parsed.subject || message.headers.get("subject") || "",
      text_body: parsed.text || "",
      html_body: parsed.html || "",
      message_id: parsed.messageId || message.headers.get("message-id") || "",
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
