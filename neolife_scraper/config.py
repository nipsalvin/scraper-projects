"""NeoLife scraper settings."""

BASE_URL = "https://shopneolife.com"
ATOZ_URL = f"{BASE_URL}/www/shop/atoz"
CHANGE_COUNTRY_URL = f"{BASE_URL}/www/shopping/changeshoppingcountry"
ITEM_LIST_URL = f"{BASE_URL}/www/shopping/getitemlist"

# Shopping country (prices/catalog depend on it). Kenya per request.
COUNTRY_CODE = "KE"

# Category slug used on the shop site for the A-Z listing
ATOZ_CATEGORY_NAME = "atoz"

# Content (CMS) + asset hosts used by the site's own front-end JS
CONTENT_JSON_URL = "https://content.neolife.com/{country}/product/{key}/index.json"
DOC_URL = (
    "https://s3-us-west-1.amazonaws.com/static.neolife.com/market/"
    "{country}/product/{key}/{type}.pdf"
)
SKU_IMAGE_URL = (
    "https://s3-us-west-1.amazonaws.com/static.neolife.com/market/"
    "{country}/sku/{code}/{name}.jpg"
)
# (document type, flag in the product JSON "tags" that says it exists)
DOCUMENT_TYPES = (("fastfacts", "has_fastfacts"), ("label", "has_label"))
IMAGE_NAMES = ("landingpage_l", "ingredients_l")

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# Rate limiting: minimum seconds between requests (POSTs are slower)
GET_MIN_INTERVAL = 0.5
POST_MIN_INTERVAL = 1.5

REQUEST_TIMEOUT = 30
MAX_RETRIES = 3

# content.neolife.com serves an incomplete certificate chain, so strict
# verification fails. Only that host is relaxed; shopneolife.com stays verified.
CONTENT_HOST = "content.neolife.com"
VERIFY_CONTENT_HOST_SSL = False

# Set to an int to scrape only the first N products (handy for testing)
LIMIT = None

# Output (written relative to this scraper's directory)
OUTPUT_DIR = "output"
OUTPUT_JSON = "products.json"
DOWNLOAD_DOCUMENTS = True  # also download the PDFs into output/documents
DOCUMENTS_DIR = "documents"
