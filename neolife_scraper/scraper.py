"""Scraper for shopneolife.com A-Z product listing (plain HTTP, no browser).

The listing is loaded by the site via AJAX (`/www/shopping/getitemlist`), and
product descriptions/documents come from the NeoLife CMS (content.neolife.com).
We call the same endpoints directly.
"""

import json
import os
import re
import time
from typing import Any
from urllib.parse import urlparse

import requests
import urllib3
from bs4 import BeautifulSoup

import config

if not config.VERIFY_CONTENT_HOST_SSL:
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class RateLimitedSession:
    """requests.Session with per-method minimum intervals and retries."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": config.USER_AGENT})
        self._last: dict[str, float] = {"GET": 0.0, "POST": 0.0}

    def _throttle(self, method: str) -> None:
        # HEAD shares the GET bucket; anything else is treated like POST
        method = "GET" if method == "HEAD" else method
        interval = (
            config.GET_MIN_INTERVAL if method == "GET" else config.POST_MIN_INTERVAL
        )
        self._last.setdefault(method, 0.0)
        wait = self._last[method] + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last[method] = time.monotonic()

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        host = urlparse(url).hostname
        if host == config.CONTENT_HOST:
            kwargs.setdefault("verify", config.VERIFY_CONTENT_HOST_SSL)
        kwargs.setdefault("timeout", config.REQUEST_TIMEOUT)

        last_exc: Exception | None = None
        for attempt in range(1, config.MAX_RETRIES + 1):
            self._throttle(method)
            try:
                resp = self.session.request(method, url, **kwargs)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(f"{resp.status_code} for {url}")
                return resp
            except requests.RequestException as exc:
                last_exc = exc
                time.sleep(2 * attempt)
        raise RuntimeError(f"Request failed after retries: {url}") from last_exc

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("POST", url, **kwargs)

    def head(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("HEAD", url, **kwargs)


def set_shopping_country(http: RateLimitedSession, country: str) -> None:
    http.get(config.ATOZ_URL)  # establishes the session cookie
    resp = http.post(
        config.CHANGE_COUNTRY_URL,
        json={"countryCode": country},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    resp.raise_for_status()
    if not resp.json().get("success"):
        raise RuntimeError(f"Could not switch shopping country to {country}")


def get_atoz_category_id(http: RateLimitedSession) -> int:
    """The A-Z category ID differs per country, so read it from the page."""
    html = http.get(config.ATOZ_URL).text
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one(f'[data-category][data-name="{config.ATOZ_CATEGORY_NAME}"]')
    if not node:
        raise RuntimeError("A-Z category not found on the page")
    return int(node["data-category"])


def fetch_listing_html(http: RateLimitedSession, category_id: int) -> str:
    resp = http.post(
        config.ITEM_LIST_URL,
        json={"categoryID": category_id},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("success"):
        raise RuntimeError("Item list request was not successful")
    return data["html"]


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_listing(html: str) -> list[dict[str, Any]]:
    """Parse product cards from the item-list HTML fragment."""
    soup = BeautifulSoup(html, "html.parser")
    products: list[dict[str, Any]] = []
    seen: set[str] = set()

    for card in soup.select("[data-itemcode]"):
        code = card["data-itemcode"]
        if code in seen:
            continue
        seen.add(code)

        link = card.select_one(".itemdescription a")
        sku_text = clean(card.select_one(".sku").get_text()) if card.select_one(".sku") else ""
        pv = re.search(r"([\d,.]+)\s*PV", sku_text)
        bv = re.search(r"([\d,.]+)\s*BV", sku_text)

        prices: dict[str, str] = {}
        for block in card.select(".price-green, .price > div"):
            span = block.find("span")
            if span:
                label = clean(block.get_text().replace(span.get_text(), ""))
                prices[label] = clean(span.get_text())

        item_id = card.select_one("input#ItemID")
        products.append(
            {
                "item_code": code,
                "item_id": item_id["value"] if item_id else None,
                "name": clean(link.get_text()) if link else None,
                "url": f"{config.BASE_URL}{link['href']}" if link else None,
                "sku_text": sku_text,
                "pv": pv.group(1) if pv else None,
                "bv": bv.group(1) if bv else None,
                "prices": prices,
            }
        )
    return products


def get_cms_key(http: RateLimitedSession, product_url: str) -> str | None:
    """CMS product key (e.g. 'AloeVeraGel') is embedded in the detail page."""
    html = http.get(product_url).text
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one('[data-cms-section="product-details"][data-cms-product]')
    return node["data-cms-product"] if node else None


def fetch_cms_json(http: RateLimitedSession, key: str) -> dict[str, Any] | None:
    url = config.CONTENT_JSON_URL.format(country=config.COUNTRY_CODE.lower(), key=key)
    resp = http.get(url)
    if resp.status_code != 200:
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def html_to_text(html: str) -> str:
    return clean(BeautifulSoup(html or "", "html.parser").get_text(" "))


def exists(http: RateLimitedSession, url: str) -> bool:
    return http.head(url).status_code == 200


def build_documents(
    http: RateLimitedSession, key: str, cms: dict[str, Any] | None
) -> list[dict[str, str]]:
    """Fast Facts / Label PDFs flagged in the CMS, plus any PDFs linked in text."""
    docs: list[dict[str, str]] = []
    country = config.COUNTRY_CODE.lower()
    tags = (cms or {}).get("tags", {})

    # Multi-item products point at component products that carry the PDFs.
    keys = [key]
    extended = (cms or {}).get("extended") or {}
    keys += list(extended.get("components", []))

    for k in keys:
        k_tags = tags
        if k != key:
            comp = fetch_cms_json(http, k)
            k_tags = (comp or {}).get("tags", {})
        for doc_type, flag in config.DOCUMENT_TYPES:
            if k_tags.get(flag):
                url = config.DOC_URL.format(country=country, key=k, type=doc_type)
                docs.append({"type": doc_type, "component": k, "url": url})

    # Any other PDFs linked from the CMS text fields
    if cms:
        for url in re.findall(r'href=["\']([^"\']+\.pdf)["\']', json.dumps(cms)):
            url = url.replace("\\", "")
            if url not in {d["url"] for d in docs}:
                docs.append({"type": "linked", "component": key, "url": url})
    return docs


def build_images(http: RateLimitedSession, code: str) -> dict[str, str]:
    country = config.COUNTRY_CODE.lower()
    images: dict[str, str] = {}
    for name in config.IMAGE_NAMES:
        url = config.SKU_IMAGE_URL.format(country=country, code=code, name=name)
        if exists(http, url):
            images[name] = url
    return images


def extract_description(cms: dict[str, Any] | None, lang: str = "en") -> dict[str, Any]:
    detail = (cms or {}).get("detail", {})
    out: dict[str, Any] = {}
    for field in ("overview", "benefits", "details", "usage", "usagefull",
                  "media", "pmedia", "scientific", "neolife", "slogan"):
        html = (detail.get(field) or {}).get(lang, "")
        if clean(html):
            out[field] = {"html": html.strip(), "text": html_to_text(html)}
    if detail.get("keywords"):
        out["keywords"] = detail["keywords"]
    return out


def download_documents(
    http: RateLimitedSession, products: list[dict[str, Any]], base_dir: str
) -> None:
    out_dir = os.path.join(base_dir, config.OUTPUT_DIR, config.DOCUMENTS_DIR)
    os.makedirs(out_dir, exist_ok=True)
    for product in products:
        for doc in product.get("documents", []):
            filename = f"{product['item_code']}_{doc['component']}_{doc['type']}.pdf"
            path = os.path.join(out_dir, filename)
            if os.path.exists(path):
                doc["file"] = os.path.relpath(path, base_dir)
                continue
            resp = http.get(doc["url"])
            if resp.status_code == 200:
                with open(path, "wb") as fh:
                    fh.write(resp.content)
                doc["file"] = os.path.relpath(path, base_dir)


def scrape_all_products() -> tuple[list[dict[str, Any]], RateLimitedSession]:
    http = RateLimitedSession()
    print(f"Switching shopping country to {config.COUNTRY_CODE} ...")
    set_shopping_country(http, config.COUNTRY_CODE)

    category_id = get_atoz_category_id(http)
    print(f"A-Z category ID: {category_id}")

    products = parse_listing(fetch_listing_html(http, category_id))
    if config.LIMIT:
        products = products[: config.LIMIT]
    print(f"Found {len(products)} products")

    for i, product in enumerate(products, 1):
        print(f"[{i}/{len(products)}] {product['name']}")
        try:
            key = get_cms_key(http, product["url"])
            cms = fetch_cms_json(http, key) if key else None
            product["cms_key"] = key
            product["description"] = extract_description(cms)
            product["documents"] = build_documents(http, key, cms) if key else []
            product["images"] = build_images(http, product["item_code"])
            # Letter the product is listed under on the A-Z page
            product["letter"] = (product["name"] or "?")[0].upper()
        except Exception as exc:  # keep going; record the failure
            product["error"] = str(exc)
            print(f"  ! failed: {exc}")
    return products, http


def save_results(products: list[dict[str, Any]], base_dir: str) -> str:
    out_dir = os.path.join(base_dir, config.OUTPUT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, config.OUTPUT_JSON)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(
            {"country": config.COUNTRY_CODE, "source": config.ATOZ_URL,
             "count": len(products), "products": products},
            fh, ensure_ascii=False, indent=2,
        )
    return path
