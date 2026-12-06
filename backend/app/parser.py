"""Recipient normalization and OTP / link extraction helpers."""

from __future__ import annotations

import html
import re
from email.utils import parseaddr
from typing import List, Tuple

MAILBOX_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
OTP_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")
URL_RE = re.compile(r"https://[^\s<>'\"`)\]]+")
HREF_RE = re.compile(r"""href\s*=\s*(['"])(https://[^'"]+)\1""", re.IGNORECASE)
STRIP_BLOCK_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def normalize_recipient(raw_recipient: str, allowed_domain: str) -> Tuple[str, str]:
    """
    Extract (base_mailbox, full_address) from an email recipient header.
    Example: 'Akpan <akpan+gh1@agent.example.com>' -> ('akpan', 'akpan+gh1@agent.example.com').
    """
    _, addr = parseaddr(raw_recipient or "")
    addr = addr.strip().lower()
    if "@" not in addr:
        raise ValueError("Invalid recipient address")
    local, domain = addr.rsplit("@", 1)
    if allowed_domain and domain != allowed_domain:
        raise ValueError(f"Unsupported recipient domain: {domain}")
    base_mailbox = local.split("+", 1)[0]
    if not MAILBOX_RE.match(base_mailbox):
        raise ValueError(f"Invalid mailbox name: {base_mailbox}")
    return base_mailbox, addr


def html_to_text(html_body: str) -> str:
    """Convert an HTML email body into readable plain text for fallback and OTP scanning."""
    if not html_body:
        return ""
    cleaned = STRIP_BLOCK_RE.sub(" ", html_body)
    cleaned = re.sub(r"<(br|p|div|li|tr|h[1-6])\b[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line)


def extract_otps(subject: str, text_body: str, html_body: str) -> List[str]:
    """Return unique 4-8 digit numeric codes found in subject, text, or HTML body, preserving order."""
    parts = [part for part in (subject, text_body) if part]
    if html_body:
        parts.append(html_to_text(html_body))
    combined = "\n".join(parts)
    seen = set()
    out: List[str] = []
    for match in OTP_RE.findall(combined):
        if match not in seen:
            seen.add(match)
            out.append(match)
    return out[:10]


def extract_links(text_body: str, html_body: str) -> List[str]:
    """Return unique HTTPS URLs found in text or HTML body (including href attributes), preserving order."""
    candidates: List[str] = []
    if html_body:
        candidates.extend(html.unescape(match[1]) for match in HREF_RE.findall(html_body))
    combined = "\n".join(part for part in (text_body, html_body) if part)
    candidates.extend(html.unescape(url) for url in URL_RE.findall(combined))

    seen = set()
    out: List[str] = []
    for url in candidates:
        cleaned = url.rstrip(".,;:!?")
        if cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out[:20]
