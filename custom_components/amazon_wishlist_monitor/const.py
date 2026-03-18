"""Constants for the Amazon Wishlist Monitor integration."""

# Keep every integration key in one module so config, coordinator, and entities stay aligned
DOMAIN = "amazon_wishlist_monitor"
PLATFORMS = ["binary_sensor", "button"]

CONF_WISHLIST_URL = "wishlist_url"
CONF_AMAZON_EMAIL = "amazon_email"
CONF_AMAZON_PASSWORD = "amazon_password"
CONF_AMAZON_OTP = "amazon_otp"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_ALERT_TITLE = "alert_title"
CONF_ALERT_ON_REMOVALS = "alert_on_removals"
CONF_LIGHT_ENTITIES = "light_entities"
CONF_LIGHT_TARGET = "light_target"
CONF_TRIGGER_LIGHTS_ON_CHANGE = "trigger_lights_on_change"
CONF_LIGHT_FLASH_COUNT = "light_flash_count"
CONF_LIGHT_FLASH_BRIGHTNESS = "light_flash_brightness"
CONF_LIGHT_FLASH_COLOR = "light_flash_color"
CONF_LIGHT_FLASH_DURATION = "light_flash_duration"
CONF_MESSAGE_TEMPLATE = "message_template"
CONF_USER_AGENT = "user_agent"
CONF_DEBUG_LOGGING = "debug_logging"

DEFAULT_SCAN_INTERVAL = 15
DEFAULT_NOTIFY_SERVICE = "notify.pushover"
DEFAULT_ALERT_TITLE = "Amazon Wishlist"
DEFAULT_ALERT_ON_REMOVALS = True
DEFAULT_LIGHT_FLASH_COUNT = 3
DEFAULT_LIGHT_FLASH_BRIGHTNESS = 255
DEFAULT_LIGHT_FLASH_COLOR = [255, 0, 0]
DEFAULT_LIGHT_FLASH_DURATION = 1
DEFAULT_MESSAGE_TEMPLATE = (
    "Amazon wishlist changed: {{ change_summary }} ({{ items_count }} items total)"
)
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
)
DEFAULT_DEBUG_LOGGING = False

ATTR_LAST_CHANGE = "last_change"
ATTR_CHANGE_SUMMARY = "change_summary"
ATTR_ITEMS = "items"
ATTR_ITEMS_COUNT = "items_count"
ATTR_WISHLIST_NAME = "wishlist_name"
ATTR_LAST_CHECKED = "last_checked"

SERVICE_CHECK_NOW = "check_now"
SERVICE_TEST_ACTIONS = "test_actions"
