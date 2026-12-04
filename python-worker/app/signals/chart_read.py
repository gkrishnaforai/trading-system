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

_META_PROMPT = """Look at this image and answer with ONE JSON object
(no markdown fences):

{"is_chart": <true if this is a price/financial chart or graph>,
 "symbols": ["<tickers the chart is about — the primary symbol first>"],
 "timeframe": "<what the chart's x-axis/window shows, e.g. '1Y daily',
 '6M', 'intraday 5m' — or UNKNOWN>",
 "chart_claims": "<1 sentence: the pattern/claim the chart visually
 suggests, if any — e.g. 'descending channel', 'breakout'>",
 "subject": "<stock | sector | macro | crypto | other>"}"""

_WRITER_PROMPT = """You are explaining a chart to an average US-based
retail stock investor. A deterministic engine already analyzed the
symbol's real price series — its verdict is the ground truth below.
Your job is explanation, not detection.

VERDICT (deterministic, do not contradict):
{verdict}

Rules:
- Never contradict the verdict. If the image seems to show something
  different, say so in caveats — don't override the verdict.
- Use the verdict's real numbers (boundaries, triggers, touches).
- publication.status REQUIRES_VALIDATION means the pattern is
  provisional — say that plainly; never write a confident call off it.
- If is_chart is false, say the image isn't a chart in headline.

Answer with ONE JSON object (no markdown fences):
{"headline": "<one line — the non-obvious thing the analysis shows>",
 "what_it_shows": "<2-3 sentences: the pattern + boundaries/touches
 from the verdict, tied to what the image depicts>",
 "why_interesting": "<2-3 sentences: what is unintuitive or
 counter-consensus, and why a retail investor should care>",
 "investor_takeaway": "<1-2 sentences: actionable framing — or
 explicitly 'context, not a signal' when verdict is provisional>",
 "caveats": "<1-2 sentences: validation gaps, alternative scenarios,
 what the verdict cannot see (fundamentals, news)>",
 "symbols": ["<tickers>"],
 "subject": "<stock | sector | macro | crypto | other>"}"""

_FALLBACK_PROMPT = """You are reading a chart for an average US-based
retail stock investor. No price series could be verified for this
image, so this is a screenshot-only read — mark pattern claims as
provisional, never confident. Answer with ONE JSON object
(no markdown fences):

{"headline": "<one line — the non-obvious thing the chart shows>",
 "what_it_shows": "<2-3 sentences: what the chart literally depicts —
 axes, series, timeframe>",
 "why_interesting": "<2-3 sentences: what is unintuitive or
 counter-consensus here, and why a retail investor should care>",
 "investor_takeaway": "<1-2 sentences: what an investor could do
 differently knowing this — or explicitly 'context, not a signal'>",
 "caveats": "<must mention this read is unverified against real
 price data, plus what the chart may hide>",
 "symbols": ["<tickers the chart is about, if identifiable>"],
 "subject": "<stock | sector | macro | crypto | other>"}

If the image is not a chart/graph, say so in headline and leave other
fields null."""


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


def _vision_call(prompt: str, raw: bytes, mime: str, user_text: str,
                 user_id: Optional[str]) -> dict:
    """One image+prompt round-trip through the LLM door → parsed JSON."""
    from app.llm.client import llm_completion
    r = llm_completion(
        model="gpt-4o-mini",   # admin override still applies; must
                               # stay vision-capable to see the image
        timeout=60,
        user_id=user_id,
        messages=[
            {"role": "system", "content": prompt},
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
        return json.loads(text)
    except json.JSONDecodeError:
        return {"_raw": text}


def _pick_symbol(meta: dict) -> Optional[str]:
    for s in meta.get("symbols") or []:
        s = re.sub(r"[^A-Za-z0-9.\-]", "", str(s)).upper()
        if 1 <= len(s) <= 12:
            return s
    return None


def run(body: dict, user_id: Optional[str] = None) -> dict:
    """Three stages: vision identifies the subject → the deterministic
    engine analyzes the real price series → the writer explains the
    verdict. Falls back to a labeled screenshot-only read when no
    series is obtainable."""
    from app.signals.chart_patterns import analyze
    raw, mime = _resolve_input(body)
    hint = (body.get("hint") or "").strip()[:500]
    focus = f" Focus: {hint}" if hint else ""

    meta = _vision_call(_META_PROMPT, raw, mime,
                        "Identify this chart." + focus, user_id)
    sym = _pick_symbol(meta)

    verdict = None
    if sym and meta.get("is_chart", True):
        try:
            verdict = analyze(sym, meta.get("timeframe"))
        except Exception as e:
            logger.info("chart verdict for %s failed: %s", sym, e)

    if verdict:
        out = _vision_call(
            _WRITER_PROMPT.format(verdict=json.dumps(verdict)),
            raw, mime, "Explain this chart's verdict." + focus, user_id)
        mode = "series_verified"
    else:
        out = _vision_call(_FALLBACK_PROMPT, raw, mime,
                           "Analyze this chart." + focus, user_id)
        mode = "screenshot_only"

    if "_raw" in out:
        out = {"headline": None, "what_it_shows": out["_raw"],
               "why_interesting": None, "investor_takeaway": None,
               "caveats": None, "symbols": [], "subject": None}
    out["mime"] = mime
    out["analysis_mode"] = mode
    if verdict:
        out["verdict"] = verdict
        out["symbols"] = out.get("symbols") or [sym]
    return out
