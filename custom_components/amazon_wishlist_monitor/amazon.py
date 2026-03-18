"""Amazon printview scraping and login helpers."""

from __future__ import annotations

from dataclasses import dataclass
from html import unescape
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from aiohttp import ClientSession  # type: ignore

WISHLIST_TITLE_RE = re.compile(
    r"<title>\s*(.*?)\s*</title>", re.IGNORECASE | re.DOTALL)
WISHLIST_ID_RE = re.compile(r"^[A-Z0-9]+$", re.IGNORECASE)
PRINTVIEW_PATH_RE = re.compile(
    r"^/hz/wishlist/(?:ls|printview)/(?P<list_id>[A-Z0-9]+)$",
    re.IGNORECASE,
)
PRINTVIEW_ROW_RE = re.compile(
    r'<tr[^>]+id="tableRow_(?P<item_id>[^"]+)"[^>]*>'
    r"(?P<body>.*?)</tr>",
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_ROW_TITLE_RE = re.compile(
    r'<span[^>]*class="[^"]*a-text-bold[^"]*"[^>]*>(?P<title>.*?)</span>',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_ROW_ITEM_NAME_RE = re.compile(
    r'<[^>]+id="itemName_[^"]+"[^>]*>(?P<title>.*?)</[^>]+>',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_ROW_LINK_TITLE_RE = re.compile(
    r'<a[^>]+href="[^"]*/(?:dp|gp/product)/[A-Z0-9]{10}[^"]*"[^>]*>(?P<title>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_ROW_ALT_RE = re.compile(
    r'<img[^>]+alt="(?P<title>[^"]+)"',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_ROW_ITEM_KEY_RE = re.compile(
    r'data-itemid="(?P<item_id>[^"]+)"',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_ROW_PRODUCT_RE = re.compile(
    r'href="[^"]*/(?:dp|gp/product)/(?P<asin>[A-Z0-9]{10})(?:[/?"][^"]*)?"',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_INFO_RE = re.compile(
    r'<script[^>]*data-a-state="\{&quot;key&quot;:&quot;printViewInfo&quot;\}"[^>]*>(?P<body>.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
PRINTVIEW_SEE_MORE_RE = re.compile(
    r'<a[^>]+href="(?P<href>[^"]*/hz/wishlist/printview/[^"]+)"[^>]*>\s*See more\s*</a>',
    re.IGNORECASE | re.DOTALL,
)
FORM_RE = re.compile(
    r"<form[^>]*action=[\"'](?P<action>[^\"']+)[\"'][^>]*>(?P<body>.*?)</form>",
    re.IGNORECASE | re.DOTALL,
)
INPUT_RE = re.compile(r"<input\b(?P<attrs>[^>]*)>", re.IGNORECASE | re.DOTALL)
ATTR_RE = re.compile(
    r'([A-Za-z_:][-A-Za-z0-9_:.]*)\s*=\s*([\"\'])(.*?)\2', re.DOTALL)

SIGNIN_HINTS = ("ap/signin", "sign in", "enter your password",
                "amazon password assistance")
WISHLIST_HINTS = ("wishlist", "wish list",
                  "printview", "registry", "gift list")
BLOCKED_HINTS = ("captcha", "enter the characters you see below",
                 "approval needed", "verify it's you")
EMPTY_WISHLIST_HINTS = (
    "there are no items",
    "there are no items in this list",
    "this list is empty",
    "has no items",
    "no items in this list",
    "end of list",
)
EMAIL_FIELDS = ("email", "ap_email")
PASSWORD_FIELDS = ("password", "ap_password")
OTP_FIELDS = ("otpcode", "code", "rememberdevice")


@dataclass(slots=True)
class WishlistItem:
    """Wishlist item data."""

    item_id: str
    title: str


@dataclass(slots=True)
class WishlistSnapshot:
    """Wishlist fetch result."""

    name: str
    items: list[WishlistItem]


@dataclass(slots=True)
class AmazonAuthConfig:
    """Amazon login settings."""

    email: str | None = None
    password: str | None = None
    otp: str | None = None


# Fetch the printable wishlist and refresh the login session when Amazon redirects to sign in
async def fetch_wishlist(
    session: ClientSession,
    wishlist_url: str,
    auth: AmazonAuthConfig,
    user_agent: str,
) -> WishlistSnapshot:
    fetch_url = _build_printview_url(wishlist_url)
    headers = _headers(user_agent)
    html, response_url = await _request_text(session, fetch_url, headers)

    # Run the login flow only when Amazon actually sends a sign-in page
    if _looks_like_signin_page(html, response_url):
        await _perform_login(session, str(response_url), html, auth, user_agent)
        html, response_url = await _request_text(session, fetch_url, _headers(user_agent))

        # Fail fast when Amazon still blocks access after login
        if _looks_like_signin_page(html, response_url):
            raise AmazonWishlistAuthError(
                "Amazon login did not complete. Amazon may require CAPTCHA or another approval step."
            )

    snapshot = await _fetch_all_printview_pages(session, str(response_url), html, _headers(user_agent))

    # Reject unexpected empty snapshots so transient Amazon responses are not treated as mass removals
    if not snapshot.items:
        if not _looks_like_wishlist_page(html, response_url):
            raise AmazonWishlistParseError(
                "Fetched the wishlist page but could not extract any items. "
                "Amazon may have changed the page format or the authenticated session does not have access."
            )
        if not _looks_like_empty_wishlist_page(html):
            raise AmazonWishlistParseError(
                "Amazon returned a wishlist page with no parsed items and no explicit empty-list marker. "
                "Ignoring this response to avoid false item removals."
            )

    return snapshot


# Merge paginated printview pages into one complete snapshot so diffing never treats later pages as removed
async def _fetch_all_printview_pages(
    session: ClientSession,
    base_url: str,
    first_html: str,
    headers: dict[str, str],
) -> WishlistSnapshot:
    first_snapshot = _parse_wishlist_html(first_html)
    items = {item.item_id: item for item in first_snapshot.items}
    seen_urls = {base_url}
    next_url = _extract_next_printview_url(first_html, base_url)

    while next_url and next_url not in seen_urls:
        seen_urls.add(next_url)
        page_html, _ = await _request_text(session, next_url, headers)
        for item in _parse_wishlist_html(page_html).items:
            items[item.item_id] = item
        next_url = _extract_next_printview_url(page_html, next_url)

    return WishlistSnapshot(name=first_snapshot.name, items=list(items.values()))


# Keep request headers minimal and browser-like so Amazon accepts the session
def _headers(user_agent: str) -> dict[str, str]:
    return {
        "User-Agent": user_agent,
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.amazon.com/",
    }


# Use the same helper for both GET and POST steps in the login flow
async def _request_text(
    session: ClientSession,
    url: str,
    headers: dict[str, str],
    data: dict[str, str] | None = None,
) -> tuple[str, Any]:
    method = session.post if data is not None else session.get
    async with method(url, headers=headers, data=data, allow_redirects=True) as response:
        response.raise_for_status()
        return await response.text(), response.url


# Submit the standard Amazon sign-in forms until the session reaches the wishlist or a challenge page
async def _perform_login(
    session: ClientSession,
    current_url: str,
    html: str,
    auth: AmazonAuthConfig,
    user_agent: str,
) -> None:
    # Reject incomplete login config before touching Amazon forms
    if not auth.email or not auth.password:
        raise AmazonWishlistAuthError(
            "Amazon login requires both email and password.")

    for _ in range(5):
        # Stop when Amazon asks for a flow this integration cannot safely automate
        if _looks_like_blocked_page(html):
            raise AmazonWishlistAuthError(
                "Amazon is asking for CAPTCHA or an unsupported approval step."
            )

        form = _extract_best_form(current_url, html)

        # Fail clearly when the sign-in page shape changes
        if form is None:
            raise AmazonWishlistAuthError(
                "Amazon sign-in form could not be parsed.")

        payload = form["inputs"].copy()
        fields = {name.lower(): name for name in payload}
        submitted = False

        for field in EMAIL_FIELDS:
            field_name = fields.get(field)
            if field_name and not payload.get(field_name):
                payload[field_name] = auth.email
                submitted = True
                break

        for field in PASSWORD_FIELDS:
            field_name = fields.get(field)
            if field_name:
                payload[field_name] = auth.password
                submitted = True
                break

        otp_field = next((fields.get(field)
                         for field in OTP_FIELDS if fields.get(field)), None)
        if otp_field:
            if otp_field.lower() == "rememberdevice":
                payload[otp_field] = "false"
            else:
                # Stop and ask for the OTP value rather than silently failing login
                if not auth.otp:
                    raise AmazonWishlistAuthError(
                        "Amazon requested an OTP code. Set amazon_otp in the integration options."
                    )
                payload[otp_field] = auth.otp
                submitted = True

        # Exit once Amazon stops presenting a submit-worthy login form
        if not submitted:
            return

        headers = _headers(user_agent)
        headers["Origin"] = "https://www.amazon.com"
        html, response_url = await _request_text(session, form["action"], headers, payload)
        current_url = str(response_url)

        # Stop once Amazon leaves the sign-in flow
        if not _looks_like_signin_page(html, response_url):
            return

    raise AmazonWishlistAuthError(
        "Amazon login did not reach the wishlist after several sign-in steps."
    )


# Prefer the form that looks most like Amazon's real sign-in step
def _extract_best_form(base_url: str, html: str) -> dict[str, Any] | None:
    forms: list[dict[str, Any]] = []
    for match in FORM_RE.finditer(html):
        inputs: dict[str, str] = {}
        for input_match in INPUT_RE.finditer(match.group("body")):
            attrs = _parse_attrs(input_match.group("attrs"))
            name = attrs.get("name")
            if name:
                inputs[name] = attrs.get("value", "")
        if inputs:
            forms.append(
                {
                    "action": urljoin(base_url, unescape(match.group("action"))),
                    "inputs": inputs,
                }
            )

    if not forms:
        return None

    return max(
        forms,
        key=lambda form: sum(
            1
            for candidate in (*EMAIL_FIELDS, *PASSWORD_FIELDS, *OTP_FIELDS)
            if candidate in {name.lower() for name in form["inputs"]}
        ),
    )


# Normalize raw HTML input attributes into a lower-case mapping
def _parse_attrs(attrs_blob: str) -> dict[str, str]:
    return {name.lower(): unescape(value) for name, _, value in ATTR_RE.findall(attrs_blob)}


# Detect Amazon sign-in responses from either content or redirect URL
def _looks_like_signin_page(html: str, response_url: Any) -> bool:
    lower_html = html.lower()
    return "/ap/signin" in str(response_url).lower() or any(hint in lower_html for hint in SIGNIN_HINTS)


# Detect challenge pages that this integration should not try to automate
def _looks_like_blocked_page(html: str) -> bool:
    lower_html = html.lower()
    has_otp_field = any(
        f'name="{field}"' in lower_html for field in OTP_FIELDS)
    return any(hint in lower_html for hint in BLOCKED_HINTS) and not has_otp_field


# Detect a printable wishlist page even when it happens to contain zero visible items
def _looks_like_wishlist_page(html: str, response_url: Any) -> bool:
    title_match = WISHLIST_TITLE_RE.search(html)
    title = title_match.group(1).lower() if title_match else ""
    lower_html = html.lower()
    lower_url = str(response_url).lower()
    return "/hz/wishlist/" in lower_url or any(hint in title for hint in WISHLIST_HINTS) or any(
        hint in lower_html for hint in WISHLIST_HINTS
    )


# Only trust empty snapshots when Amazon clearly says the wishlist is empty
def _looks_like_empty_wishlist_page(html: str) -> bool:
    lower_html = html.lower()
    if any(hint in lower_html for hint in EMPTY_WISHLIST_HINTS):
        return True

    # Amazon's empty printview can omit the items table entirely and show only the terminal marker
    return "g-print-items" not in lower_html and "printviewlisttitle_" not in lower_html and "end of list" in lower_html


# Parse the printable wishlist page into a stable snapshot of item ids and titles
def _parse_wishlist_html(html: str) -> WishlistSnapshot:
    clean_html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
    title_match = WISHLIST_TITLE_RE.search(clean_html)
    name = _clean_text(title_match.group(1)).replace(
        "Amazon.com", "").strip(" -") if title_match else "Amazon Wishlist"
    return WishlistSnapshot(name=name or "Amazon Wishlist", items=_parse_printview_items(clean_html))


# Force the integration onto Amazon's printview endpoint with the unpurchased filter
def _build_printview_url(wishlist_url: str) -> str:
    raw_value = wishlist_url.strip()
    if WISHLIST_ID_RE.fullmatch(raw_value):
        return _build_printview_url(f"https://www.amazon.com/hz/wishlist/ls/{raw_value}")

    split = urlsplit(raw_value)
    match = PRINTVIEW_PATH_RE.match(split.path)
    if not match:
        return raw_value

    query = dict(parse_qsl(split.query, keep_blank_values=True))
    query.update(
        {
            "ajax": "false",
            "target": query.get("target", "_blank"),
            "ref_": query.get("ref_", "lv_pv"),
            "filter": "unpurchased",
            "sort": query.get("sort", "date-added"),
        }
    )
    return urlunsplit(
        (
            split.scheme or "https",
            split.netloc or "www.amazon.com",
            f"/hz/wishlist/printview/{match.group('list_id')}",
            urlencode(query),
            split.fragment,
        )
    )


# Follow Amazon's printview pagination metadata so later pages are not treated as removed items
def _extract_next_printview_url(html: str, base_url: str) -> str | None:
    info_match = PRINTVIEW_INFO_RE.search(html)
    if info_match:
        try:
            info = json.loads(unescape(info_match.group("body")).strip())
        except json.JSONDecodeError:
            info = None
        if isinstance(info, dict) and isinstance(info.get("loadMoreRowsUrl"), str):
            next_url = _normalize_next_printview_url(
                urljoin(base_url, info["loadMoreRowsUrl"]))
            if next_url:
                return next_url

    see_more_match = PRINTVIEW_SEE_MORE_RE.search(html)
    if see_more_match:
        return _normalize_next_printview_url(urljoin(base_url, unescape(see_more_match.group("href"))))

    return None


# Ignore empty pagination tokens and force later pages to stay on the same filtered view
def _normalize_next_printview_url(url: str) -> str | None:
    split = urlsplit(url)
    query = dict(parse_qsl(split.query, keep_blank_values=True))
    if query.get("paginationToken", "") == "":
        return None
    query.update({"ajax": "false", "filter": "unpurchased",
                 "sort": query.get("sort", "date-added")})
    return urlunsplit(
        (split.scheme or "https", split.netloc or "www.amazon.com",
         split.path, urlencode(query), split.fragment)
    )


# Read each printable row by item id and prefer the visible bold title with image alt as fallback
def _parse_printview_items(html: str) -> list[WishlistItem]:
    items: dict[str, WishlistItem] = {}
    for match in PRINTVIEW_ROW_RE.finditer(html):
        row_html = match.group("body")
        title = _extract_row_title(row_html)
        item_id = _extract_row_item_id(match.group("item_id"), row_html)
        if item_id and title and title.lower() != "image":
            items[item_id] = WishlistItem(item_id=item_id, title=title)
    return list(items.values())


# Prefer a product-stable identifier over printview row indexes so diffing survives pagination and reordering
def _extract_row_item_id(row_id: str, row_html: str) -> str:
    if item_key_match := PRINTVIEW_ROW_ITEM_KEY_RE.search(row_html):
        item_key = _clean_text(item_key_match.group("item_id"))
        if item_key:
            return item_key

    if product_match := PRINTVIEW_ROW_PRODUCT_RE.search(row_html):
        asin = _clean_text(product_match.group("asin")).upper()
        if asin:
            return asin

    return _clean_text(row_id)


# Accept the printview title from the bold span first and then fall back to the named row title or product link text
def _extract_row_title(row_html: str) -> str:
    for pattern in (PRINTVIEW_ROW_TITLE_RE, PRINTVIEW_ROW_ITEM_NAME_RE, PRINTVIEW_ROW_LINK_TITLE_RE):
        if title_match := pattern.search(row_html):
            title = _clean_text(
                re.sub(r"<[^>]+>", " ", title_match.group("title")))
            if title:
                return title

    if alt_match := PRINTVIEW_ROW_ALT_RE.search(row_html):
        return _clean_text(alt_match.group("title"))

    return ""


# Normalize scraped text so diffing is based on stable values
def _clean_text(value: str) -> str:
    return " ".join(unescape(value).split())


class AmazonWishlistError(Exception):
    """Base Amazon wishlist error."""


class AmazonWishlistAuthError(AmazonWishlistError):
    """Raised when Amazon login is not accepted."""


class AmazonWishlistParseError(AmazonWishlistError):
    """Raised when the printable wishlist page cannot be parsed."""
