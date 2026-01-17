"""
ETL Module for Price Tracker
============================

This module handles the Extract-Transform-Load pipeline:
- Extract: Receive raw scrape results
- Transform: Clean, validate, and normalize data
- Load: Insert processed data into the database

Design Reasoning:
- Pydantic models for strict schema validation
- Pandas for efficient batch transformations
- Clear separation between validation and storage
- Comprehensive error handling with detailed logging
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
from pydantic import BaseModel, Field, validator
from loguru import logger

from config import get_enabled_products, ProductConfig
from db import DatabaseManager, get_db, Product
from utils import (
    setup_logger,
    parse_price_string,
    generate_scrape_id,
    get_timestamp,
)
from scraper import ScrapeResult


# =============================================================================
# VALIDATION MODELS (Pydantic)
# =============================================================================

class ValidatedPriceRecord(BaseModel):
    """
    Validated and cleaned price record ready for database insertion.
    
    Uses Pydantic for automatic validation and type coercion.
    """
    # Product identification
    product_name: str = Field(..., min_length=1, max_length=500)
    sku: str = Field(..., min_length=1, max_length=100)
    retailer: str = Field(..., min_length=1, max_length=100)
    url: str = Field(..., min_length=1, max_length=2000)
    
    # Scrape metadata
    scrape_id: str
    timestamp: datetime
    
    # Cleaned price data
    raw_price: Optional[str] = None
    cleaned_price: Optional[float] = Field(None, ge=0, le=1_000_000)
    currency: str = Field(default="USD", max_length=10)
    in_stock: bool = True
    
    # Validation status
    is_valid: bool = True
    validation_errors: list[str] = Field(default_factory=list)
    
    @validator("cleaned_price", pre=True, always=True)
    def validate_price(cls, v, values):
        """Ensure cleaned_price is positive or None."""
        if v is not None and v < 0:
            return None
        return v
    
    @validator("currency")
    def validate_currency(cls, v):
        """Normalize currency codes."""
        return v.upper() if v else "USD"
    
    class Config:
        """Pydantic config."""
        extra = "ignore"  # Ignore extra fields


class ETLStats(BaseModel):
    """Statistics from an ETL run."""
    scrape_id: str
    timestamp: datetime
    total_records: int = 0
    valid_records: int = 0
    invalid_records: int = 0
    inserted_records: int = 0
    skipped_records: int = 0
    errors: list[str] = Field(default_factory=list)
    
    def success_rate(self) -> float:
        """Calculate percentage of valid records."""
        if self.total_records == 0:
            return 0.0
        return (self.valid_records / self.total_records) * 100


# =============================================================================
# DATA TRANSFORMATION FUNCTIONS
# =============================================================================

def clean_price_string(raw_price: Optional[str]) -> Optional[float]:
    """
    Transform raw price string to clean float.
    
    Args:
        raw_price: Raw price string from scraping
    
    Returns:
        Cleaned float value or None
    
    Examples:
        >>> clean_price_string("$1,299.99")
        1299.99
        >>> clean_price_string("Currently unavailable")
        None
    """
    if not raw_price:
        return None
    
    cleaned = parse_price_string(raw_price)
    
    # Sanity checks
    if cleaned is not None:
        # Price should be positive and reasonable
        if cleaned <= 0 or cleaned > 1_000_000:
            logger.warning(f"Price out of range: {cleaned} (raw: {raw_price})")
            return None
    
    return cleaned


def transform_scrape_result(result: ScrapeResult) -> ValidatedPriceRecord:
    """
    Transform a single scrape result into a validated record.
    
    Args:
        result: Raw scrape result from scraper
    
    Returns:
        ValidatedPriceRecord with cleaned data
    """
    validation_errors = []
    
    # Clean the price
    cleaned_price = clean_price_string(result.raw_price)
    
    # Validate scrape success
    if not result.success:
        validation_errors.append(f"Scrape failed: {result.error_message}")
    
    # Validate price presence
    if cleaned_price is None and result.success:
        validation_errors.append("Could not parse price from scraped data")
    
    # Create validated record
    try:
        record = ValidatedPriceRecord(
            product_name=result.product_name,
            sku=result.sku,
            retailer=result.retailer,
            url=result.url,
            scrape_id=result.scrape_id,
            timestamp=result.timestamp if isinstance(result.timestamp, datetime) else datetime.fromisoformat(result.timestamp),
            raw_price=result.raw_price,
            cleaned_price=cleaned_price,
            currency=result.currency,
            in_stock=result.in_stock if result.in_stock is not None else True,
            is_valid=len(validation_errors) == 0 and cleaned_price is not None,
            validation_errors=validation_errors,
        )
    except Exception as e:
        # Handle validation failures
        record = ValidatedPriceRecord(
            product_name=result.product_name or "Unknown",
            sku=result.sku or "Unknown",
            retailer=result.retailer or "Unknown",
            url=result.url or "",
            scrape_id=result.scrape_id,
            timestamp=datetime.utcnow(),
            is_valid=False,
            validation_errors=[f"Validation error: {e}"],
        )
    
    return record


def transform_batch(results: list[ScrapeResult]) -> list[ValidatedPriceRecord]:
    """
    Transform a batch of scrape results.
    
    Args:
        results: List of raw scrape results
    
    Returns:
        List of validated records
    """
    return [transform_scrape_result(r) for r in results]


# =============================================================================
# PANDAS-BASED TRANSFORMATIONS
# =============================================================================

def results_to_dataframe(results: list[ScrapeResult]) -> pd.DataFrame:
    """
    Convert scrape results to a Pandas DataFrame for batch processing.
    
    Args:
        results: List of scrape results
    
    Returns:
        DataFrame with scrape data
    """
    records = [r.to_dict() if hasattr(r, 'to_dict') else r.__dict__ for r in results]
    df = pd.DataFrame(records)
    
    # Convert timestamp
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
    
    return df


def clean_prices_batch(df: pd.DataFrame) -> pd.DataFrame:
    """
    Clean prices for entire DataFrame.
    
    Args:
        df: DataFrame with 'raw_price' column
    
    Returns:
        DataFrame with added 'cleaned_price' column
    """
    df = df.copy()
    
    # Apply price cleaning
    df["cleaned_price"] = df["raw_price"].apply(clean_price_string)
    
    # Flag invalid prices
    df["price_valid"] = df["cleaned_price"].notna() & (df["cleaned_price"] > 0)
    
    # Log statistics
    valid_count = df["price_valid"].sum()
    total_count = len(df)
    logger.info(f"Price cleaning: {valid_count}/{total_count} valid prices")
    
    return df


def validate_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Validate DataFrame records and add validation flags.
    
    Args:
        df: DataFrame to validate
    
    Returns:
        DataFrame with validation columns
    """
    df = df.copy()
    
    # Required fields check
    required_fields = ["product_name", "sku", "retailer", "url", "timestamp"]
    for field in required_fields:
        if field in df.columns:
            df[f"{field}_valid"] = df[field].notna() & (df[field].astype(str).str.len() > 0)
        else:
            df[f"{field}_valid"] = False
    
    # Overall validity
    validity_cols = [f"{f}_valid" for f in required_fields if f"{f}_valid" in df.columns]
    validity_cols.append("price_valid")
    
    df["is_valid"] = df[validity_cols].all(axis=1)
    
    return df


def deduplicate_records(df: pd.DataFrame) -> pd.DataFrame:
    """
    Remove duplicate records, keeping the most recent.
    
    Duplicates are defined as same SKU + retailer + date (ignoring time).
    
    Args:
        df: DataFrame with potential duplicates
    
    Returns:
        Deduplicated DataFrame
    """
    df = df.copy()
    
    # Extract date from timestamp
    df["date"] = pd.to_datetime(df["timestamp"]).dt.date
    
    # Sort by timestamp descending to keep most recent
    df = df.sort_values("timestamp", ascending=False)
    
    # Drop duplicates
    original_count = len(df)
    df = df.drop_duplicates(subset=["sku", "retailer", "date"], keep="first")
    
    dropped = original_count - len(df)
    if dropped > 0:
        logger.info(f"Deduplicated: removed {dropped} duplicate records")
    
    # Clean up temp column
    df = df.drop(columns=["date"])
    
    return df


# =============================================================================
# ETL PIPELINE CLASS
# =============================================================================

class ETLPipeline:
    """
    Main ETL pipeline for processing scraped data.
    
    Usage:
        pipeline = ETLPipeline()
        stats = pipeline.run(scrape_results)
    """
    
    def __init__(self, db: Optional[DatabaseManager] = None):
        """
        Initialize ETL pipeline.
        
        Args:
            db: Database manager. Uses default if not provided.
        """
        self.db = db or get_db()
        self.scrape_id = generate_scrape_id()
        
    def run(
        self,
        results: list[ScrapeResult],
        deduplicate: bool = True,
        skip_invalid: bool = True
    ) -> ETLStats:
        """
        Run the full ETL pipeline.
        
        Args:
            results: List of scrape results to process
            deduplicate: Whether to remove duplicates
            skip_invalid: Whether to skip invalid records
        
        Returns:
            ETLStats with processing statistics
        """
        logger.info(f"Starting ETL pipeline for {len(results)} records")
        
        stats = ETLStats(
            scrape_id=self.scrape_id,
            timestamp=get_timestamp(),
            total_records=len(results),
        )
        
        if not results:
            logger.warning("No results to process")
            return stats
        
        try:
            # Step 1: Convert to DataFrame
            df = results_to_dataframe(results)
            logger.debug(f"Converted {len(df)} results to DataFrame")
            
            # Step 2: Clean prices
            df = clean_prices_batch(df)
            
            # Step 3: Validate
            df = validate_dataframe(df)
            
            # Step 4: Deduplicate (optional)
            if deduplicate:
                df = deduplicate_records(df)
            
            # Step 5: Filter invalid (optional)
            if skip_invalid:
                valid_df = df[df["is_valid"]]
                stats.invalid_records = len(df) - len(valid_df)
                df = valid_df
            
            stats.valid_records = len(df)
            
            # Step 6: Load to database
            inserted = self._load_to_database(df)
            stats.inserted_records = inserted
            stats.skipped_records = stats.valid_records - inserted
            
            logger.info(
                f"ETL complete: {stats.inserted_records} inserted, "
                f"{stats.invalid_records} invalid, "
                f"{stats.skipped_records} skipped"
            )
            
        except Exception as e:
            logger.error(f"ETL pipeline error: {e}")
            stats.errors.append(str(e))
        
        return stats
    
    def _load_to_database(self, df: pd.DataFrame) -> int:
        """
        Load validated records to database.
        
        Args:
            df: DataFrame with validated records
        
        Returns:
            Number of records inserted
        """
        if df.empty:
            return 0
        
        inserted = 0
        
        for _, row in df.iterrows():
            try:
                # Upsert product (returns product_id)
                product_id = self.db.upsert_product(
                    sku=row["sku"],
                    name=row["product_name"],
                    retailer=row["retailer"],
                    url=row["url"],
                    currency=row.get("currency", "USD"),
                )
                
                # Insert price
                timestamp = row["timestamp"]
                if isinstance(timestamp, str):
                    timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                
                self.db.insert_price(
                    product_id=product_id,
                    scrape_id=row.get("scrape_id", self.scrape_id),
                    timestamp=timestamp,
                    raw_price=row.get("raw_price"),
                    cleaned_price=row.get("cleaned_price"),
                    currency=row.get("currency", "USD"),
                    in_stock=row.get("in_stock", True),
                )
                
                inserted += 1
                
            except Exception as e:
                logger.error(f"Failed to insert record: {e}")
        
        return inserted
    
    def run_from_file(self, json_file: str) -> ETLStats:
        """
        Run ETL from a JSON file of scrape results.
        
        Args:
            json_file: Path to JSON file with scrape results
        
        Returns:
            ETLStats with processing statistics
        """
        logger.info(f"Loading scrape results from {json_file}")
        
        with open(json_file, "r") as f:
            data = json.load(f)
        
        # Convert dicts to ScrapeResult objects
        results = []
        for item in data:
            # Handle timestamp conversion
            if "timestamp" in item and isinstance(item["timestamp"], str):
                item["timestamp"] = datetime.fromisoformat(
                    item["timestamp"].replace("Z", "+00:00")
                )
            results.append(ScrapeResult(**item))
        
        return self.run(results)


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================

def run_etl(
    results: Optional[list[ScrapeResult]] = None,
    json_file: Optional[str] = None,
    db: Optional[DatabaseManager] = None
) -> ETLStats:
    """
    Run ETL pipeline with results or from file.
    
    Args:
        results: List of scrape results (optional)
        json_file: Path to JSON file (optional)
        db: Database manager (optional)
    
    Returns:
        ETLStats with processing statistics
    """
    pipeline = ETLPipeline(db)
    
    if json_file:
        return pipeline.run_from_file(json_file)
    elif results:
        return pipeline.run(results)
    else:
        raise ValueError("Either results or json_file must be provided")


def load_sample_data(db: Optional[DatabaseManager] = None) -> ETLStats:
    """
    Load sample data for testing/development.
    
    Creates mock scrape results and runs them through ETL.
    """
    from datetime import timedelta
    import random
    
    db = db or get_db()
    products = get_enabled_products()
    
    logger.info("Generating sample data for development...")
    
    # Generate mock results for the last 30 days
    results = []
    base_prices = {"LAPTOP-001": 999.99, "HEADPHONES-002": 199.99, "MONITOR-003": 349.99}
    scrape_id = generate_scrape_id()
    
    for days_ago in range(30, -1, -1):
        timestamp = datetime.utcnow() - timedelta(days=days_ago)
        
        for product in products:
            base_price = base_prices.get(product.sku, 100.0)
            # Add some random variation
            price = base_price * (1 + random.uniform(-0.15, 0.10))
            
            results.append(ScrapeResult(
                product_name=product.name,
                sku=product.sku,
                retailer=product.retailer,
                url=product.url,
                scrape_id=scrape_id,
                timestamp=timestamp,
                success=True,
                raw_price=f"${price:.2f}",
                currency=product.currency.value,
                in_stock=random.random() > 0.1,  # 90% in stock
            ))
    
    pipeline = ETLPipeline(db)
    return pipeline.run(results, deduplicate=False)


# =============================================================================
# CLI INTERFACE
# =============================================================================

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Price Tracker ETL Pipeline")
    parser.add_argument(
        "--input", "-i",
        type=str,
        help="Input JSON file with scrape results"
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Load sample data for testing"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )
    
    args = parser.parse_args()
    
    setup_logger("DEBUG" if args.debug else "INFO", "logs/etl.log")
    
    if args.sample:
        stats = load_sample_data()
    elif args.input:
        stats = run_etl(json_file=args.input)
    else:
        print("Please provide --input or --sample flag")
        parser.print_help()
        exit(1)
    
    # Print summary
    print(f"\n{'='*50}")
    print("ETL SUMMARY")
    print(f"{'='*50}")
    print(f"Total records:    {stats.total_records}")
    print(f"Valid records:    {stats.valid_records}")
    print(f"Invalid records:  {stats.invalid_records}")
    print(f"Inserted records: {stats.inserted_records}")
    print(f"Success rate:     {stats.success_rate():.1f}%")
    
    if stats.errors:
        print(f"\nErrors:")
        for error in stats.errors:
            print(f"  - {error}")
