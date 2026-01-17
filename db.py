"""
Database Module for Price Tracker
=================================

This module handles all SQLite database operations:
- Schema creation and migrations
- Product and price data insertion
- Querying historical data
- Data export utilities

Design Reasoning:
- SQLAlchemy ORM provides type safety and abstraction over raw SQL
- Normalized schema separates products from time-series price data
- Indexes on timestamp and product_id for efficient queries
- Connection pooling handled automatically by SQLAlchemy
"""

import os
from datetime import datetime, timedelta
from typing import Optional
from contextlib import contextmanager

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    text,
)
from sqlalchemy.orm import (
    sessionmaker,
    relationship,
    declarative_base,
    Session,
)
from loguru import logger
import pandas as pd

from config import get_database_config, DatabaseConfig


# =============================================================================
# ORM MODELS
# =============================================================================

Base = declarative_base()


class Product(Base):
    """
    Products table - stores unique products being tracked.
    
    Each product is identified by SKU (stock keeping unit) which allows
    matching the same product across different retailers.
    """
    __tablename__ = "products"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    sku = Column(String(100), nullable=False, index=True)
    name = Column(String(500), nullable=False)
    retailer = Column(String(100), nullable=False)
    url = Column(String(2000), nullable=False)
    currency = Column(String(10), default="USD")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_active = Column(Boolean, default=True)
    
    # Relationship to prices
    prices = relationship("Price", back_populates="product", cascade="all, delete-orphan")
    
    # Composite unique constraint: same SKU + retailer = same product
    __table_args__ = (
        Index("ix_product_sku_retailer", "sku", "retailer", unique=True),
    )
    
    def __repr__(self):
        return f"<Product(id={self.id}, name='{self.name}', retailer='{self.retailer}')>"


class Price(Base):
    """
    Prices table - time-series price data.
    
    Each row represents a single price observation at a point in time.
    This is the core data for historical analysis and trend detection.
    """
    __tablename__ = "prices"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    
    # Scrape metadata
    scrape_id = Column(String(36), nullable=False)  # UUID for batch tracking
    timestamp = Column(DateTime, nullable=False, index=True)
    
    # Price data
    raw_price = Column(String(100))  # Original scraped string
    cleaned_price = Column(Float)     # Parsed numeric value
    currency = Column(String(10), default="USD")
    
    # Availability
    in_stock = Column(Boolean, default=True)
    
    # Relationship to product
    product = relationship("Product", back_populates="prices")
    
    # Indexes for common queries
    __table_args__ = (
        Index("ix_price_product_timestamp", "product_id", "timestamp"),
    )
    
    def __repr__(self):
        return f"<Price(product_id={self.product_id}, price={self.cleaned_price}, time={self.timestamp})>"


# =============================================================================
# DATABASE MANAGER CLASS
# =============================================================================

class DatabaseManager:
    """
    Manages database connections and operations.
    
    Usage:
        db = DatabaseManager()
        db.initialize()
        
        with db.session() as session:
            products = session.query(Product).all()
    """
    
    def __init__(self, config: Optional[DatabaseConfig] = None):
        """
        Initialize database manager.
        
        Args:
            config: Database configuration. Uses default if not provided.
        """
        self.config = config or get_database_config()
        self._engine = None
        self._session_factory = None
        
    @property
    def engine(self):
        """Lazy-load database engine."""
        if self._engine is None:
            # Ensure directory exists
            db_dir = os.path.dirname(self.config.db_path)
            if db_dir:
                os.makedirs(db_dir, exist_ok=True)
            
            # Create SQLite engine
            db_url = f"sqlite:///{self.config.db_path}"
            self._engine = create_engine(
                db_url,
                echo=self.config.echo_sql,
                connect_args={"check_same_thread": False},  # Allow multi-threading
            )
            logger.info(f"Database engine created: {self.config.db_path}")
            
        return self._engine
    
    @property
    def session_factory(self):
        """Get session factory, creating if needed."""
        if self._session_factory is None:
            # expire_on_commit=False allows objects to be used after session closes
            self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        return self._session_factory
    
    @contextmanager
    def session(self) -> Session:
        """
        Context manager for database sessions.
        
        Automatically handles commit/rollback and session cleanup.
        
        Usage:
            with db.session() as session:
                session.add(new_product)
        """
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Database session error: {e}")
            raise
        finally:
            session.close()
    
    def initialize(self) -> None:
        """
        Create all tables if they don't exist.
        
        Safe to call multiple times - won't drop existing data.
        """
        Base.metadata.create_all(self.engine)
        logger.info("Database tables initialized")
    
    def drop_all(self) -> None:
        """
        Drop all tables. USE WITH CAUTION.
        
        Primarily for testing/development.
        """
        Base.metadata.drop_all(self.engine)
        logger.warning("All database tables dropped")
    
    # =========================================================================
    # PRODUCT OPERATIONS
    # =========================================================================
    
    def upsert_product(
        self,
        sku: str,
        name: str,
        retailer: str,
        url: str,
        currency: str = "USD"
    ) -> int:
        """
        Insert or update a product.
        
        Uses SKU + retailer as unique identifier.
        
        Args:
            sku: Product SKU
            name: Product name
            retailer: Retailer name
            url: Product URL
            currency: Currency code
        
        Returns:
            Product ID (int)
        """
        with self.session() as session:
            # Check if product exists
            product = session.query(Product).filter(
                Product.sku == sku,
                Product.retailer == retailer
            ).first()
            
            if product:
                # Update existing
                product.name = name
                product.url = url
                product.currency = currency
                product.updated_at = datetime.utcnow()
                logger.debug(f"Updated product: {product}")
            else:
                # Create new
                product = Product(
                    sku=sku,
                    name=name,
                    retailer=retailer,
                    url=url,
                    currency=currency,
                )
                session.add(product)
                logger.info(f"Created new product: {name} ({retailer})")
            
            session.flush()
            product_id = product.id
        
        return product_id
    
    def get_product_by_id(self, product_id: int) -> Optional[Product]:
        """Get a product by ID."""
        with self.session() as session:
            product = session.query(Product).filter(Product.id == product_id).first()
            if product:
                session.expunge(product)  # Detach from session to use outside
            return product
    
    def get_product_by_sku_retailer(self, sku: str, retailer: str) -> Optional[Product]:
        """Get a product by SKU and retailer combination."""
        with self.session() as session:
            product = session.query(Product).filter(
                Product.sku == sku,
                Product.retailer == retailer
            ).first()
            if product:
                session.expunge(product)
            return product
    
    def get_all_products(self, active_only: bool = True) -> list[Product]:
        """Get all products, optionally filtering to active only."""
        with self.session() as session:
            query = session.query(Product)
            if active_only:
                query = query.filter(Product.is_active == True)
            products = query.all()
            # Detach all objects so they can be used outside session
            for p in products:
                session.expunge(p)
            return products
    
    def get_products_by_sku(self, sku: str) -> list[Product]:
        """Get all retailers selling a product with given SKU."""
        with self.session() as session:
            products = session.query(Product).filter(Product.sku == sku).all()
            for p in products:
                session.expunge(p)
            return products
    
    # =========================================================================
    # PRICE OPERATIONS
    # =========================================================================
    
    def insert_price(
        self,
        product_id: int,
        scrape_id: str,
        timestamp: datetime,
        raw_price: Optional[str],
        cleaned_price: Optional[float],
        currency: str = "USD",
        in_stock: bool = True
    ) -> Price:
        """
        Insert a new price observation.
        
        Args:
            product_id: Foreign key to products table
            scrape_id: UUID for the scrape batch
            timestamp: When the price was observed
            raw_price: Original scraped string
            cleaned_price: Parsed numeric value
            currency: Currency code
            in_stock: Whether product is in stock
        
        Returns:
            Created Price object
        """
        with self.session() as session:
            price = Price(
                product_id=product_id,
                scrape_id=scrape_id,
                timestamp=timestamp,
                raw_price=raw_price,
                cleaned_price=cleaned_price,
                currency=currency,
                in_stock=in_stock,
            )
            session.add(price)
            session.flush()
            price_id = price.id
            
        logger.debug(f"Inserted price: product_id={product_id}, price={cleaned_price}")
        return price
    
    def bulk_insert_prices(self, prices: list[dict]) -> int:
        """
        Bulk insert multiple price records.
        
        More efficient than individual inserts for large batches.
        
        Args:
            prices: List of dicts with price data
        
        Returns:
            Number of records inserted
        """
        with self.session() as session:
            session.bulk_insert_mappings(Price, prices)
            count = len(prices)
        
        logger.info(f"Bulk inserted {count} price records")
        return count
    
    def get_price_history(
        self,
        product_id: int,
        days: Optional[int] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None
    ) -> list[Price]:
        """
        Get price history for a product.
        
        Args:
            product_id: Product to query
            days: Number of days of history (alternative to date range)
            start_date: Start of date range
            end_date: End of date range
        
        Returns:
            List of Price objects ordered by timestamp
        """
        with self.session() as session:
            query = session.query(Price).filter(Price.product_id == product_id)
            
            if days:
                start_date = datetime.utcnow() - timedelta(days=days)
            
            if start_date:
                query = query.filter(Price.timestamp >= start_date)
            if end_date:
                query = query.filter(Price.timestamp <= end_date)
            
            return query.order_by(Price.timestamp.asc()).all()
    
    def get_latest_price(self, product_id: int) -> Optional[Price]:
        """Get the most recent price for a product."""
        with self.session() as session:
            return session.query(Price).filter(
                Price.product_id == product_id
            ).order_by(Price.timestamp.desc()).first()
    
    def get_lowest_price(self, product_id: int, days: int = 30) -> Optional[Price]:
        """Get the lowest price in the last N days."""
        with self.session() as session:
            start_date = datetime.utcnow() - timedelta(days=days)
            return session.query(Price).filter(
                Price.product_id == product_id,
                Price.timestamp >= start_date,
                Price.cleaned_price.isnot(None)
            ).order_by(Price.cleaned_price.asc()).first()
    
    # =========================================================================
    # ANALYTICS QUERIES
    # =========================================================================
    
    def get_price_dataframe(
        self,
        product_id: Optional[int] = None,
        sku: Optional[str] = None,
        days: int = 90
    ) -> pd.DataFrame:
        """
        Get price data as a Pandas DataFrame for analytics.
        
        Args:
            product_id: Filter to specific product
            sku: Filter to all retailers for this SKU
            days: Number of days of history
        
        Returns:
            DataFrame with columns: product_id, name, retailer, timestamp, 
            cleaned_price, in_stock
        """
        query = """
            SELECT 
                p.id as product_id,
                p.name,
                p.sku,
                p.retailer,
                pr.timestamp,
                pr.cleaned_price,
                pr.in_stock,
                pr.currency
            FROM prices pr
            JOIN products p ON pr.product_id = p.id
            WHERE pr.timestamp >= :start_date
        """
        
        params = {"start_date": datetime.utcnow() - timedelta(days=days)}
        
        if product_id:
            query += " AND p.id = :product_id"
            params["product_id"] = product_id
        elif sku:
            query += " AND p.sku = :sku"
            params["sku"] = sku
        
        query += " ORDER BY p.id, pr.timestamp"
        
        with self.engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
        
        # Convert timestamp to datetime
        if not df.empty:
            df["timestamp"] = pd.to_datetime(df["timestamp"])
        
        return df
    
    def get_comparison_data(self, sku: str, days: int = 30) -> pd.DataFrame:
        """
        Get price comparison across retailers for the same SKU.
        
        Useful for multi-retailer price comparison charts.
        """
        return self.get_price_dataframe(sku=sku, days=days)
    
    # =========================================================================
    # MAINTENANCE OPERATIONS
    # =========================================================================
    
    def cleanup_old_data(self, retention_days: int = 365) -> int:
        """
        Remove price data older than retention period.
        
        Args:
            retention_days: Keep data newer than this
        
        Returns:
            Number of records deleted
        """
        cutoff_date = datetime.utcnow() - timedelta(days=retention_days)
        
        with self.session() as session:
            deleted = session.query(Price).filter(
                Price.timestamp < cutoff_date
            ).delete()
            
        logger.info(f"Cleaned up {deleted} price records older than {retention_days} days")
        return deleted
    
    def get_database_stats(self) -> dict:
        """Get statistics about the database."""
        with self.session() as session:
            product_count = session.query(Product).count()
            price_count = session.query(Price).count()
            
            oldest_price = session.query(Price).order_by(Price.timestamp.asc()).first()
            newest_price = session.query(Price).order_by(Price.timestamp.desc()).first()
        
        return {
            "product_count": product_count,
            "price_count": price_count,
            "oldest_record": oldest_price.timestamp if oldest_price else None,
            "newest_record": newest_price.timestamp if newest_price else None,
            "database_path": self.config.db_path,
        }


# =============================================================================
# MODULE-LEVEL CONVENIENCE FUNCTIONS
# =============================================================================

# Default database instance
_default_db: Optional[DatabaseManager] = None


def get_db() -> DatabaseManager:
    """Get or create the default database manager."""
    global _default_db
    if _default_db is None:
        _default_db = DatabaseManager()
        _default_db.initialize()
    return _default_db


def init_database(config: Optional[DatabaseConfig] = None) -> DatabaseManager:
    """Initialize database with optional custom config."""
    global _default_db
    _default_db = DatabaseManager(config)
    _default_db.initialize()
    return _default_db


# =============================================================================
# CLI INTERFACE
# =============================================================================

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Database management CLI")
    parser.add_argument("--init", action="store_true", help="Initialize database tables")
    parser.add_argument("--stats", action="store_true", help="Show database statistics")
    parser.add_argument("--cleanup", type=int, metavar="DAYS", help="Remove data older than N days")
    
    args = parser.parse_args()
    
    from utils import setup_logger
    setup_logger("INFO")
    
    db = get_db()
    
    if args.init:
        db.initialize()
        print("Database initialized successfully")
    
    if args.stats:
        stats = db.get_database_stats()
        print("\nDatabase Statistics:")
        for key, value in stats.items():
            print(f"  {key}: {value}")
    
    if args.cleanup:
        deleted = db.cleanup_old_data(args.cleanup)
        print(f"Cleaned up {deleted} old records")
