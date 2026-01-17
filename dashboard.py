"""
Streamlit Dashboard for Price Tracker
=====================================

Interactive dashboard for visualizing price data:
- Time series price charts with moving averages
- Multi-retailer comparison
- Price alerts and notifications
- Discount detection
- Historical analytics

Design Reasoning:
- Streamlit for rapid dashboard development
- Plotly for interactive charts
- Session state for user preferences
- Modular components for maintainability
"""

import streamlit as st
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
from datetime import datetime, timedelta

from config import get_dashboard_config, DashboardConfig
from db import DatabaseManager, get_db
from analytics import AnalyticsEngine, PriceAnalytics


# =============================================================================
# PAGE CONFIGURATION
# =============================================================================

def configure_page():
    """Set up Streamlit page configuration."""
    config = get_dashboard_config()
    st.set_page_config(
        page_title=config.page_title,
        page_icon=config.page_icon,
        layout=config.layout,
        initial_sidebar_state="expanded",
    )
    
    # Custom CSS for better styling
    st.markdown("""
        <style>
        .metric-card {
            background-color: #f0f2f6;
            border-radius: 10px;
            padding: 20px;
            margin: 10px 0;
        }
        .alert-box {
            background-color: #ffebee;
            border-left: 4px solid #f44336;
            padding: 15px;
            margin: 10px 0;
            border-radius: 4px;
        }
        .success-box {
            background-color: #e8f5e9;
            border-left: 4px solid #4caf50;
            padding: 15px;
            margin: 10px 0;
            border-radius: 4px;
        }
        .stMetric {
            background-color: #ffffff;
            padding: 15px;
            border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }
        </style>
    """, unsafe_allow_html=True)


# =============================================================================
# DATA LOADING
# =============================================================================

@st.cache_resource
def get_database() -> DatabaseManager:
    """Get cached database connection."""
    db = get_db()
    return db


@st.cache_resource
def get_analytics() -> AnalyticsEngine:
    """Get cached analytics engine."""
    return AnalyticsEngine()


@st.cache_data(ttl=300)  # Cache for 5 minutes
def load_products():
    """Load all products from database as serializable dicts."""
    db = get_database()
    products = db.get_all_products()
    # Convert ORM objects to dicts for Streamlit caching
    return [{"id": p.id, "name": p.name, "retailer": p.retailer, "sku": p.sku} for p in products]


@st.cache_data(ttl=300)
def load_price_history(product_id: int, days: int = 90):
    """Load price history for a product."""
    db = get_database()
    return db.get_price_dataframe(product_id=product_id, days=days)


@st.cache_data(ttl=300)
def load_analytics(product_id: int) -> dict:
    """Load analytics for a product (returns dict for caching)."""
    engine = get_analytics()
    analytics = engine.get_product_analytics(product_id)
    if analytics:
        return analytics.__dict__
    return {}


@st.cache_data(ttl=300)
def load_comparison_data(sku: str, days: int = 30):
    """Load price comparison data for SKU."""
    db = get_database()
    return db.get_comparison_data(sku=sku, days=days)


# =============================================================================
# CHART COMPONENTS
# =============================================================================

def create_price_chart(
    df: pd.DataFrame,
    show_ma: bool = True,
    title: str = "Price History"
) -> go.Figure:
    """
    Create interactive price history chart.
    
    Args:
        df: DataFrame with price data
        show_ma: Whether to show moving averages
        title: Chart title
    
    Returns:
        Plotly figure
    """
    if df.empty:
        fig = go.Figure()
        fig.add_annotation(
            text="No price data available",
            xref="paper", yref="paper",
            x=0.5, y=0.5, showarrow=False
        )
        return fig
    
    # Calculate moving averages
    df = df.sort_values("timestamp")
    df["ma_7d"] = df["cleaned_price"].rolling(window=7, min_periods=1).mean()
    df["ma_30d"] = df["cleaned_price"].rolling(window=30, min_periods=1).mean()
    
    fig = go.Figure()
    
    # Price line
    fig.add_trace(go.Scatter(
        x=df["timestamp"],
        y=df["cleaned_price"],
        mode="lines+markers",
        name="Price",
        line=dict(color="#1f77b4", width=2),
        marker=dict(size=6),
        hovertemplate="$%{y:.2f}<br>%{x}<extra></extra>"
    ))
    
    # Moving averages
    if show_ma:
        fig.add_trace(go.Scatter(
            x=df["timestamp"],
            y=df["ma_7d"],
            mode="lines",
            name="7-Day MA",
            line=dict(color="#ff7f0e", width=1, dash="dash"),
            hovertemplate="7d MA: $%{y:.2f}<extra></extra>"
        ))
        
        fig.add_trace(go.Scatter(
            x=df["timestamp"],
            y=df["ma_30d"],
            mode="lines",
            name="30-Day MA",
            line=dict(color="#2ca02c", width=1, dash="dot"),
            hovertemplate="30d MA: $%{y:.2f}<extra></extra>"
        ))
    
    fig.update_layout(
        title=title,
        xaxis_title="Date",
        yaxis_title="Price ($)",
        hovermode="x unified",
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1
        ),
        margin=dict(l=50, r=50, t=80, b=50),
    )
    
    return fig


def create_comparison_chart(df: pd.DataFrame, sku: str) -> go.Figure:
    """
    Create multi-retailer price comparison chart.
    
    Args:
        df: DataFrame with comparison data
        sku: Product SKU being compared
    
    Returns:
        Plotly figure
    """
    if df.empty:
        fig = go.Figure()
        fig.add_annotation(
            text="No comparison data available",
            xref="paper", yref="paper",
            x=0.5, y=0.5, showarrow=False
        )
        return fig
    
    fig = go.Figure()
    
    # Group by retailer
    colors = px.colors.qualitative.Set2
    
    for i, (retailer, group) in enumerate(df.groupby("retailer")):
        group = group.sort_values("timestamp")
        fig.add_trace(go.Scatter(
            x=group["timestamp"],
            y=group["cleaned_price"],
            mode="lines+markers",
            name=retailer,
            line=dict(color=colors[i % len(colors)], width=2),
            marker=dict(size=6),
            hovertemplate=f"{retailer}<br>${{y:.2f}}<br>%{{x}}<extra></extra>"
        ))
    
    fig.update_layout(
        title=f"Price Comparison - {sku}",
        xaxis_title="Date",
        yaxis_title="Price ($)",
        hovermode="x unified",
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1
        ),
        margin=dict(l=50, r=50, t=80, b=50),
    )
    
    return fig


def create_volatility_gauge(volatility_score: float) -> go.Figure:
    """
    Create a gauge chart for volatility score.
    
    Args:
        volatility_score: Volatility as coefficient of variation (0-1)
    
    Returns:
        Plotly figure
    """
    # Convert to percentage for display
    volatility_pct = (volatility_score or 0) * 100
    
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=volatility_pct,
        title={"text": "Price Volatility"},
        number={"suffix": "%"},
        gauge={
            "axis": {"range": [0, 30]},
            "bar": {"color": "#1f77b4"},
            "steps": [
                {"range": [0, 10], "color": "#d4edda"},
                {"range": [10, 20], "color": "#fff3cd"},
                {"range": [20, 30], "color": "#f8d7da"},
            ],
            "threshold": {
                "line": {"color": "red", "width": 4},
                "thickness": 0.75,
                "value": 15
            }
        }
    ))
    
    fig.update_layout(
        height=250,
        margin=dict(l=20, r=20, t=50, b=20),
    )
    
    return fig


# =============================================================================
# DASHBOARD SECTIONS
# =============================================================================

def render_sidebar():
    """Render the sidebar with product selection and filters."""
    st.sidebar.title("Filters")
    
    products = load_products()
    
    if not products:
        st.sidebar.warning("No products in database. Run the scraper first!")
        return None, None
    
    # Product selection
    product_options = {f"{p['name']} ({p['retailer']})": p['id'] for p in products}
    selected_label = st.sidebar.selectbox(
        "Select Product",
        options=list(product_options.keys())
    )
    selected_product_id = product_options.get(selected_label)
    
    # Date range
    days = st.sidebar.slider(
        "History (days)",
        min_value=7,
        max_value=365,
        value=30
    )
    
    # Display options
    st.sidebar.subheader("Display Options")
    show_ma = st.sidebar.checkbox("Show Moving Averages", value=True)
    
    # Quick actions
    st.sidebar.subheader("Quick Actions")
    if st.sidebar.button("🔄 Refresh Data"):
        st.cache_data.clear()
        st.rerun()
    
    return selected_product_id, {"days": days, "show_ma": show_ma}


def render_metrics(analytics: dict):
    """Render key metrics cards."""
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        current = analytics.get("current_price")
        st.metric(
            "Current Price",
            f"${current:.2f}" if current else "N/A",
            delta=f"{analytics.get('pct_change_24h', 0):.1f}%" if analytics.get('pct_change_24h') else None,
            delta_color="inverse"  # Red for increase (bad for buyer)
        )
    
    with col2:
        ma_7d = analytics.get("ma_7d")
        st.metric(
            "7-Day Average",
            f"${ma_7d:.2f}" if ma_7d else "N/A"
        )
    
    with col3:
        min_30d = analytics.get("min_price_30d")
        st.metric(
            "30-Day Low",
            f"${min_30d:.2f}" if min_30d else "N/A"
        )
    
    with col4:
        all_time_low = analytics.get("min_price_all_time")
        st.metric(
            "All-Time Low",
            f"${all_time_low:.2f}" if all_time_low else "N/A"
        )


def render_alerts(analytics: dict):
    """Render price alerts section."""
    if analytics.get("price_drop_alert"):
        st.markdown(f"""
            <div class="alert-box">
                <strong>Price Alert!</strong><br>
                {analytics.get('alert_message', 'Price drop detected!')}
            </div>
        """, unsafe_allow_html=True)
    elif analytics.get("is_at_discount"):
        discount = analytics.get("discount_amount", 0)
        st.markdown(f"""
            <div class="success-box">
                <strong>Discount Available!</strong><br>
                This product is ${discount:.2f} below its 90-day average price.
            </div>
        """, unsafe_allow_html=True)


def render_comparison_section(sku: str, days: int):
    """Render multi-retailer comparison."""
    st.subheader("Retailer Comparison")
    
    df = load_comparison_data(sku, days)
    
    if df.empty:
        st.info("No comparison data available for this SKU.")
        return
    
    # Get latest prices by retailer
    latest_prices = df.sort_values("timestamp").groupby("retailer").last()[["cleaned_price"]]
    latest_prices = latest_prices.reset_index()
    latest_prices.columns = ["Retailer", "Price"]
    latest_prices["Price"] = latest_prices["Price"].apply(lambda x: f"${x:.2f}")
    
    col1, col2 = st.columns([1, 2])
    
    with col1:
        st.dataframe(
            latest_prices.sort_values("Price"),
            hide_index=True,
            use_container_width=True
        )
    
    with col2:
        fig = create_comparison_chart(df, sku)
        st.plotly_chart(fig, use_container_width=True)


def render_analytics_detail(analytics: dict):
    """Render detailed analytics section."""
    st.subheader("Detailed Analytics")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("**Price Changes**")
        changes = {
            "24 Hours": analytics.get("pct_change_24h"),
            "7 Days": analytics.get("pct_change_7d"),
            "30 Days": analytics.get("pct_change_30d"),
            "vs 90d Baseline": analytics.get("pct_vs_baseline"),
        }
        
        for period, change in changes.items():
            if change is not None:
                color = "🟢" if change < 0 else ("🔴" if change > 0 else "⚪")
                st.markdown(f"{color} **{period}:** {change:+.1f}%")
            else:
                st.markdown(f"⚪ **{period}:** N/A")
    
    with col2:
        volatility = analytics.get("volatility_score")
        if volatility is not None:
            fig = create_volatility_gauge(volatility)
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Insufficient data for volatility calculation.")


# =============================================================================
# MAIN DASHBOARD
# =============================================================================

def main():
    """Main dashboard entry point."""
    configure_page()
    
    st.title("Price Tracker Dashboard")
    st.markdown("Track prices across retailers and get alerts on the best deals.")
    
    # Sidebar
    selected_product_id, options = render_sidebar()
    
    if selected_product_id is None:
        st.warning("No products available. Please run the scraper and ETL pipeline first.")
        
        st.markdown("""
        ### Getting Started
        
        1. **Configure products** in `config.py`
        2. **Run the scraper**: `python scraper.py`
        3. **Process data**: `python etl.py --input data/scrape_results.json`
        4. **Or load sample data**: `python etl.py --sample`
        5. **Refresh this page**
        """)
        return
    
    # Load data
    analytics = load_analytics(selected_product_id)
    df = load_price_history(selected_product_id, options["days"])
    
    # Alerts section
    render_alerts(analytics)
    
    # Key metrics
    render_metrics(analytics)
    
    st.markdown("---")
    
    # Price chart
    st.subheader("Price History")
    fig = create_price_chart(
        df,
        show_ma=options["show_ma"],
        title=f"Price History - {analytics.get('product_name', 'Product')}"
    )
    st.plotly_chart(fig, use_container_width=True)
    
    st.markdown("---")
    
    # Retailer comparison
    sku = analytics.get("sku")
    if sku:
        render_comparison_section(sku, options["days"])
    
    st.markdown("---")
    
    # Detailed analytics
    render_analytics_detail(analytics)
    
    st.markdown("---")
    
    # Raw data (expandable)
    with st.expander("View Raw Data"):
        if not df.empty:
            st.dataframe(
                df[["timestamp", "retailer", "cleaned_price", "in_stock"]].sort_values(
                    "timestamp", ascending=False
                ),
                hide_index=True,
                use_container_width=True
            )
        else:
            st.info("No data available.")
    
    # Footer
    st.markdown("---")
    st.markdown(
        f"*Last updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}* | "
        f"*Product ID: {selected_product_id}*"
    )


# =============================================================================
# ALERTS PAGE
# =============================================================================

def alerts_page():
    """Dedicated alerts page."""
    configure_page()
    
    st.title("Price Alerts")
    st.markdown("Products with significant price changes.")
    
    engine = get_analytics()
    alerts = engine.get_price_alerts()
    
    if not alerts:
        st.success("No active alerts! All prices are stable.")
        return
    
    for alert in alerts:
        with st.container():
            col1, col2, col3 = st.columns([3, 1, 1])
            
            with col1:
                st.markdown(f"### {alert.product_name}")
                st.markdown(f"**Retailer:** {alert.retailer}")
                st.markdown(f"**Alert:** {alert.alert_message}")
            
            with col2:
                st.metric(
                    "Current Price",
                    f"${alert.current_price:.2f}" if alert.current_price else "N/A"
                )
            
            with col3:
                st.metric(
                    "7-Day Change",
                    f"{alert.pct_change_7d:.1f}%" if alert.pct_change_7d else "N/A"
                )
            
            st.markdown("---")


# =============================================================================
# ENTRY POINT
# =============================================================================

if __name__ == "__main__":
    main()
