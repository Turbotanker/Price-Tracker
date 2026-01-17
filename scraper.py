"""
Web Scraper Module for Price Tracker
====================================

This module handles web scraping of product prices from various retailers:
- Supports both simple HTTP requests (via requests) and JavaScript-rendered pages (via Playwright)
- Implements rate limiting to be respectful to websites
- Provides robust error handling and retry logic
- Outputs structured data ready for ETL processing

Design Reasoning:
- Two-tier approach: fast requests for simple pages, Playwright for JS-heavy sites
- Abstract base class allows easy addition of retailer-specific scrapers
- Async Playwright for efficient concurrent scraping
- Structured output format for downstream processing
"""

import asyncio
import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Optional

import requests
from bs4 import BeautifulSoup
from loguru import logger

from config import (
    ProductConfig,
    ScraperConfig,
    get_scraper_config,
    get_enabled_products,
)
from utils import (
    setup_logger,
    parse_price_string,
    generate_scrape_id,
    retry_with_backoff,
    validate_url,
    get_timestamp,
)


# =============================================================================
# DATA STRUCTURES
# =============================================================================

@dataclass
class ScrapeResult:
    """
    Standardized output from a scrape operation.
    
    This structure is passed to the ETL pipeline for processing.
    """
    # Product identification
    product_name: str
    sku: str
    retailer: str
    url: str
    
    # Scrape metadata
    scrape_id: str
    timestamp: datetime
    success: bool
    error_message: Optional[str] = None
    
    # Scraped data
    raw_price: Optional[str] = None
    currency: str = "USD"
    in_stock: Optional[bool] = None
    
    # Additional fields (optional)
    title_from_page: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        data = asdict(self)
        # Convert datetime to ISO string
        data["timestamp"] = self.timestamp.isoformat()
        return data


# =============================================================================
# ABSTRACT BASE SCRAPER
# =============================================================================

class BaseScraper(ABC):
    """
    Abstract base class for all scrapers.
    
    Subclasses must implement the `scrape_product` method.
    """
    
    def __init__(self, config: Optional[ScraperConfig] = None):
        self.config = config or get_scraper_config()
        self.scrape_id = generate_scrape_id()
        logger.info(f"Initialized scraper with ID: {self.scrape_id}")
    
    @abstractmethod
    def scrape_product(self, product: ProductConfig) -> ScrapeResult:
        """
        Scrape a single product page.
        
        Args:
            product: Product configuration with URL and selectors
        
        Returns:
            ScrapeResult with scraped data
        """
        pass
    
    def scrape_all(self, products: list[ProductConfig]) -> list[ScrapeResult]:
        """
        Scrape multiple products with rate limiting.
        
        Args:
            products: List of products to scrape
        
        Returns:
            List of ScrapeResult objects
        """
        results = []
        
        for i, product in enumerate(products):
            logger.info(f"Scraping product {i+1}/{len(products)}: {product.name} ({product.retailer})")
            
            try:
                result = self.scrape_product(product)
                results.append(result)
                
                if result.success:
                    logger.info(f"  ✓ Price: {result.raw_price}")
                else:
                    logger.warning(f"  ✗ Failed: {result.error_message}")
                    
            except Exception as e:
                logger.error(f"  ✗ Exception: {e}")
                results.append(ScrapeResult(
                    product_name=product.name,
                    sku=product.sku,
                    retailer=product.retailer,
                    url=product.url,
                    scrape_id=self.scrape_id,
                    timestamp=get_timestamp(),
                    success=False,
                    error_message=str(e),
                ))
            
            # Rate limiting between requests
            if i < len(products) - 1:
                delay = random.uniform(
                    self.config.min_delay_between_requests,
                    self.config.max_delay_between_requests
                )
                logger.debug(f"  Waiting {delay:.1f}s before next request...")
                time.sleep(delay)
        
        return results


# =============================================================================
# REQUESTS-BASED SCRAPER (Simple HTTP)
# =============================================================================

class RequestsScraper(BaseScraper):
    """
    Simple HTTP scraper using requests + BeautifulSoup.
    
    Best for:
    - Static HTML pages
    - Fast scraping when JavaScript isn't needed
    - Lower resource usage
    """
    
    def __init__(self, config: Optional[ScraperConfig] = None):
        super().__init__(config)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.config.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        })
        
        if self.config.proxy_url:
            self.session.proxies = {
                "http": self.config.proxy_url,
                "https": self.config.proxy_url,
            }
    
    @retry_with_backoff(max_retries=3, base_delay=2.0, exceptions=(requests.RequestException,))
    def _fetch_page(self, url: str) -> str:
        """Fetch HTML content from URL."""
        response = self.session.get(url, timeout=self.config.timeout_seconds)
        response.raise_for_status()
        return response.text
    
    def scrape_product(self, product: ProductConfig) -> ScrapeResult:
        """
        Scrape a product page using requests.
        
        Args:
            product: Product configuration
        
        Returns:
            ScrapeResult with scraped data
        """
        timestamp = get_timestamp()
        
        # Validate URL
        if not validate_url(product.url):
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=False,
                error_message="Invalid URL",
            )
        
        try:
            # Fetch page content
            html = self._fetch_page(product.url)
            soup = BeautifulSoup(html, "lxml")
            
            # Extract price using CSS selector
            raw_price = None
            price_selector = product.css_selectors.get("price")
            if price_selector:
                price_element = soup.select_one(price_selector)
                if price_element:
                    raw_price = price_element.get_text(strip=True)
            
            # Extract title (optional validation)
            title_from_page = None
            title_selector = product.css_selectors.get("title")
            if title_selector:
                title_element = soup.select_one(title_selector)
                if title_element:
                    title_from_page = title_element.get_text(strip=True)
            
            # Extract availability
            in_stock = None
            availability_selector = product.css_selectors.get("availability")
            if availability_selector:
                availability_element = soup.select_one(availability_selector)
                if availability_element:
                    availability_text = availability_element.get_text(strip=True).lower()
                    # Common patterns for in-stock status
                    in_stock = any(keyword in availability_text for keyword in [
                        "in stock", "available", "add to cart", "buy now"
                    ])
                    if any(keyword in availability_text for keyword in [
                        "out of stock", "unavailable", "sold out"
                    ]):
                        in_stock = False
            
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=True,
                raw_price=raw_price,
                currency=product.currency.value,
                in_stock=in_stock,
                title_from_page=title_from_page,
            )
            
        except requests.RequestException as e:
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=False,
                error_message=f"HTTP error: {e}",
            )
        except Exception as e:
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=False,
                error_message=f"Parse error: {e}",
            )


# =============================================================================
# PLAYWRIGHT-BASED SCRAPER (JavaScript Rendering)
# =============================================================================

class PlaywrightScraper(BaseScraper):
    """
    Browser-based scraper using Playwright.
    
    Best for:
    - JavaScript-rendered pages (React, Vue, etc.)
    - Sites with anti-bot protection
    - When you need to interact with the page
    
    Note: Requires `playwright install` to be run first.
    """
    
    def __init__(self, config: Optional[ScraperConfig] = None):
        super().__init__(config)
        self._browser = None
        self._playwright = None
    
    async def _init_browser(self):
        """Initialize Playwright browser."""
        if self._browser is None:
            from playwright.async_api import async_playwright
            
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=self.config.headless
            )
            logger.info("Playwright browser initialized")
    
    async def _close_browser(self):
        """Close Playwright browser."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
    
    async def _scrape_product_async(self, product: ProductConfig) -> ScrapeResult:
        """
        Async implementation of product scraping.
        
        Args:
            product: Product configuration
        
        Returns:
            ScrapeResult with scraped data
        """
        timestamp = get_timestamp()
        
        # Validate URL
        if not validate_url(product.url):
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=False,
                error_message="Invalid URL",
            )
        
        await self._init_browser()
        page = await self._browser.new_page()
        
        try:
            # Set user agent
            await page.set_extra_http_headers({
                "User-Agent": self.config.user_agent
            })
            
            # Navigate to page
            await page.goto(
                product.url,
                timeout=self.config.timeout_seconds * 1000,
                wait_until="networkidle"
            )
            
            # Wait a bit for dynamic content
            await page.wait_for_timeout(2000)
            
            # Extract price
            raw_price = None
            price_selector = product.css_selectors.get("price")
            if price_selector:
                try:
                    price_element = await page.query_selector(price_selector)
                    if price_element:
                        raw_price = await price_element.text_content()
                        raw_price = raw_price.strip() if raw_price else None
                except Exception:
                    pass
            
            # Extract title
            title_from_page = None
            title_selector = product.css_selectors.get("title")
            if title_selector:
                try:
                    title_element = await page.query_selector(title_selector)
                    if title_element:
                        title_from_page = await title_element.text_content()
                        title_from_page = title_from_page.strip() if title_from_page else None
                except Exception:
                    pass
            
            # Extract availability
            in_stock = None
            availability_selector = product.css_selectors.get("availability")
            if availability_selector:
                try:
                    availability_element = await page.query_selector(availability_selector)
                    if availability_element:
                        availability_text = await availability_element.text_content()
                        if availability_text:
                            availability_text = availability_text.lower()
                            in_stock = any(keyword in availability_text for keyword in [
                                "in stock", "available", "add to cart", "buy now"
                            ])
                            if any(keyword in availability_text for keyword in [
                                "out of stock", "unavailable", "sold out"
                            ]):
                                in_stock = False
                except Exception:
                    pass
            
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=True,
                raw_price=raw_price,
                currency=product.currency.value,
                in_stock=in_stock,
                title_from_page=title_from_page,
            )
            
        except Exception as e:
            return ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=self.scrape_id,
                timestamp=timestamp,
                success=False,
                error_message=str(e),
            )
        finally:
            await page.close()
    
    def scrape_product(self, product: ProductConfig) -> ScrapeResult:
        """
        Synchronous wrapper for async scraping.
        
        Args:
            product: Product configuration
        
        Returns:
            ScrapeResult with scraped data
        """
        return asyncio.get_event_loop().run_until_complete(
            self._scrape_product_async(product)
        )
    
    async def scrape_all_async(self, products: list[ProductConfig]) -> list[ScrapeResult]:
        """
        Scrape all products asynchronously.
        
        Args:
            products: List of products to scrape
        
        Returns:
            List of ScrapeResult objects
        """
        results = []
        
        try:
            await self._init_browser()
            
            for i, product in enumerate(products):
                logger.info(f"Scraping product {i+1}/{len(products)}: {product.name} ({product.retailer})")
                
                result = await self._scrape_product_async(product)
                results.append(result)
                
                if result.success:
                    logger.info(f"  ✓ Price: {result.raw_price}")
                else:
                    logger.warning(f"  ✗ Failed: {result.error_message}")
                
                # Rate limiting
                if i < len(products) - 1:
                    delay = random.uniform(
                        self.config.min_delay_between_requests,
                        self.config.max_delay_between_requests
                    )
                    await asyncio.sleep(delay)
                    
        finally:
            await self._close_browser()
        
        return results


# =============================================================================
# SCRAPER FACTORY
# =============================================================================

def create_scraper(use_playwright: bool = False, config: Optional[ScraperConfig] = None) -> BaseScraper:
    """
    Factory function to create appropriate scraper.
    
    Args:
        use_playwright: If True, use Playwright for JS rendering
        config: Optional scraper configuration
    
    Returns:
        Configured scraper instance
    """
    if use_playwright:
        return PlaywrightScraper(config)
    return RequestsScraper(config)


# =============================================================================
# MAIN SCRAPING FUNCTION
# =============================================================================

def run_scraper(
    products: Optional[list[ProductConfig]] = None,
    use_playwright: bool = False,
    output_file: Optional[str] = None
) -> list[ScrapeResult]:
    """
    Main entry point for running the scraper.
    
    Args:
        products: List of products to scrape. Uses config if not provided.
        use_playwright: Whether to use Playwright browser
        output_file: Optional JSON file to save results
    
    Returns:
        List of ScrapeResult objects
    """
    setup_logger("INFO", "logs/scraper.log")
    
    # Get products from config if not provided
    if products is None:
        products = get_enabled_products()
    
    if not products:
        logger.warning("No products to scrape")
        return []
    
    logger.info(f"Starting scrape of {len(products)} products")
    
    # Create and run scraper
    scraper = create_scraper(use_playwright=use_playwright)
    
    if use_playwright and isinstance(scraper, PlaywrightScraper):
        results = asyncio.run(scraper.scrape_all_async(products))
    else:
        results = scraper.scrape_all(products)
    
    # Summary
    successful = sum(1 for r in results if r.success)
    logger.info(f"Scrape complete: {successful}/{len(results)} successful")
    
    # Save to file if requested
    if output_file:
        import json
        with open(output_file, "w") as f:
            json.dump([r.to_dict() for r in results], f, indent=2)
        logger.info(f"Results saved to {output_file}")
    
    return results


# =============================================================================
# CLI INTERFACE
# =============================================================================

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Price Tracker Web Scraper")
    parser.add_argument(
        "--playwright",
        action="store_true",
        help="Use Playwright browser instead of requests"
    )
    parser.add_argument(
        "--output", "-o",
        type=str,
        help="Output file for JSON results"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )
    
    args = parser.parse_args()
    
    if args.debug:
        setup_logger("DEBUG")
    
    results = run_scraper(
        use_playwright=args.playwright,
        output_file=args.output or "data/scrape_results.json"
    )
    
    # Print summary
    print(f"\n{'='*50}")
    print("SCRAPE SUMMARY")
    print(f"{'='*50}")
    for result in results:
        status = "✓" if result.success else "✗"
        price = result.raw_price or "N/A"
        print(f"{status} {result.product_name} ({result.retailer}): {price}")
