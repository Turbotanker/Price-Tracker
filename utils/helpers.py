"""
Helper Utilities for Price Tracker
==================================

This module provides shared utility functions used across the application:
- Logging setup with structured output
- Price string parsing and currency handling
- Retry mechanisms for network operations
- Data validation utilities

Design Reasoning:
- Centralized helpers reduce code duplication
- Consistent error handling patterns across modules
- Easy to extend with new utilities as needed
"""

import re
import uuid
import time
import functools
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from loguru import logger
import sys


def setup_logger(
    log_level: str = "INFO",
    log_file: Optional[str] = None,
    rotation: str = "10 MB",
    retention: str = "7 days"
) -> None:
    """
    Configure application-wide logging with loguru.
    
    Args:
        log_level: Minimum log level (DEBUG, INFO, WARNING, ERROR)
        log_file: Optional file path for persistent logs
        rotation: Log file rotation policy
        retention: How long to keep old log files
    
    Example:
        >>> setup_logger("DEBUG", "logs/price_tracker.log")
        >>> logger.info("Scraping started")
    """
    # Remove default handler
    logger.remove()
    
    # Console output with colors
    logger.add(
        sys.stderr,
        level=log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
               "<level>{level: <8}</level> | "
               "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
               "<level>{message}</level>",
        colorize=True,
    )
    
    # File output if specified
    if log_file:
        logger.add(
            log_file,
            level=log_level,
            format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} | {message}",
            rotation=rotation,
            retention=retention,
            compression="zip",
        )
    
    logger.info(f"Logger initialized with level={log_level}")


def format_currency(amount: float, currency_symbol: str = "$", decimals: int = 2) -> str:
    """
    Format a numeric amount as a currency string.
    
    Args:
        amount: Numeric price value
        currency_symbol: Symbol to prepend ($, €, £, etc.)
        decimals: Number of decimal places
    
    Returns:
        Formatted currency string
    
    Example:
        >>> format_currency(1299.99, "$")
        '$1,299.99'
    """
    return f"{currency_symbol}{amount:,.{decimals}f}"


def parse_price_string(price_str: str) -> Optional[float]:
    """
    Extract numeric price from a messy string.
    
    Handles various formats:
    - "$1,299.99"
    - "1299.99 USD"
    - "€1.299,99" (European format)
    - "$1,299" (no cents)
    - "Price: $99.99"
    
    Args:
        price_str: Raw price string from web scraping
    
    Returns:
        Cleaned float value or None if parsing fails
    
    Example:
        >>> parse_price_string("$1,299.99")
        1299.99
        >>> parse_price_string("Now only €49,99!")
        49.99
    """
    if not price_str or not isinstance(price_str, str):
        return None
    
    # Remove common currency symbols and whitespace
    cleaned = price_str.strip()
    
    # Check for European format (comma as decimal separator)
    # Pattern: digits, optional thousands separators (.), then comma, then cents
    european_pattern = r'(\d{1,3}(?:\.\d{3})*),(\d{2})'
    euro_match = re.search(european_pattern, cleaned)
    
    if euro_match:
        # European format: 1.299,99 -> 1299.99
        whole = euro_match.group(1).replace('.', '')
        decimal = euro_match.group(2)
        return float(f"{whole}.{decimal}")
    
    # Standard format: remove everything except digits, dots, and commas
    # Then handle as US format (comma as thousands separator)
    us_pattern = r'[\d,]+\.?\d*'
    us_match = re.search(us_pattern, cleaned)
    
    if us_match:
        price_part = us_match.group()
        # Remove commas (thousands separators in US format)
        price_part = price_part.replace(',', '')
        try:
            return float(price_part)
        except ValueError:
            pass
    
    # Last resort: extract any sequence of digits
    digits_only = re.sub(r'[^\d]', '', cleaned)
    if digits_only:
        try:
            # Assume last 2 digits are cents if length > 2
            if len(digits_only) > 2:
                return float(digits_only[:-2] + '.' + digits_only[-2:])
            return float(digits_only)
        except ValueError:
            pass
    
    return None


def generate_scrape_id() -> str:
    """
    Generate a unique identifier for a scrape session.
    
    Returns:
        UUID string for tracking scrape batches
    
    Example:
        >>> scrape_id = generate_scrape_id()
        >>> scrape_id
        'a1b2c3d4-e5f6-7890-abcd-ef1234567890'
    """
    return str(uuid.uuid4())


def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    exceptions: tuple = (Exception,)
) -> Callable:
    """
    Decorator for retrying functions with exponential backoff.
    
    Useful for network operations that may fail temporarily.
    
    Args:
        max_retries: Maximum number of retry attempts
        base_delay: Initial delay in seconds
        max_delay: Maximum delay cap
        exponential_base: Multiplier for each retry
        exceptions: Tuple of exception types to catch
    
    Example:
        @retry_with_backoff(max_retries=3, base_delay=2.0)
        def fetch_page(url):
            return requests.get(url)
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    
                    if attempt == max_retries:
                        logger.error(
                            f"Function {func.__name__} failed after {max_retries + 1} attempts. "
                            f"Last error: {e}"
                        )
                        raise
                    
                    # Calculate delay with exponential backoff
                    delay = min(base_delay * (exponential_base ** attempt), max_delay)
                    logger.warning(
                        f"Attempt {attempt + 1}/{max_retries + 1} for {func.__name__} failed: {e}. "
                        f"Retrying in {delay:.1f}s..."
                    )
                    time.sleep(delay)
            
            raise last_exception
        
        return wrapper
    return decorator


def safe_get(dictionary: dict, *keys, default: Any = None) -> Any:
    """
    Safely navigate nested dictionaries.
    
    Args:
        dictionary: The dict to navigate
        *keys: Sequence of keys to traverse
        default: Value to return if path doesn't exist
    
    Returns:
        Value at the nested path or default
    
    Example:
        >>> data = {"a": {"b": {"c": 42}}}
        >>> safe_get(data, "a", "b", "c")
        42
        >>> safe_get(data, "a", "x", "y", default="N/A")
        'N/A'
    """
    result = dictionary
    
    for key in keys:
        try:
            result = result[key]
        except (KeyError, TypeError, IndexError):
            return default
    
    return result


def validate_url(url: str) -> bool:
    """
    Validate that a string is a properly formatted URL.
    
    Args:
        url: String to validate
    
    Returns:
        True if valid URL, False otherwise
    
    Example:
        >>> validate_url("https://amazon.com/dp/B001234")
        True
        >>> validate_url("not-a-url")
        False
    """
    try:
        result = urlparse(url)
        return all([result.scheme in ('http', 'https'), result.netloc])
    except Exception:
        return False


def get_timestamp(as_string: bool = False) -> datetime | str:
    """
    Get current UTC timestamp.
    
    Args:
        as_string: If True, return ISO format string
    
    Returns:
        datetime object or ISO format string
    
    Example:
        >>> get_timestamp()
        datetime.datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc)
        >>> get_timestamp(as_string=True)
        '2024-01-15T10:30:00+00:00'
    """
    now = datetime.now(timezone.utc)
    return now.isoformat() if as_string else now


def calculate_percent_change(old_value: float, new_value: float) -> Optional[float]:
    """
    Calculate percentage change between two values.
    
    Args:
        old_value: Original/baseline value
        new_value: New/current value
    
    Returns:
        Percentage change (positive = increase, negative = decrease)
        None if old_value is 0
    
    Example:
        >>> calculate_percent_change(100, 90)
        -10.0
        >>> calculate_percent_change(100, 120)
        20.0
    """
    if old_value == 0:
        return None
    return ((new_value - old_value) / old_value) * 100


def sanitize_filename(name: str) -> str:
    """
    Convert a string to a safe filename.
    
    Args:
        name: Original string
    
    Returns:
        Sanitized string safe for use as filename
    
    Example:
        >>> sanitize_filename("Product: Model X/Y")
        'Product_Model_XY'
    """
    # Replace problematic characters
    sanitized = re.sub(r'[<>:"/\\|?*]', '', name)
    sanitized = re.sub(r'\s+', '_', sanitized)
    return sanitized[:100]  # Limit length
