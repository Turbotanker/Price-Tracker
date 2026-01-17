"""
Configuration Module for Price Tracker
======================================

This module centralizes all configuration settings including:
- Product definitions with URLs and metadata
- Scraping intervals and retry policies
- Database connection settings
- Analytics parameters

Design Reasoning:
- Separating config from logic enables easy modification without touching core code
- Using dataclasses for type safety and IDE autocomplete
- Environment variables supported for sensitive data in production
"""

import os
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


class Currency(Enum):
    """Supported currency types for price parsing."""
    USD = "$"
    EUR = "€"
    GBP = "£"
    INR = "₹"


@dataclass
class ProductConfig:
    """
    Configuration for a single product to track.
    
    Attributes:
        name: Human-readable product name
        sku: Unique product identifier (for matching across retailers)
        retailer: Store/website name
        url: Product page URL
        currency: Expected currency for this retailer
        css_selectors: Dict of CSS selectors for scraping different fields
        enabled: Whether to actively scrape this product
    """
    name: str
    sku: str
    retailer: str
    url: str
    currency: Currency = Currency.USD
    css_selectors: dict = field(default_factory=dict)
    enabled: bool = True


@dataclass
class ScraperConfig:
    """Settings for the web scraper."""
    # Request settings
    timeout_seconds: int = 30
    max_retries: int = 3
    retry_delay_seconds: int = 5
    
    # Rate limiting (be respectful to websites)
    min_delay_between_requests: float = 2.0
    max_delay_between_requests: float = 5.0
    
    # Browser settings for Playwright
    headless: bool = True
    user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    
    # Proxy settings (optional)
    proxy_url: Optional[str] = None


@dataclass
class DatabaseConfig:
    """SQLite database configuration."""
    db_path: str = "data/price_tracker.db"
    echo_sql: bool = False  # Set True for debugging SQL queries
    

@dataclass
class AnalyticsConfig:
    """Settings for analytics calculations."""
    # Moving average windows
    short_term_window_days: int = 7
    long_term_window_days: int = 30
    
    # Alert thresholds
    price_drop_alert_percent: float = 10.0  # Alert if price drops by this %
    volatility_threshold: float = 0.15  # High volatility if std/mean > this
    
    # Baseline calculation
    baseline_lookback_days: int = 90  # Use 90-day average as baseline


@dataclass
class DashboardConfig:
    """Streamlit dashboard settings."""
    page_title: str = "Price Tracker Dashboard"
    page_icon: str = "📊"
    layout: str = "wide"
    default_chart_days: int = 30


# =============================================================================
# PRODUCT REGISTRY
# =============================================================================
# Add products to track here. These are placeholder examples.
# Replace with actual URLs when deploying.

PRODUCTS = [
    # ==========================================================================
    # EXAMPLE: Sony WH-1000XM5 Headphones (replace with your own products)
    # ==========================================================================
    # To find the ASIN on Amazon: Look in the URL or product details
    # Example: amazon.com/dp/B09XS7JWHH -> ASIN is B09XS7JWHH
    
    ProductConfig(
        name="Sony WH-1000XM5 Headphones",
        sku="SONY-XM5",  # Your unique ID to match across retailers
        retailer="Amazon",
        url="https://www.amazon.com/dp/B09XS7JWHH",  # Real Sony XM5 ASIN
        currency=Currency.USD,
        css_selectors={
            # Amazon selectors (may need updating if Amazon changes their site)
            "price": "span.a-price-whole, span.a-offscreen",
            "title": "#productTitle",
            "availability": "#availability span",
        }
    ),
    
    # ==========================================================================
    # EXAMPLE: Apple AirPods Pro
    # ==========================================================================
    ProductConfig(
        name="Apple AirPods Pro (2nd Gen)",
        sku="AIRPODS-PRO-2",
        retailer="Amazon",
        url="https://www.amazon.com/dp/B0D1XD1ZV3",  # AirPods Pro 2
        currency=Currency.USD,
        css_selectors={
            "price": "span.a-price-whole, span.a-offscreen",
            "title": "#productTitle",
            "availability": "#availability span",
        }
    ),
    
    # ==========================================================================
    # EXAMPLE: Same product on Best Buy (for price comparison)
    # ==========================================================================
    ProductConfig(
        name="Apple AirPods Pro (2nd Gen)",
        sku="AIRPODS-PRO-2",  # Same SKU to compare across retailers!
        retailer="BestBuy",
        url="https://www.bestbuy.com/site/apple-airpods-pro-2nd-generation/6447382.p",
        currency=Currency.USD,
        css_selectors={
            "price": "div.priceView-customer-price span:first-child",
            "title": "h1.heading-5, h1.v-fw-regular",
            "availability": "button.add-to-cart-button",
        }
    ),
    
    # ==========================================================================
    # ADD YOUR OWN PRODUCTS BELOW
    # ==========================================================================
    # Tips:
    # 1. Use browser DevTools (F12) to find CSS selectors
    # 2. Right-click element → Inspect → Right-click in Elements → Copy selector
    # 3. Use the same SKU for the same product across different retailers
    # 4. Test with: python main.py scrape
    
    # ProductConfig(
    #     name="Your Product Name",
    #     sku="YOUR-SKU",
    #     retailer="Amazon",
    #     url="https://www.amazon.com/dp/YOUR_ASIN",
    #     currency=Currency.USD,
    #     css_selectors={
    #         "price": "span.a-price-whole",
    #         "title": "#productTitle",
    #         "availability": "#availability span",
    #     }
    # ),
]


# =============================================================================
# GLOBAL CONFIG INSTANCES
# =============================================================================
# These can be overridden via environment variables or modified at runtime

def get_scraper_config() -> ScraperConfig:
    """Get scraper config with environment variable overrides."""
    return ScraperConfig(
        timeout_seconds=int(os.getenv("SCRAPER_TIMEOUT", "30")),
        max_retries=int(os.getenv("SCRAPER_MAX_RETRIES", "3")),
        headless=os.getenv("SCRAPER_HEADLESS", "true").lower() == "true",
        proxy_url=os.getenv("SCRAPER_PROXY_URL"),
    )


def get_database_config() -> DatabaseConfig:
    """Get database config with environment variable overrides."""
    return DatabaseConfig(
        db_path=os.getenv("DB_PATH", "data/price_tracker.db"),
        echo_sql=os.getenv("DB_ECHO_SQL", "false").lower() == "true",
    )


def get_analytics_config() -> AnalyticsConfig:
    """Get analytics config with environment variable overrides."""
    return AnalyticsConfig(
        price_drop_alert_percent=float(os.getenv("ALERT_PRICE_DROP_PERCENT", "10.0")),
    )


def get_dashboard_config() -> DashboardConfig:
    """Get dashboard config."""
    return DashboardConfig()


def get_enabled_products() -> list[ProductConfig]:
    """Return only enabled products for scraping."""
    return [p for p in PRODUCTS if p.enabled]


# =============================================================================
# REFRESH SCHEDULE
# =============================================================================
# Cron expression for GitHub Actions (runs at 6 AM and 6 PM UTC daily)
SCRAPER_CRON_SCHEDULE = "0 6,18 * * *"

# How many days of data to retain (older data will be archived/deleted)
DATA_RETENTION_DAYS = 365
