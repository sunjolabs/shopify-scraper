#!/usr/bin/env python3
"""
Shopify Scraper - export every product from your Shopify store to CSV or JSON.

Uses the official Shopify GraphQL Admin API, so it only works on stores you own
or manage. Don't have admin access? See https://prodsift.com

Usage:
    python shopify_scraper.py your-store --client-id xxx --client-secret yyy
    python shopify_scraper.py your-store --token shpat_xxx
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from typing import Any, Iterator

import requests

__version__ = "1.0.0"

API_VERSION = "2026-10"
PAGE_SIZE = 50  # keeps each query well under Shopify's 1,000-point cost limit
MEDIA_PER_PRODUCT = 10
TIMEOUT = 30
MAX_RETRIES = 5
USER_AGENT = f"shopify-scraper/{__version__} (+https://github.com/sunjolabs/shopify-scraper)"

PRODUCTS_QUERY = """
query Products($first: Int!, $after: String, $query: String) {
  products(first: $first, after: $after, query: $query, sortKey: ID) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      legacyResourceId
      title
      handle
      status
      vendor
      productType
      tags
      createdAt
      updatedAt
      onlineStoreUrl
      totalInventory
      descriptionHtml
      variantsCount { count }
      priceRangeV2 {
        minVariantPrice { amount currencyCode }
        maxVariantPrice { amount currencyCode }
      }
      media(first: %d) {
        nodes {
          ... on MediaImage { image { url } }
        }
      }
    }
  }
}
""" % MEDIA_PER_PRODUCT

CSV_FIELDS = [
    "id",
    "title",
    "handle",
    "status",
    "vendor",
    "product_type",
    "tags",
    "price_min",
    "price_max",
    "currency",
    "variants_count",
    "total_inventory",
    "images",
    "url",
    "created_at",
    "updated_at",
    "description_html",
]


class ScraperError(Exception):
    pass


def shop_domain(value: str) -> str:
    """Accept 'my-store', 'my-store.myshopify.com' or a full admin/store URL."""
    value = value.strip().lower()
    match = re.search(r"admin\.shopify\.com/store/([a-z0-9-]+)", value)
    if match:
        value = match.group(1)
    value = re.sub(r"^https?://", "", value).split("/")[0]
    if not value.endswith(".myshopify.com"):
        if "." in value:
            raise ScraperError(
                f"Use your store's myshopify.com address (e.g. your-store.myshopify.com), not '{value}'. "
                "You'll find it in Settings > Domains."
            )
        value = f"{value}.myshopify.com"
    return value


class ShopifyClient:
    def __init__(
        self,
        shop: str,
        token: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        api_version: str = API_VERSION,
        base_url: str | None = None,
    ) -> None:
        self.shop = shop
        self.base_url = base_url or f"https://{shop}"
        self.api_version = api_version
        self.client_id = client_id
        self.client_secret = client_secret
        self.token = token
        self.token_expires_at = float("inf") if token else 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    # Apps created in the Dev Dashboard (all new apps since January 2026) don't show a
    # token. You swap the client ID and secret for one, and it lasts 24 hours.
    def _ensure_token(self) -> str:
        if self.token and time.time() < self.token_expires_at - 60:
            return self.token
        if not (self.client_id and self.client_secret):
            raise ScraperError("No access token. Pass --token, or --client-id and --client-secret.")
        try:
            resp = self.session.post(
                f"{self.base_url}/admin/oauth/access_token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                headers={"Accept": "application/json"},
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise ScraperError(f"Could not reach {self.shop}: {exc}") from exc
        if resp.status_code != 200:
            detail = ""
            try:
                body = resp.json()
                detail = body.get("error_description") or body.get("error") or ""
            except ValueError:
                pass
            raise ScraperError(
                f"Shopify didn't issue an access token ({resp.status_code}{': ' + detail if detail else ''}). "
                "Check the client ID and secret, that the app is installed on this store, and that the app "
                "and store are in the same Shopify organization."
            )
        body = resp.json()
        self.token = body["access_token"]
        self.token_expires_at = time.time() + float(body.get("expires_in", 86399))
        return self.token

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/admin/api/{self.api_version}/graphql.json"
        for attempt in range(MAX_RETRIES + 1):
            headers = {
                "X-Shopify-Access-Token": self._ensure_token(),
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            try:
                resp = self.session.post(
                    url, json={"query": query, "variables": variables}, headers=headers, timeout=TIMEOUT
                )
            except requests.RequestException as exc:
                if attempt == MAX_RETRIES:
                    raise ScraperError(f"Could not reach {self.shop}: {exc}") from exc
                time.sleep(backoff_seconds(attempt))
                continue

            if resp.status_code == 401:
                if self.client_id and attempt == 0:
                    self.token_expires_at = 0  # token expired mid-run: fetch a fresh one
                    continue
                raise ScraperError("Shopify rejected the access token. Check it and that the app is still installed.")
            if resp.status_code == 403:
                raise ScraperError(
                    "The app doesn't have permission to read products. Add the read_products scope to the app, "
                    "then release and reinstall it."
                )
            if resp.status_code == 404:
                raise ScraperError(f"Store not found: {self.shop}")
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == MAX_RETRIES:
                    raise ScraperError(f"Shopify kept failing ({resp.status_code}) after {MAX_RETRIES} retries.")
                time.sleep(retry_after(resp) or backoff_seconds(attempt))
                continue

            body = resp.json()
            errors = body.get("errors")
            if errors:
                if any((e.get("extensions") or {}).get("code") == "THROTTLED" for e in errors):
                    time.sleep(backoff_seconds(attempt))
                    continue
                if any((e.get("extensions") or {}).get("code") == "ACCESS_DENIED" for e in errors):
                    raise ScraperError(
                        "Access denied. Give the app the read_products scope, then release and reinstall it."
                    )
                raise ScraperError("; ".join(e.get("message", str(e)) for e in errors))

            self._respect_rate_limit(body)
            return body["data"]
        raise ScraperError("Shopify kept throttling the requests. Try again in a minute.")

    @staticmethod
    def _respect_rate_limit(body: dict[str, Any]) -> None:
        cost = (body.get("extensions") or {}).get("cost") or {}
        status = cost.get("throttleStatus") or {}
        available = status.get("currentlyAvailable")
        restore = status.get("restoreRate")
        needed = cost.get("requestedQueryCost")
        if available is None or not restore or not needed:
            return
        if available < needed:
            time.sleep((needed - available) / restore)

    def products(self, search: str | None) -> Iterator[dict[str, Any]]:
        cursor = None
        while True:
            data = self.graphql(PRODUCTS_QUERY, {"first": PAGE_SIZE, "after": cursor, "query": search})
            connection = data["products"]
            yield from connection["nodes"]
            if not connection["pageInfo"]["hasNextPage"]:
                return
            cursor = connection["pageInfo"]["endCursor"]


def retry_after(resp: requests.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    try:
        return float(value) if value else None
    except ValueError:
        return None


def backoff_seconds(attempt: int) -> float:
    return min(2 ** attempt * 2, 30)


def to_row(product: dict[str, Any]) -> dict[str, Any]:
    prices = product.get("priceRangeV2") or {}
    low = prices.get("minVariantPrice") or {}
    high = prices.get("maxVariantPrice") or {}
    images = [
        (node.get("image") or {}).get("url", "")
        for node in (product.get("media") or {}).get("nodes") or []
        if node.get("image")
    ]
    return {
        "id": product.get("legacyResourceId", ""),
        "title": product.get("title", ""),
        "handle": product.get("handle", ""),
        "status": product.get("status", ""),
        "vendor": product.get("vendor", ""),
        "product_type": product.get("productType", ""),
        "tags": " | ".join(product.get("tags") or []),
        "price_min": low.get("amount", ""),
        "price_max": high.get("amount", ""),
        "currency": low.get("currencyCode", ""),
        "variants_count": (product.get("variantsCount") or {}).get("count", ""),
        "total_inventory": "" if product.get("totalInventory") is None else product["totalInventory"],
        "images": " | ".join(images),
        "url": product.get("onlineStoreUrl") or "",
        "created_at": product.get("createdAt", ""),
        "updated_at": product.get("updatedAt", ""),
        "description_html": product.get("descriptionHtml", ""),
    }


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export every product from your Shopify store using the official GraphQL Admin API.",
    )
    parser.add_argument("store", help="Your store, e.g. your-store or your-store.myshopify.com")
    parser.add_argument("--client-id", default=os.environ.get("SHOPIFY_CLIENT_ID"), help="App client ID (or set SHOPIFY_CLIENT_ID)")
    parser.add_argument(
        "--client-secret",
        default=os.environ.get("SHOPIFY_CLIENT_SECRET"),
        help="App client secret (or set SHOPIFY_CLIENT_SECRET)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("SHOPIFY_ACCESS_TOKEN"),
        help="Admin API access token from an older custom app (or set SHOPIFY_ACCESS_TOKEN)",
    )
    parser.add_argument("--csv", dest="csv_path", default=None, help="CSV output file (default: products.csv)")
    parser.add_argument("--json", dest="json_path", default=None, help="Also/instead write the full raw JSON here")
    parser.add_argument(
        "--status",
        default="active",
        choices=["active", "draft", "archived", "any"],
        help="Which products to export (default: active)",
    )
    parser.add_argument("--api-version", default=API_VERSION, help=f"Admin API version (default: {API_VERSION})")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if not args.csv_path and not args.json_path:
        args.csv_path = "products.csv"
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.token and not (args.client_id and args.client_secret):
        log(
            "Credentials are required: pass --client-id and --client-secret (apps from the Dev Dashboard), "
            "or --token (older custom apps).\n"
            "See the README for the two-minute setup.\n"
            "Don't have admin access to this store? Use https://prodsift.com/shopify-scraper instead."
        )
        return 2

    try:
        client = ShopifyClient(
            shop_domain(args.store),
            token=args.token,
            client_id=args.client_id,
            client_secret=args.client_secret,
            api_version=args.api_version,
        )
        search = None if args.status == "any" else f"status:{args.status}"
        products: list[dict[str, Any]] = []
        for product in client.products(search):
            products.append(product)
            if len(products) % 250 == 0:
                log(f"  {len(products)} products...")
    except ScraperError as exc:
        log(f"Error: {exc}")
        return 1
    except KeyboardInterrupt:
        log("Stopped.")
        return 130

    if args.csv_path:
        with open(args.csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(to_row(p) for p in products)
        log(f"Saved {len(products)} products to {args.csv_path}")

    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as f:
            json.dump(products, f, ensure_ascii=False, indent=2)
        log(f"Saved {len(products)} products to {args.json_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
