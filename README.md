# Price Tracker

A complete end-to-end price tracking data pipeline that scrapes product prices from multiple retailers, stores historical data, computes analytics, and displays insights in an interactive dashboard.

## Features

- **Web Scraping**: Automated price collection using Requests or Playwright
- **ETL Pipeline**: Data cleaning, validation, and transformation with Pandas
- **SQL Storage**: Normalized SQLite database for historical price data
- **Analytics**: Moving averages, volatility, trend detection, and price alerts
- **Interactive Dashboard**: Streamlit-based visualization with Plotly charts
- **Scheduled Runs**: GitHub Actions workflow for automated daily scraping

## Architecture

```
Scraper (scraper.py)  -->  ETL (etl.py)  -->  Database (db.py)
                                                    |
                                                    v
Dashboard (dashboard.py)  <--  Analytics (analytics.py)
```

## Project Structure

```
price-tracker/
    config.py
    scraper.py
    etl.py
    db.py
    analytics.py
    dashboard.py
    main.py
    utils/
        __init__.py
        helpers.py
    data/
    logs/
    .github/
        workflows/
            price_tracker.yml
    requirements.txt
    README.md
```

## Quick Start

### 1. Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/price-tracker.git
cd price-tracker

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Install Playwright browsers (optional, for JS-heavy sites)
playwright install chromium
```

### 2. Initialize with Sample Data

```bash
python main.py init-sample
```

### 3. Launch Dashboard

```bash
python main.py dashboard
```

Open http://localhost:8501 in your browser.

## Usage

### CLI Commands

```bash
# Initialize with sample data (quick start)
python main.py init-sample

# Run web scraper
python main.py scrape
python main.py scrape --playwright  # Use browser for JS sites

# Process scraped data
python main.py etl --input data/scrape_results.json

# Run complete pipeline (scrape + ETL)
python main.py full-pipeline

# View analytics
python main.py analytics
python main.py analytics --alerts  # Show price alerts only

# Launch dashboard
python main.py dashboard
```

### Individual Module Usage

```bash
# Scraper with options
python scraper.py --playwright --output results.json

# ETL pipeline
python etl.py --input data/scrape_results.json
python etl.py --sample  # Load sample data

# Analytics CLI
python analytics.py --product-id 1
python analytics.py --sku LAPTOP-001
python analytics.py --alerts

# Database CLI
python db.py --init
python db.py --stats
python db.py --cleanup 365
```

## Configuration

Edit `config.py` to add your products:

```python
PRODUCTS = [
    ProductConfig(
        name="Your Product Name",
        sku="PRODUCT-SKU",
        retailer="Amazon",
        url="https://www.amazon.com/dp/YOUR_ASIN",
        currency=Currency.USD,
        css_selectors={
            "price": "span.a-price-whole",
            "title": "#productTitle",
            "availability": "#availability span",
        }
    ),
    # Add more products...
]
```

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `DB_PATH` | SQLite database path | `data/price_tracker.db` |
| `SCRAPER_TIMEOUT` | Request timeout (seconds) | `30` |
| `SCRAPER_HEADLESS` | Run browser headless | `true` |
| `ALERT_PRICE_DROP_PERCENT` | Alert threshold | `10.0` |

## Database Schema

### Products Table
| Column | Type | Description |
|--------|------|-------------|
| id | INTEGER | Primary key |
| sku | VARCHAR | Product SKU |
| name | VARCHAR | Product name |
| retailer | VARCHAR | Retailer name |
| url | VARCHAR | Product URL |
| currency | VARCHAR | Currency code |

### Prices Table
| Column | Type | Description |
|--------|------|-------------|
| id | INTEGER | Primary key |
| product_id | INTEGER | FK to products |
| timestamp | DATETIME | Observation time |
| raw_price | VARCHAR | Original scraped string |
| cleaned_price | FLOAT | Parsed numeric value |
| in_stock | BOOLEAN | Availability status |

## Analytics Features

- **Moving Averages**: 7-day and 30-day simple moving averages
- **Volatility Score**: Standard deviation / mean price ratio
- **Percent Changes**: 24h, 7d, 30d price movements
- **Baseline Comparison**: Current vs 90-day average
- **Price Drop Alerts**: Notifications when price drops >10%
- **Trend Analysis**: Linear regression for price direction
- **Multi-Retailer Comparison**: Compare prices across stores

## GitHub Actions

The included workflow (`.github/workflows/price_tracker.yml`) runs automatically:

- **Schedule**: 6:00 AM and 6:00 PM UTC daily
- **Manual Trigger**: Run anytime from Actions tab

### Features:
- Scrapes all configured products
- Processes data through ETL pipeline
- Stores database as artifact
- Generates analytics report
- Checks for price alerts

## Development

### Running Tests

```bash
pytest tests/
```

### Code Style

```bash
black .
flake8 .
```

### Adding a New Retailer

1. Add product config in `config.py`
2. Test CSS selectors with browser dev tools
3. Run scraper in debug mode: `python scraper.py --debug`

## Future Extensions

- [ ] Machine learning price forecasting
- [ ] Email/SMS alerts for price drops
- [ ] Browser extension for manual price capture
- [ ] Multi-currency support with conversion
- [ ] API endpoint for price queries
- [ ] Docker containerization

Built using Python, Pandas, SQLite, and Streamlit
