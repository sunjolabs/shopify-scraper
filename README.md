# Shopify Scraper

Export every product from a Shopify store to **CSV** or **JSON** with one command. This free, open-source Python script uses the official Shopify GraphQL Admin API. It handles pagination, access tokens and Shopify's rate limits for you.

> **Don't have admin access to the store?**
> This script needs the store's API credentials, so it only works on stores you own or manage.
> To scrape products from **any** Shopify store, including ones that block scrapers, use **[ProdSift](https://prodsift.com/shopify-scraper)**. It needs no code or credentials and gives you a clean CSV in minutes.

## What it exports

One row per product, with the values exactly as Shopify returns them:

| Column | |
|---|---|
| `id`, `title`, `handle`, `status`, `vendor`, `product_type` | Product basics |
| `tags` | Separated by ` \| ` |
| `price_min`, `price_max`, `currency` | Price range across variants |
| `variants_count`, `total_inventory` | Variants and stock |
| `images` | Up to 10 image URLs, separated by ` \| ` |
| `url`, `created_at`, `updated_at` | Storefront link and dates |
| `description_html` | HTML |

Use `--json` to get the raw API data for every product.

## Install

Requires Python 3.9 or newer.

```bash
git clone https://github.com/sunjolabs/shopify-scraper.git
cd shopify-scraper
pip install -r requirements.txt
```

## Get your API credentials

Since January 2026, new Shopify apps are created in the **Dev Dashboard**. Instead of a token, you get a client ID and secret, and the script swaps them for a token automatically.

1. Open the [Dev Dashboard](https://dev.shopify.com/dashboard) with the account that owns the store, and **create an app**.
2. Create a version of the app with the **`read_products`** access scope, then **release** it.
3. **Install** the app on your store.
4. In the app's **Settings**, copy the **Client ID** and **Client secret**.

The app and the store must belong to the same Shopify organization. The script only reads products and never changes anything in your store.

**Already have an older custom app** made in the Shopify admin with an Admin API access token (`shpat_…`)? It still works. Pass it with `--token` instead.

## Usage

```bash
python shopify_scraper.py your-store --client-id xxx --client-secret yyy
```

The store can be `your-store`, `your-store.myshopify.com` or your admin URL (`https://admin.shopify.com/store/your-store`). This saves `products.csv` in the current folder.

To keep credentials out of your shell history, set them as environment variables:

```bash
export SHOPIFY_CLIENT_ID=xxx
export SHOPIFY_CLIENT_SECRET=yyy
python shopify_scraper.py your-store
```

(Or `SHOPIFY_ACCESS_TOKEN` for an older custom app.)

### Options

| Option | Default | |
|---|---|---|
| `--csv FILE` | `products.csv` | Where to save the CSV |
| `--json FILE` | | Save the raw JSON as well (or instead) |
| `--status` | `active` | `active`, `draft`, `archived` or `any` |
| `--api-version` | `2026-10` | Shopify Admin API version |

```bash
# Every product, including drafts and archived ones, as CSV and JSON
python shopify_scraper.py your-store --status any --csv all.csv --json all.json
```

## Troubleshooting

**"Shopify didn't issue an access token"**: check the client ID and secret, that the app is installed on the store, and that the app and store are in the same organization.

**"Access denied" or "doesn't have permission to read products"**: add the `read_products` scope to the app, release a new version, and reinstall it.

**"Use your store's myshopify.com address"**: the Admin API only answers on `your-store.myshopify.com`, not your custom domain. You'll find the address in **Settings → Domains**.

## Scraping stores you don't own

The Admin API only opens with the store owner's credentials. To export products from a competitor, a supplier or any public Shopify store, use **[ProdSift](https://prodsift.com/shopify-scraper)**:

- **No code or credentials.** Paste the store URL and download a CSV.
- **Variants, images and descriptions** are already formatted for import, and up to 25,000 products per store.
- **Stores that block scrapers** work through the free [Chrome extension](https://prodsift.com/chrome-extension).
- **WooCommerce stores too:** see the [WooCommerce scraper](https://prodsift.com/woocommerce-scraper).

## Related

- [woocommerce-scraper](https://github.com/sunjolabs/woocommerce-scraper): the same for WooCommerce stores.

## License

MIT. See [LICENSE](LICENSE).
