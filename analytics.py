"""
Analytics Module for Price Tracker
==================================

This module provides data science metrics and analysis:
- Moving averages (7-day, 30-day)
- Price volatility and standard deviation
- Percent change calculations
- Discount detection vs baseline
- Seasonal trend analysis (optional)

Design Reasoning:
- Pure Pandas for efficient vectorized calculations
- Separate functions for composability
- AnalyticsEngine class for stateful analysis
- Clear output structures for dashboard integration
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
import numpy as np
from loguru import logger

from config import get_analytics_config, AnalyticsConfig
from db import DatabaseManager, get_db


# =============================================================================
# DATA STRUCTURES
# =============================================================================

@dataclass
class PriceAnalytics:
    """
    Computed analytics for a single product.
    
    Contains all metrics needed for dashboard display.
    """
    product_id: int
    product_name: str
    retailer: str
    sku: str
    
    # Current state
    current_price: Optional[float] = None
    last_updated: Optional[datetime] = None
    in_stock: bool = True
    
    # Moving averages
    ma_7d: Optional[float] = None
    ma_30d: Optional[float] = None
    
    # Price range
    min_price_30d: Optional[float] = None
    max_price_30d: Optional[float] = None
    min_price_all_time: Optional[float] = None
    
    # Volatility
    std_dev_30d: Optional[float] = None
    volatility_score: Optional[float] = None  # std/mean
    
    # Change metrics
    pct_change_24h: Optional[float] = None
    pct_change_7d: Optional[float] = None
    pct_change_30d: Optional[float] = None
    
    # Baseline comparison
    baseline_price: Optional[float] = None  # 90-day average
    pct_vs_baseline: Optional[float] = None
    is_at_discount: bool = False
    discount_amount: Optional[float] = None
    
    # Alerts
    price_drop_alert: bool = False
    alert_message: Optional[str] = None


@dataclass
class MultiRetailerComparison:
    """
    Price comparison across retailers for the same SKU.
    """
    sku: str
    product_name: str
    timestamp: datetime
    
    # Prices by retailer
    prices: dict[str, float] = field(default_factory=dict)
    
    # Best deal
    lowest_price: Optional[float] = None
    lowest_retailer: Optional[str] = None
    
    # Spread
    price_spread: Optional[float] = None  # max - min
    price_spread_pct: Optional[float] = None  # spread as % of min


@dataclass
class TrendAnalysis:
    """
    Trend analysis results for a product.
    """
    product_id: int
    trend_direction: str  # "up", "down", "stable"
    trend_strength: float  # 0-1 scale
    trend_slope: float  # Price change per day
    r_squared: float  # Fit quality
    forecast_7d: Optional[float] = None  # Simple linear forecast


# =============================================================================
# CORE ANALYTICS FUNCTIONS
# =============================================================================

def calculate_moving_average(series: pd.Series, window: int) -> pd.Series:
    """
    Calculate simple moving average.
    
    Args:
        series: Price series
        window: Window size in periods
    
    Returns:
        Series with moving average
    """
    return series.rolling(window=window, min_periods=1).mean()


def calculate_exponential_moving_average(series: pd.Series, span: int) -> pd.Series:
    """
    Calculate exponential moving average (more weight on recent data).
    
    Args:
        series: Price series
        span: EMA span (similar to window)
    
    Returns:
        Series with EMA values
    """
    return series.ewm(span=span, adjust=False).mean()


def calculate_volatility(series: pd.Series, window: int = 30) -> tuple[float, float]:
    """
    Calculate price volatility metrics.
    
    Args:
        series: Price series
        window: Window for calculation
    
    Returns:
        Tuple of (standard deviation, volatility score)
    """
    if len(series) < 2:
        return (None, None)
    
    recent = series.tail(window)
    std_dev = recent.std()
    mean_price = recent.mean()
    
    # Volatility score: coefficient of variation
    volatility_score = (std_dev / mean_price) if mean_price > 0 else None
    
    return (std_dev, volatility_score)


def calculate_percent_change(
    df: pd.DataFrame,
    price_col: str = "cleaned_price",
    periods: list[int] = [1, 7, 30]
) -> pd.DataFrame:
    """
    Calculate percent change over multiple periods.
    
    Args:
        df: DataFrame with price data (must be sorted by timestamp)
        price_col: Column name for prices
        periods: List of period lengths
    
    Returns:
        DataFrame with added pct_change columns
    """
    df = df.copy()
    
    for period in periods:
        col_name = f"pct_change_{period}d"
        df[col_name] = df[price_col].pct_change(periods=period) * 100
    
    return df


def detect_price_drops(
    df: pd.DataFrame,
    threshold_pct: float = 10.0,
    price_col: str = "cleaned_price"
) -> pd.DataFrame:
    """
    Detect significant price drops.
    
    Args:
        df: DataFrame with price data
        threshold_pct: Minimum drop percentage to flag
        price_col: Column name for prices
    
    Returns:
        DataFrame with price_drop_alert column
    """
    df = df.copy()
    
    # Calculate rolling max to compare against
    df["rolling_max_7d"] = df[price_col].rolling(window=7, min_periods=1).max()
    
    # Calculate drop from recent high
    df["drop_from_high_pct"] = (
        (df["rolling_max_7d"] - df[price_col]) / df["rolling_max_7d"] * 100
    )
    
    # Flag drops exceeding threshold
    df["price_drop_alert"] = df["drop_from_high_pct"] >= threshold_pct
    
    return df


def calculate_baseline_price(
    df: pd.DataFrame,
    lookback_days: int = 90,
    price_col: str = "cleaned_price",
    timestamp_col: str = "timestamp"
) -> float:
    """
    Calculate baseline price (historical average for comparison).
    
    Args:
        df: DataFrame with price history
        lookback_days: Days to include in baseline
        price_col: Column name for prices
        timestamp_col: Column name for timestamps
    
    Returns:
        Baseline price (mean of lookback period)
    """
    cutoff = datetime.utcnow() - timedelta(days=lookback_days)
    
    df = df.copy()
    df[timestamp_col] = pd.to_datetime(df[timestamp_col])
    
    historical = df[df[timestamp_col] >= cutoff]
    
    if historical.empty:
        return df[price_col].mean()
    
    return historical[price_col].mean()


def analyze_trend(
    df: pd.DataFrame,
    price_col: str = "cleaned_price",
    timestamp_col: str = "timestamp"
) -> TrendAnalysis:
    """
    Perform linear regression trend analysis.
    
    Args:
        df: DataFrame with price data
        price_col: Column name for prices
        timestamp_col: Column name for timestamps
    
    Returns:
        TrendAnalysis with direction and strength
    """
    if len(df) < 3:
        return TrendAnalysis(
            product_id=df["product_id"].iloc[0] if "product_id" in df.columns else 0,
            trend_direction="stable",
            trend_strength=0.0,
            trend_slope=0.0,
            r_squared=0.0,
        )
    
    df = df.copy()
    df[timestamp_col] = pd.to_datetime(df[timestamp_col])
    
    # Convert to numeric (days since start)
    df["days"] = (df[timestamp_col] - df[timestamp_col].min()).dt.days
    
    # Simple linear regression using numpy
    x = df["days"].values
    y = df[price_col].values
    
    # Remove NaN values
    mask = ~np.isnan(y)
    x = x[mask]
    y = y[mask]
    
    if len(x) < 2:
        return TrendAnalysis(
            product_id=df["product_id"].iloc[0] if "product_id" in df.columns else 0,
            trend_direction="stable",
            trend_strength=0.0,
            trend_slope=0.0,
            r_squared=0.0,
        )
    
    # Calculate slope and intercept
    slope, intercept = np.polyfit(x, y, 1)
    
    # Calculate R-squared
    y_pred = slope * x + intercept
    ss_res = np.sum((y - y_pred) ** 2)
    ss_tot = np.sum((y - np.mean(y)) ** 2)
    r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
    
    # Determine trend direction
    if abs(slope) < 0.01 * np.mean(y):  # Less than 1% per day
        direction = "stable"
    elif slope > 0:
        direction = "up"
    else:
        direction = "down"
    
    # Trend strength based on R-squared and slope magnitude
    strength = min(1.0, abs(r_squared) * (abs(slope) / np.mean(y) * 10))
    
    # 7-day forecast
    max_day = x.max()
    forecast_7d = slope * (max_day + 7) + intercept
    
    return TrendAnalysis(
        product_id=df["product_id"].iloc[0] if "product_id" in df.columns else 0,
        trend_direction=direction,
        trend_strength=strength,
        trend_slope=slope,
        r_squared=r_squared,
        forecast_7d=forecast_7d,
    )


# =============================================================================
# ANALYTICS ENGINE CLASS
# =============================================================================

class AnalyticsEngine:
    """
    Main analytics engine for computing product metrics.
    
    Usage:
        engine = AnalyticsEngine()
        analytics = engine.get_product_analytics(product_id=1)
        comparison = engine.compare_retailers(sku="LAPTOP-001")
    """
    
    def __init__(
        self,
        db: Optional[DatabaseManager] = None,
        config: Optional[AnalyticsConfig] = None
    ):
        """
        Initialize analytics engine.
        
        Args:
            db: Database manager. Uses default if not provided.
            config: Analytics configuration.
        """
        self.db = db or get_db()
        self.config = config or get_analytics_config()
    
    def get_product_analytics(self, product_id: int) -> Optional[PriceAnalytics]:
        """
        Compute full analytics for a single product.
        
        Args:
            product_id: Product to analyze
        
        Returns:
            PriceAnalytics with all computed metrics
        """
        # Get product info
        product = self.db.get_product_by_id(product_id)
        if not product:
            logger.warning(f"Product {product_id} not found")
            return None
        
        # Get price history
        df = self.db.get_price_dataframe(product_id=product_id, days=90)
        
        if df.empty:
            return PriceAnalytics(
                product_id=product_id,
                product_name=product.name,
                retailer=product.retailer,
                sku=product.sku,
            )
        
        # Sort by timestamp
        df = df.sort_values("timestamp")
        prices = df["cleaned_price"].dropna()
        
        # Current state
        latest = df.iloc[-1]
        current_price = latest["cleaned_price"]
        
        # Moving averages
        ma_7d = prices.tail(7).mean() if len(prices) >= 7 else prices.mean()
        ma_30d = prices.tail(30).mean() if len(prices) >= 30 else prices.mean()
        
        # Price range
        recent_30d = prices.tail(30)
        min_price_30d = recent_30d.min() if len(recent_30d) > 0 else None
        max_price_30d = recent_30d.max() if len(recent_30d) > 0 else None
        min_price_all_time = prices.min() if len(prices) > 0 else None
        
        # Volatility
        std_dev_30d, volatility_score = calculate_volatility(prices, 30)
        
        # Percent changes
        if len(prices) >= 2:
            pct_change_24h = ((current_price - prices.iloc[-2]) / prices.iloc[-2] * 100) if len(prices) >= 2 else None
        else:
            pct_change_24h = None
        
        if len(prices) >= 8:
            price_7d_ago = prices.iloc[-8] if len(prices) >= 8 else prices.iloc[0]
            pct_change_7d = ((current_price - price_7d_ago) / price_7d_ago * 100)
        else:
            pct_change_7d = None
        
        if len(prices) >= 31:
            price_30d_ago = prices.iloc[-31]
            pct_change_30d = ((current_price - price_30d_ago) / price_30d_ago * 100)
        else:
            pct_change_30d = None
        
        # Baseline comparison
        baseline_price = calculate_baseline_price(
            df, self.config.baseline_lookback_days
        )
        pct_vs_baseline = None
        if baseline_price and baseline_price > 0:
            pct_vs_baseline = ((current_price - baseline_price) / baseline_price * 100)
        
        is_at_discount = pct_vs_baseline is not None and pct_vs_baseline < -self.config.price_drop_alert_percent
        discount_amount = baseline_price - current_price if is_at_discount else None
        
        # Price drop alert
        price_drop_alert = False
        alert_message = None
        
        if pct_change_7d is not None and pct_change_7d < -self.config.price_drop_alert_percent:
            price_drop_alert = True
            alert_message = f"Price dropped {abs(pct_change_7d):.1f}% in the last 7 days!"
        elif is_at_discount:
            price_drop_alert = True
            alert_message = f"Price is {abs(pct_vs_baseline):.1f}% below 90-day average!"
        
        return PriceAnalytics(
            product_id=product_id,
            product_name=product.name,
            retailer=product.retailer,
            sku=product.sku,
            current_price=current_price,
            last_updated=latest["timestamp"],
            in_stock=latest.get("in_stock", True),
            ma_7d=ma_7d,
            ma_30d=ma_30d,
            min_price_30d=min_price_30d,
            max_price_30d=max_price_30d,
            min_price_all_time=min_price_all_time,
            std_dev_30d=std_dev_30d,
            volatility_score=volatility_score,
            pct_change_24h=pct_change_24h,
            pct_change_7d=pct_change_7d,
            pct_change_30d=pct_change_30d,
            baseline_price=baseline_price,
            pct_vs_baseline=pct_vs_baseline,
            is_at_discount=is_at_discount,
            discount_amount=discount_amount,
            price_drop_alert=price_drop_alert,
            alert_message=alert_message,
        )
    
    def compare_retailers(self, sku: str) -> Optional[MultiRetailerComparison]:
        """
        Compare prices across retailers for the same SKU.
        
        Args:
            sku: Product SKU to compare
        
        Returns:
            MultiRetailerComparison with price data
        """
        # Get all products with this SKU
        products = self.db.get_products_by_sku(sku)
        
        if not products:
            logger.warning(f"No products found for SKU: {sku}")
            return None
        
        prices = {}
        product_name = products[0].name
        
        for product in products:
            latest = self.db.get_latest_price(product.id)
            if latest and latest.cleaned_price:
                prices[product.retailer] = latest.cleaned_price
        
        if not prices:
            return None
        
        # Find best deal
        lowest_retailer = min(prices, key=prices.get)
        lowest_price = prices[lowest_retailer]
        
        # Calculate spread
        price_values = list(prices.values())
        price_spread = max(price_values) - min(price_values)
        price_spread_pct = (price_spread / min(price_values) * 100) if min(price_values) > 0 else None
        
        return MultiRetailerComparison(
            sku=sku,
            product_name=product_name,
            timestamp=datetime.utcnow(),
            prices=prices,
            lowest_price=lowest_price,
            lowest_retailer=lowest_retailer,
            price_spread=price_spread,
            price_spread_pct=price_spread_pct,
        )
    
    def get_all_analytics(self) -> list[PriceAnalytics]:
        """
        Compute analytics for all products.
        
        Returns:
            List of PriceAnalytics for each product
        """
        products = self.db.get_all_products()
        
        analytics = []
        for product in products:
            result = self.get_product_analytics(product.id)
            if result:
                analytics.append(result)
        
        return analytics
    
    def get_price_alerts(self) -> list[PriceAnalytics]:
        """
        Get all products with active price alerts.
        
        Returns:
            List of PriceAnalytics with alerts
        """
        all_analytics = self.get_all_analytics()
        return [a for a in all_analytics if a.price_drop_alert]
    
    def get_trend_analysis(self, product_id: int) -> TrendAnalysis:
        """
        Get trend analysis for a product.
        
        Args:
            product_id: Product to analyze
        
        Returns:
            TrendAnalysis with direction and forecast
        """
        df = self.db.get_price_dataframe(product_id=product_id, days=30)
        
        if df.empty:
            return TrendAnalysis(
                product_id=product_id,
                trend_direction="stable",
                trend_strength=0.0,
                trend_slope=0.0,
                r_squared=0.0,
            )
        
        return analyze_trend(df)
    
    def get_price_history_with_analytics(
        self,
        product_id: int,
        days: int = 30
    ) -> pd.DataFrame:
        """
        Get price history with computed analytics columns.
        
        Useful for charting with moving averages, etc.
        
        Args:
            product_id: Product to analyze
            days: Number of days of history
        
        Returns:
            DataFrame with price history and analytics
        """
        df = self.db.get_price_dataframe(product_id=product_id, days=days)
        
        if df.empty:
            return df
        
        df = df.sort_values("timestamp")
        
        # Add moving averages
        df["ma_7d"] = calculate_moving_average(df["cleaned_price"], 7)
        df["ma_30d"] = calculate_moving_average(df["cleaned_price"], 30)
        df["ema_7d"] = calculate_exponential_moving_average(df["cleaned_price"], 7)
        
        # Add percent changes
        df = calculate_percent_change(df)
        
        # Add price drop detection
        df = detect_price_drops(df, self.config.price_drop_alert_percent)
        
        return df


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================

def get_analytics_engine() -> AnalyticsEngine:
    """Get default analytics engine instance."""
    return AnalyticsEngine()


# =============================================================================
# CLI INTERFACE
# =============================================================================

if __name__ == "__main__":
    import argparse
    from utils import setup_logger
    
    parser = argparse.ArgumentParser(description="Price Tracker Analytics")
    parser.add_argument(
        "--product-id", "-p",
        type=int,
        help="Analyze specific product by ID"
    )
    parser.add_argument(
        "--sku", "-s",
        type=str,
        help="Compare retailers for SKU"
    )
    parser.add_argument(
        "--alerts",
        action="store_true",
        help="Show all price drop alerts"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Show analytics for all products"
    )
    
    args = parser.parse_args()
    
    setup_logger("INFO")
    engine = AnalyticsEngine()
    
    if args.product_id:
        analytics = engine.get_product_analytics(args.product_id)
        if analytics:
            print(f"\n{'='*50}")
            print(f"Analytics for: {analytics.product_name}")
            print(f"Retailer: {analytics.retailer}")
            print(f"{'='*50}")
            print(f"Current Price:    ${analytics.current_price:.2f}" if analytics.current_price else "N/A")
            print(f"7-Day MA:         ${analytics.ma_7d:.2f}" if analytics.ma_7d else "N/A")
            print(f"30-Day MA:        ${analytics.ma_30d:.2f}" if analytics.ma_30d else "N/A")
            print(f"30-Day Low:       ${analytics.min_price_30d:.2f}" if analytics.min_price_30d else "N/A")
            print(f"All-Time Low:     ${analytics.min_price_all_time:.2f}" if analytics.min_price_all_time else "N/A")
            print(f"Volatility:       {analytics.volatility_score:.2%}" if analytics.volatility_score else "N/A")
            print(f"vs Baseline:      {analytics.pct_vs_baseline:+.1f}%" if analytics.pct_vs_baseline else "N/A")
            if analytics.price_drop_alert:
                print(f"\n⚠️  ALERT: {analytics.alert_message}")
    
    elif args.sku:
        comparison = engine.compare_retailers(args.sku)
        if comparison:
            print(f"\n{'='*50}")
            print(f"Price Comparison: {comparison.product_name}")
            print(f"SKU: {comparison.sku}")
            print(f"{'='*50}")
            for retailer, price in sorted(comparison.prices.items(), key=lambda x: x[1]):
                marker = "🏆" if retailer == comparison.lowest_retailer else "  "
                print(f"{marker} {retailer}: ${price:.2f}")
            print(f"\nBest Deal: {comparison.lowest_retailer} at ${comparison.lowest_price:.2f}")
            print(f"Price Spread: ${comparison.price_spread:.2f} ({comparison.price_spread_pct:.1f}%)")
    
    elif args.alerts:
        alerts = engine.get_price_alerts()
        if alerts:
            print(f"\n{'='*50}")
            print("PRICE DROP ALERTS")
            print(f"{'='*50}")
            for alert in alerts:
                print(f"\n⚠️  {alert.product_name} ({alert.retailer})")
                print(f"   {alert.alert_message}")
        else:
            print("No active price alerts.")
    
    elif args.all:
        all_analytics = engine.get_all_analytics()
        print(f"\n{'='*50}")
        print(f"ANALYTICS SUMMARY ({len(all_analytics)} products)")
        print(f"{'='*50}")
        for a in all_analytics:
            price_str = f"${a.current_price:.2f}" if a.current_price else "N/A"
            change_str = f"{a.pct_change_7d:+.1f}%" if a.pct_change_7d else "N/A"
            alert = "⚠️" if a.price_drop_alert else "  "
            print(f"{alert} {a.product_name[:30]:<30} | {a.retailer:<10} | {price_str:>10} | 7d: {change_str}")
    
    else:
        parser.print_help()
