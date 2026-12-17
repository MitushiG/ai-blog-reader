#!/usr/bin/env python3
"""
Zero-dependency official AI lab blog fetcher for:
  - Google Gemini / Google DeepMind (official RSS feeds)
  - OpenAI (official News RSS feed)
  - Anthropic (official /news, /research, /engineering pages)
  - Abundant (official /blog/ page)

Writes normalized posts + clean mobile reader text to docs/data/posts.json.
Runs locally or via GitHub Actions with Python 3.10+ standard library only.
"""

from __future__ import annotations

import concurrent.futures
import email.utils
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT_DIR / "docs" / "data" / "posts.json"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)

MAX_POSTS_PER_LAB = 30
MAX_FULLTEXT_FETCH_PER_LAB = 30
TIMEOUT_SEC = 18


class Redirect308Handler(urllib.request.HTTPRedirectHandler):
    def http_error_308(self, req, fp, code, msg, headers):
        return self.http_error_302(req, fp, 301, msg, headers)


_OPENER = urllib.request.build_opener(Redirect308Handler())


def http_get(url: str, timeout: int = TIMEOUT_SEC) -> tuple[str, str]:
    """Fetch a URL and return (final_url, decoded_text)."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with _OPENER.open(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        return final_url, text


def clean_whitespace(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def strip_html(fragment: str) -> str:
    if not fragment:
        return ""
    fragment = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", fragment, flags=re.I | re.S)
    fragment = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"</(p|div|li|h1|h2|h3|h4|blockquote)>", "\n\n", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return clean_whitespace(fragment)


def normalize_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url.strip())
    scheme = parsed.scheme or "https"
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((scheme, netloc, path, "", ""))


def parse_date(raw: str | None) -> str:
    """Return ISO-8601 UTC date string (YYYY-MM-DDTHH:MM:SSZ) or empty string."""
    if not raw:
        return ""
    s = clean_whitespace(raw)
    if not s:
        return ""

    # RFC 2822 (RSS pubDate)
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        pass

    # ISO-8601 variants
    iso_candidate = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        pass

    # Common human formats: "Dec 9, 2026", "December 9, 2026", "2026-12-09", "9 Dec 2026"
    s_clean = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    for fmt in (
        "%b %d, %Y",
        "%B %d, %Y",
        "%Y-%m-%d",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d %Y",
        "%B %d %Y",
        "%Y/%m/%d",
    ):
        try:
            dt = datetime.strptime(s_clean, fmt).replace(tzinfo=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue

    # Extract embedded Month Day, Year or YYYY-MM-DD
    m = re.search(
        r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
        r"\s+\d{1,2},?\s+\d{4}\b",
        s_clean,
        re.I,
    )
    if m:
        return parse_date(m.group(0))
    m_iso = re.search(r"\b\d{4}-\d{2}-\d{2}\b", s_clean)
    if m_iso:
        return parse_date(m_iso.group(0))
    return ""


class ArticleExtractor(HTMLParser):
    """Lightweight semantic HTML extractor for clean mobile reading."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "button"}
    BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title_chunks: list[str] = []
        self.in_title = False
        self.skip_depth = 0
        self.in_article_depth = 0
        self.in_main_depth = 0
        self.current_block_tag: str | None = None
        self.current_chunks: list[str] = []
        self.article_blocks: list[tuple[str, str]] = []
        self.main_blocks: list[tuple[str, str]] = []
        self.body_blocks: list[tuple[str, str]] = []
        self.time_values: list[str] = []
        self.json_ld_chunks: list[str] = []
        self.in_json_ld = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag == "meta":
            key = (attr_map.get("property") or attr_map.get("name") or "").lower()
            val = attr_map.get("content", "").strip()
            if key and val and key not in self.meta:
                self.meta[key] = val
            return

        if tag == "time":
            dt = attr_map.get("datetime", "").strip()
            if dt:
                self.time_values.append(dt)

        if tag == "script" and "ld+json" in attr_map.get("type", "").lower():
            self.in_json_ld = True
            self.json_ld_chunks = []
            self.skip_depth += 1
            return

        if tag == "title":
            self.in_title = True
            return

        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
            return

        if tag == "article":
            self.in_article_depth += 1
        elif tag == "main":
            self.in_main_depth += 1

        if self.skip_depth == 0 and tag in self.BLOCK_TAGS:
            self._flush_block()
            self.current_block_tag = tag
            self.current_chunks = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "script" and self.in_json_ld:
            self.in_json_ld = False
            self.skip_depth = max(0, self.skip_depth - 1)
            raw_ld = "".join(self.json_ld_chunks).strip()
            if raw_ld:
                self._parse_json_ld(raw_ld)
            return

        if tag == "title":
            self.in_title = False
            return

        if tag in self.SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
            return

        if self.skip_depth == 0 and tag == self.current_block_tag:
            self._flush_block()

        if tag == "article":
            self.in_article_depth = max(0, self.in_article_depth - 1)
        elif tag == "main":
            self.in_main_depth = max(0, self.in_main_depth - 1)

    def handle_data(self, data: str) -> None:
        if self.in_json_ld:
            self.json_ld_chunks.append(data)
            return
        if self.in_title:
            self.title_chunks.append(data)
            return
        if self.skip_depth == 0 and self.current_block_tag is not None:
            self.current_chunks.append(data)

    def _flush_block(self) -> None:
        if not self.current_block_tag:
            return
        text = clean_whitespace("".join(self.current_chunks))
        tag = self.current_block_tag
        self.current_block_tag = None
        self.current_chunks = []
        if len(text) < 20 and tag not in ("h2", "h3"):
            return
        if len(text) < 4:
            return
        pair = (tag, text)
        if self.in_article_depth > 0:
            self.article_blocks.append(pair)
        if self.in_main_depth > 0:
            self.main_blocks.append(pair)
        self.body_blocks.append(pair)

    def _parse_json_ld(self, raw_ld: str) -> None:
        try:
            data = json.loads(raw_ld)
        except json.JSONDecodeError:
            return
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            if "@graph" in item and isinstance(item["@graph"], list):
                items.extend(x for x in item["@graph"] if isinstance(x, dict))
            for k in ("datePublished", "dateCreated", "dateModified"):
                if item.get(k) and "jsonld:date" not in self.meta:
                    self.meta["jsonld:date"] = str(item[k])
            if item.get("headline") and "jsonld:headline" not in self.meta:
                self.meta["jsonld:headline"] = str(item["headline"])
            if item.get("description") and "jsonld:description" not in self.meta:
                self.meta["jsonld:description"] = str(item["description"])
            author = item.get("author")
            if author and "jsonld:author" not in self.meta:
                if isinstance(author, dict) and author.get("name"):
                    self.meta["jsonld:author"] = str(author["name"])
                elif isinstance(author, list):
                    names = [a.get("name") for a in author if isinstance(a, dict) and a.get("name")]
                    if names:
                        self.meta["jsonld:author"] = ", ".join(names[:3])

    def best_blocks(self) -> list[dict[str, str]]:
        self._flush_block()
        chosen = self.article_blocks
        if sum(len(t) for _, t in chosen) < 400:
            chosen = self.main_blocks
        if sum(len(t) for _, t in chosen) < 400:
            chosen = self.body_blocks

        # Deduplicate adjacent identical blocks & cap length for mobile payload
        seen: set[str] = set()
        result: list[dict[str, str]] = []
        total_chars = 0
        for tag, text in chosen:
            if text in seen:
                continue
            # Filter obvious boilerplate lines
            low = text.lower()
            if any(
                junk in low
                for junk in (
                    "cookie policy",
                    "accept all cookies",
                    "all rights reserved",
                    "sign up for our newsletter",
                    "subscribe to our",
                )
            ):
                continue
            seen.add(text)
            kind = "heading" if tag in ("h1", "h2", "h3", "h4") else ("quote" if tag == "blockquote" else ("bullet" if tag == "li" else "p"))
            result.append({"type": kind, "text": text})
            total_chars += len(text)
            if total_chars > 14000 or len(result) >= 65:
                break
        return result


def extract_article_details(url: str) -> dict[str, Any]:
    """Fetch an article page and extract clean metadata + mobile-readable blocks."""
    try:
        _, page_html = http_get(url)
    except Exception:
        return {}

    parser = ArticleExtractor()
    try:
        parser.feed(page_html)
    except Exception:
        return {}

    meta = parser.meta
    title = (
        meta.get("og:title")
        or meta.get("jsonld:headline")
        or meta.get("twitter:title")
        or clean_whitespace("".join(parser.title_chunks))
    )
    # Strip trailing site suffixes like " | Anthropic", " - Abundant"
    title = re.sub(r"\s*[\|\-–—]\s*(Anthropic|Abundant|OpenAI|Google DeepMind|The Keyword).*$", "", title, flags=re.I).strip()

    summary = (
        meta.get("og:description")
        or meta.get("description")
        or meta.get("jsonld:description")
        or meta.get("twitter:description")
        or ""
    )
    summary = clean_whitespace(summary)

    date_raw = (
        meta.get("article:published_time")
        or meta.get("jsonld:date")
        or meta.get("pubdate")
        or meta.get("publish-date")
        or (parser.time_values[0] if parser.time_values else "")
    )
    published_at = parse_date(date_raw)
    if not published_at:
        m_json_dt = re.search(
            r'"(?:publishedOn|publishedAt|datePublished|publishDate)"\s*:\s*"([^"]{8,40})"',
            page_html,
        )
        if m_json_dt:
            published_at = parse_date(m_json_dt.group(1))
    if not published_at:
        m_vis_dt = re.search(
            r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
            r"\s+\d{1,2},\s+20\d{2}\b",
            page_html[:60000],
        )
        if m_vis_dt:
            published_at = parse_date(m_vis_dt.group(0))

    author = meta.get("jsonld:author") or meta.get("author") or ""
    image = meta.get("og:image") or meta.get("twitter:image") or ""
    blocks = parser.best_blocks()

    # Estimate reading time from extracted blocks
    word_count = sum(len(b["text"].split()) for b in blocks)
    read_minutes = max(1, round(word_count / 220)) if word_count >= 120 else 0

    return {
        "title": title,
        "summary": summary,
        "published_at": published_at,
        "author": clean_whitespace(author),
        "image": image,
        "blocks": blocks,
        "read_minutes": read_minutes,
    }


def parse_rss_or_atom(xml_text: str, lab: str, source_label: str) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return posts

    def local(tag: str) -> str:
        return tag.split("}", 1)[-1].lower()

    # RSS 2.0 items
    items = root.findall(".//item")
    if items:
        for item in items[:MAX_POSTS_PER_LAB]:
            title = ""
            link = ""
            pub = ""
            desc = ""
            content_encoded = ""
            categories: list[str] = []
            image = ""
            for child in item:
                t = local(child.tag)
                txt = (child.text or "").strip()
                if t == "title" and not title:
                    title = clean_whitespace(txt)
                elif t == "link" and not link:
                    link = txt
                elif t in ("pubdate", "published", "date") and not pub:
                    pub = txt
                elif t == "description" and not desc:
                    desc = txt
                elif t == "encoded" and not content_encoded:
                    content_encoded = txt
                elif t == "category" and txt:
                    categories.append(clean_whitespace(txt))
                elif t in ("content", "thumbnail", "enclosure") and not image:
                    url_attr = child.attrib.get("url", "")
                    if url_attr and any(ext in url_attr.lower() for ext in (".jpg", ".jpeg", ".png", ".webp", "googleusercontent", "ctfassets")):
                        image = url_attr
            if not link or not title:
                continue
            summary = strip_html(desc)
            if len(summary) > 360:
                summary = summary[:357].rsplit(" ", 1)[0] + "..."
            posts.append(
                {
                    "id": normalize_url(link),
                    "lab": lab,
                    "source": source_label,
                    "title": title,
                    "url": normalize_url(link),
                    "published_at": parse_date(pub),
                    "summary": summary,
                    "tags": categories[:3],
                    "image": image,
                    "author": "",
                    "read_minutes": 0,
                    "blocks": [],
                }
            )
        return posts

    # Atom entries
    for entry in root.iter():
        if local(entry.tag) != "entry":
            continue
        title = ""
        link = ""
        pub = ""
        summary = ""
        for child in entry:
            t = local(child.tag)
            txt = (child.text or "").strip()
            if t == "title":
                title = clean_whitespace(txt)
            elif t == "link":
                href = child.attrib.get("href", "")
                rel = child.attrib.get("rel", "alternate")
                if href and (rel == "alternate" or not link):
                    link = href
            elif t in ("published", "updated") and not pub:
                pub = txt
            elif t in ("summary", "content") and not summary:
                summary = strip_html(txt)
        if not link or not title:
            continue
        if len(summary) > 360:
            summary = summary[:357].rsplit(" ", 1)[0] + "..."
        posts.append(
            {
                "id": normalize_url(link),
                "lab": lab,
                "source": source_label,
                "title": title,
                "url": normalize_url(link),
                "published_at": parse_date(pub),
                "summary": summary,
                "tags": [],
                "image": "",
                "author": "",
                "read_minutes": 0,
                "blocks": [],
            }
        )
    return posts[:MAX_POSTS_PER_LAB]


def fetch_gemini() -> list[dict[str, Any]]:
    feeds = [
        ("https://blog.google/products/gemini/rss/", "Google Gemini Blog"),
        ("https://blog.google/technology/google-deepmind/rss/", "Google DeepMind Blog"),
    ]
    by_url: dict[str, dict[str, Any]] = {}
    for feed_url, label in feeds:
        try:
            _, xml_text = http_get(feed_url)
            for p in parse_rss_or_atom(xml_text, "gemini", label):
                if p["url"] not in by_url:
                    by_url[p["url"]] = p
        except Exception as e:
            print(f"[warn] Gemini feed failed ({feed_url}): {e}", file=sys.stderr)
    posts = sorted(by_url.values(), key=lambda x: x.get("published_at") or "", reverse=True)
    return posts[:MAX_POSTS_PER_LAB]


def fetch_openai() -> list[dict[str, Any]]:
    feed_url = "https://openai.com/news/rss.xml"
    try:
        _, xml_text = http_get(feed_url)
        return parse_rss_or_atom(xml_text, "openai", "OpenAI News")
    except Exception as e:
        print(f"[warn] OpenAI feed failed ({feed_url}): {e}", file=sys.stderr)
        return []


class LinkListParser(HTMLParser):
    """Collect anchor href + visible inner text from index pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            href = attr_map.get("href", "").strip()
            if href:
                self._href = href
                self._chunks = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            txt = clean_whitespace(" ".join(self._chunks))
            self.links.append((self._href, txt))
            self._href = None
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._chunks.append(data)


def fetch_anthropic() -> list[dict[str, Any]]:
    pages = [
        ("https://www.anthropic.com/news", "/news/", "Anthropic News"),
        ("https://www.anthropic.com/engineering", "/engineering/", "Anthropic Engineering"),
        ("https://www.anthropic.com/research", "/research/", "Anthropic Research"),
    ]
    found: dict[str, dict[str, Any]] = {}
    for index_url, prefix, label in pages:
        try:
            _, page_html = http_get(index_url)
        except Exception as e:
            print(f"[warn] Anthropic page failed ({index_url}): {e}", file=sys.stderr)
            continue
        lp = LinkListParser()
        try:
            lp.feed(page_html)
        except Exception:
            continue
        for href, link_text in lp.links:
            abs_url = urllib.parse.urljoin(index_url, href)
            parsed = urllib.parse.urlsplit(abs_url)
            if "anthropic.com" not in parsed.netloc.lower():
                continue
            if not parsed.path.startswith(prefix):
                continue
            slug = parsed.path[len(prefix) :].strip("/")
            if not slug or "/" in slug:
                continue
            norm = normalize_url(abs_url)
            if norm in found:
                continue
            date_guess = parse_date(link_text)
            # Clean title guess from anchor text
            title_guess = re.sub(
                r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b",
                "",
                link_text,
                flags=re.I,
            )
            title_guess = clean_whitespace(title_guess)
            if len(title_guess) < 6 or len(title_guess) > 180:
                title_guess = slug.replace("-", " ").title()
            found[norm] = {
                "id": norm,
                "lab": "anthropic",
                "source": label,
                "title": title_guess,
                "url": norm,
                "published_at": date_guess,
                "summary": "",
                "tags": [label.replace("Anthropic ", "")],
                "image": "",
                "author": "",
                "read_minutes": 0,
                "blocks": [],
            }
            if len(found) >= MAX_POSTS_PER_LAB:
                break

    posts = list(found.values())
    posts.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return posts[:MAX_POSTS_PER_LAB]


def fetch_abundant() -> list[dict[str, Any]]:
    index_url = "https://www.abundant.ai/blog/"
    found: dict[str, dict[str, Any]] = {}
    try:
        _, page_html = http_get(index_url)
    except Exception as e:
        print(f"[warn] Abundant blog failed ({index_url}): {e}", file=sys.stderr)
        return []

    lp = LinkListParser()
    try:
        lp.feed(page_html)
    except Exception:
        return []

    for href, link_text in lp.links:
        abs_url = urllib.parse.urljoin(index_url, href)
        parsed = urllib.parse.urlsplit(abs_url)
        if "abundant.ai" not in parsed.netloc.lower():
            continue
        if not parsed.path.startswith("/blog/"):
            continue
        slug = parsed.path[len("/blog/") :].strip("/")
        if not slug:
            continue
        norm = normalize_url(abs_url)
        if norm in found:
            continue
        date_guess = parse_date(link_text)
        title_guess = re.sub(
            r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b",
            "",
            link_text,
            flags=re.I,
        )
        title_guess = clean_whitespace(title_guess)
        if len(title_guess) < 4 or len(title_guess) > 180:
            title_guess = slug.replace("-", " ").title()
        found[norm] = {
            "id": norm,
            "lab": "abundant",
            "source": "Abundant Blog",
            "title": title_guess,
            "url": norm,
            "published_at": date_guess,
            "summary": "",
            "tags": ["Research"],
            "image": "",
            "author": "",
            "read_minutes": 0,
            "blocks": [],
        }

    posts = list(found.values())
    posts.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return posts[:MAX_POSTS_PER_LAB]


def load_existing() -> dict[str, dict[str, Any]]:
    if not OUTPUT_PATH.exists():
        return {}
    try:
        data = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        return {p["id"]: p for p in data.get("posts", []) if isinstance(p, dict) and p.get("id")}
    except Exception:
        return {}


def enrich_post(post: dict[str, Any]) -> dict[str, Any]:
    details = extract_article_details(post["url"])
    if not details:
        return post
    if details.get("title") and (len(post["title"]) < 8 or post["lab"] in ("anthropic", "abundant")):
        post["title"] = details["title"]
    if details.get("summary") and (not post["summary"] or len(post["summary"]) < 40):
        post["summary"] = details["summary"]
    if details.get("published_at") and not post["published_at"]:
        post["published_at"] = details["published_at"]
    if details.get("author") and not post["author"]:
        post["author"] = details["author"]
    if details.get("image") and not post["image"]:
        post["image"] = details["image"]
    if details.get("blocks"):
        post["blocks"] = details["blocks"]
        post["read_minutes"] = details.get("read_minutes", 0)
    return post


def main() -> int:
    existing = load_existing()

    fetchers = {
        "gemini": fetch_gemini,
        "openai": fetch_openai,
        "anthropic": fetch_anthropic,
        "abundant": fetch_abundant,
    }

    fetched_by_lab: dict[str, list[dict[str, Any]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {pool.submit(fn): lab for lab, fn in fetchers.items()}
        for fut in concurrent.futures.as_completed(future_map):
            lab = future_map[fut]
            try:
                fetched_by_lab[lab] = fut.result()
            except Exception as e:
                print(f"[warn] Fetcher crashed for {lab}: {e}", file=sys.stderr)
                fetched_by_lab[lab] = []

    merged: dict[str, dict[str, Any]] = {}
    to_enrich: list[dict[str, Any]] = []

    for lab, posts in fetched_by_lab.items():
        enriched_count = 0
        for p in posts:
            prev = existing.get(p["id"])
            if prev and prev.get("blocks"):
                # Keep previously extracted reader blocks & enriched metadata
                p["blocks"] = prev["blocks"]
                p["read_minutes"] = prev.get("read_minutes", 0)
                if not p["published_at"] and prev.get("published_at"):
                    p["published_at"] = prev["published_at"]
                if not p["summary"] and prev.get("summary"):
                    p["summary"] = prev["summary"]
                if not p["author"] and prev.get("author"):
                    p["author"] = prev["author"]
                if not p["image"] and prev.get("image"):
                    p["image"] = prev["image"]
                if prev.get("title") and lab in ("anthropic", "abundant"):
                    p["title"] = prev["title"]
            elif enriched_count < MAX_FULLTEXT_FETCH_PER_LAB:
                to_enrich.append(p)
                enriched_count += 1
            merged[p["id"]] = p

    # Preserve older cached posts if a lab fetch temporarily fails
    for lab in fetchers:
        if not fetched_by_lab.get(lab):
            for pid, prev in existing.items():
                if prev.get("lab") == lab and pid not in merged:
                    merged[pid] = prev

    if to_enrich:
        print(f"Enriching {len(to_enrich)} new/unextracted articles...", file=sys.stderr)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for updated in pool.map(enrich_post, to_enrich):
                merged[updated["id"]] = updated

    all_posts = list(merged.values())
    all_posts.sort(key=lambda x: (x.get("published_at") or "0000-00-00", x.get("title") or ""), reverse=True)

    counts = {lab: sum(1 for p in all_posts if p["lab"] == lab) for lab in fetchers}
    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "counts": counts,
        "posts": all_posts,
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(all_posts)} posts to {OUTPUT_PATH} — counts: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
