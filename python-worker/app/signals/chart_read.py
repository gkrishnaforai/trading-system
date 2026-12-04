"""Chart read — user-supplied chart → structured 'why it matters'
analysis through the LLM door.

Inputs: image bytes (upload) or a URL. URLs resolve to an image:
direct image content-types pass through; HTML pages fall back to
og:image / twitter:image / the first <img> — the 'paste a link'
case the feature promises. Fetching is SSRF-guarded (public hosts
only) and byte-capped.

The vision call rides llm_completion like every LLM call — the
model is admin-controlled; if the configured model can't see
images the provider error surfaces honestly.
"""
import base64
import ipaddress
import json
import logging
import re
import socket
from typing import Optional
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

_MAX_BYTES = 6 * 1024 * 1024          # ~4.5MB decoded image ceiling
_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_FETCH_TIMEOUT = 15

_PROMPT = """You are reading a chart for an average US-based retail
stock investor. Look at the image and answer with ONE JSON object
(no markdown fences):

{"headline": "<one line — the non-obvious thing the chart shows>",
 "what_it_shows": "<2-3 sentences: what the chart literally depicts —
 axes, series, timeframe>",
 "why_interesting": "<2-3 sentences: what is unintuitive or
 counter-consensus here, and why a retail investor should care>",
 "investor_takeaway": "<1-2 sentences: what an investor could do
 differently knowing this — or explicitly 'context, not a signal'
 when it's trivia-grade>",
 "caveats": "<1-2 sentences: what the chart may hide — survivorship,
 cherry-picked window, axis tricks, missing denominator>",
 "symbols": ["<tickers the chart is about, if identifiable>"],
 "subject": "<stock | sector | macro | crypto | other>"}

Be specific about numbers visible in the chart. If the image is not
a chart/graph, say so in headline and leave other fields null."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _safe_url(url: str) -> str:
    """SSRF guard — http(s) only, and the hostname must resolve to
    public addresses only (no loopback/private/link-local/metadata
    endpoints)."""
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("url must be http(s)")
    try:
        infos = socket.getaddrinfo(u.hostname, None)
        ips = {i[4][0] for i in infos}
    except Exception:
        raise ValueError("hostname does not resolve")
    for ip in ips:
        a = ipaddress.ip_address(ip)
        if (a.is_private or a.is_loopback or a.is_link_local
                or a.is_reserved or a.is_multicast):
            raise ValueError("refusing private/reserved address")
    return url


def _fetch(url: str) -> tuple[bytes, str]:
    """GET with a byte cap + content-type. Returns (body, mime)."""
    req = Request(url, headers={"User-Agent":
                                "trading-system-chart-read/1.0"})
    with urlopen(req, timeout=_FETCH_TIMEOUT) as r:
        mime = (r.headers.get("Content-Type") or "").split(";")[0] \
            .strip().lower()
        body = r.read(_MAX_BYTES + 1)
        if len(body) > _MAX_BYTES:
            raise ValueError("response too large")
        return body, mime


def _extract_img(html: str, base: str) -> Optional[str]:
    """Best chart candidate off an HTML page — og:image first
    (publishers tag the share image, usually the chart), then
    twitter:image, then the first reasonably-sized <img>."""
    for pat in (r'<meta[^>]+property=["\']og:image["\'][^>]+'
                r'content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+'
                r'property=["\']og:image["\']',
                r'<meta[^>]+(?:name|property)=["\']twitter:image["\']'
                r'[^>]+content=["\']([^"\']+)'):
        m = re.search(pat, html, re.I)
        if m:
            return urljoin(base, m.group(1))
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', html, re.I)
    if m:
        return urljoin(base, m.group(1))
    return None


def _resolve_input(body: dict) -> tuple[bytes, str]:
    """(image_bytes, mime) from {image_b64|mime} or {url}."""
    b64 = body.get("image_b64")
    if b64:
        raw = base64.b64decode(str(b64))
        if len(raw) > _MAX_BYTES:
            raise ValueError("image too large — keep it under ~4.5MB")
        mime = str(body.get("mime") or "image/png").lower()
        if mime not in _IMAGE_MIMES:
            mime = "image/png"
        return raw, mime
    url = body.get("url")
    if not url:
        raise ValueError("provide image_b64 or url")
    url = _safe_url(str(url))
    data, mime = _fetch(url)
    if mime in _IMAGE_MIMES:
        return data, mime
    if "html" not in mime:
        raise ValueError(f"link is {mime or 'unknown'}, not an image "
                         "or page")
    img = _extract_img(data.decode("utf-8", "replace"), url)
    if not img:
        raise ValueError("no chart image found on that page — try a "
                         "direct image link or upload the file")
    img = _safe_url(img)
    data, mime = _fetch(img)
    if mime not in _IMAGE_MIMES:
        raise ValueError("linked resource is not an image")
    return data, mime


def run(body: dict, user_id: Optional[str] = None) -> dict:
    """Analyze one chart image → structured verdict dict.
    user_id rides to the LLM door — BYOK users spend their own key."""
    from app.llm.client import llm_completion
    raw, mime = _resolve_input(body)
    hint = (body.get("hint") or "").strip()[:500]
    user_text = ("Analyze this chart." +
                 (f" Focus: {hint}" if hint else ""))
    r = llm_completion(
        model="gpt-4o-mini",   # admin override still applies; must
                               # stay vision-capable to see the image
        timeout=60,
        user_id=user_id,
        messages=[
            {"role": "system", "content": _PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url":
                 {"url": f"data:{mime};base64,{_b64(raw)}"}},
            ]},
        ],
    )
    text = (r.choices[0].message.content or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        out = json.loads(text)
    except json.JSONDecodeError:
        out = {"headline": None, "what_it_shows": text,
               "why_interesting": None, "investor_takeaway": None,
               "caveats": None, "symbols": [], "subject": None}
    out["mime"] = mime
    return out
