"""Entry point for the NeoLife A-Z product scraper."""

import os

import config
from scraper import download_documents, save_results, scrape_all_products


def main() -> None:
    scraper_dir = os.path.dirname(os.path.abspath(__file__))
    products, http = scrape_all_products()

    if config.DOWNLOAD_DOCUMENTS:
        download_documents(http, products, scraper_dir)

    json_path = save_results(products, scraper_dir)
    with_docs = sum(1 for p in products if p.get("documents"))
    print(f"\nDone — scraped {len(products)} products ({with_docs} with documents)")
    print(f"  JSON: {json_path}")


if __name__ == "__main__":
    main()
