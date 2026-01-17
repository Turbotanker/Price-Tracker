"""
Price Tracker - Main Entry Point
================================

Unified CLI for running all price tracker operations.

Usage:
    python main.py scrape          # Run web scraper
    python main.py etl             # Run ETL pipeline
    python main.py analytics       # Show analytics
    python main.py dashboard       # Launch Streamlit dashboard
    python main.py full-pipeline   # Run complete scrape + ETL
    python main.py init-sample     # Initialize with sample data

Design Reasoning:
- Single entry point simplifies usage
- Subcommands for different operations
- Easy to extend with new commands
"""

import argparse
import subprocess
import sys
from pathlib import Path

from loguru import logger


def setup_environment():
    """Ensure required directories exist."""
    Path("data").mkdir(exist_ok=True)
    Path("logs").mkdir(exist_ok=True)


def run_scraper(args):
    """Run the web scraper."""
    from scraper import run_scraper as scraper_run
    from utils import setup_logger
    
    setup_logger("DEBUG" if args.debug else "INFO", "logs/scraper.log")
    
    results = scraper_run(
        use_playwright=args.playwright,
        output_file=args.output or "data/scrape_results.json"
    )
    
    print(f"\nScraped {len(results)} products")
    successful = sum(1 for r in results if r.success)
    print(f"Successful: {successful}/{len(results)}")


def run_etl(args):
    """Run the ETL pipeline."""
    from etl import run_etl as etl_run, load_sample_data
    from utils import setup_logger
    
    setup_logger("DEBUG" if args.debug else "INFO", "logs/etl.log")
    
    if args.sample:
        stats = load_sample_data()
    elif args.input:
        stats = etl_run(json_file=args.input)
    else:
        # Try default location
        default_input = "data/scrape_results.json"
        if Path(default_input).exists():
            stats = etl_run(json_file=default_input)
        else:
            print("No input file specified. Use --input or --sample")
            return
    
    print(f"\nETL Complete:")
    print(f"  Total records:    {stats.total_records}")
    print(f"  Valid:            {stats.valid_records}")
    print(f"  Inserted:         {stats.inserted_records}")
    print(f"  Success rate:     {stats.success_rate():.1f}%")


def run_analytics(args):
    """Show analytics."""
    from analytics import AnalyticsEngine
    from utils import setup_logger
    
    setup_logger("INFO")
    engine = AnalyticsEngine()
    
    if args.alerts:
        alerts = engine.get_price_alerts()
        if alerts:
            print("\n PRICE ALERTS")
            print("=" * 50)
            for alert in alerts:
                print(f"\n  {alert.product_name} ({alert.retailer})")
                print(f"   {alert.alert_message}")
        else:
            print("No active alerts.")
    else:
        all_analytics = engine.get_all_analytics()
        print(f"\n ANALYTICS ({len(all_analytics)} products)")
        print("=" * 70)
        for a in all_analytics:
            price_str = f"${a.current_price:.2f}" if a.current_price else "N/A"
            change = f"{a.pct_change_7d:+.1f}%" if a.pct_change_7d else "N/A"
            alert = "⚠️" if a.price_drop_alert else "  "
            print(f"{alert} {a.product_name[:35]:<35} | {a.retailer:<10} | {price_str:>10} | 7d: {change}")


def run_dashboard(args):
    """Launch Streamlit dashboard."""
    print("Starting Streamlit dashboard...")
    print("Access at: http://localhost:8501")
    subprocess.run([sys.executable, "-m", "streamlit", "run", "dashboard.py"])


def run_full_pipeline(args):
    """Run complete scrape + ETL pipeline."""
    from scraper import run_scraper as scraper_run
    from etl import ETLPipeline
    from utils import setup_logger
    
    setup_logger("INFO", "logs/pipeline.log")
    
    print("=" * 50)
    print("RUNNING FULL PIPELINE")
    print("=" * 50)
    
    # Step 1: Scrape
    print("\n[1/2] Scraping prices...")
    results = scraper_run(
        use_playwright=args.playwright,
        output_file="data/scrape_results.json"
    )
    successful = sum(1 for r in results if r.success)
    print(f"      Scraped: {successful}/{len(results)} successful")
    
    # Step 2: ETL
    print("\n[2/2] Running ETL...")
    pipeline = ETLPipeline()
    stats = pipeline.run(results)
    print(f"      Inserted: {stats.inserted_records} records")
    
    print("\n" + "=" * 50)
    print("PIPELINE COMPLETE")
    print("=" * 50)
    print(f"\nRun 'python main.py dashboard' to view results")


def init_sample_data(args):
    """Initialize database with sample data."""
    from etl import load_sample_data
    from utils import setup_logger
    
    setup_logger("INFO")
    
    print("Loading sample data...")
    stats = load_sample_data()
    
    print(f"\nSample data loaded:")
    print(f"  Records inserted: {stats.inserted_records}")
    print(f"\nRun 'python main.py dashboard' to view the dashboard")


def init_database(args):
    """Initialize the database schema."""
    from db import get_db
    from utils import setup_logger
    
    setup_logger("INFO")
    
    db = get_db()
    db.initialize()
    
    print("Database initialized successfully")
    print(f"Location: {db.config.db_path}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Price Tracker - Track product prices across retailers",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py init-sample       # Quick start with sample data
  python main.py dashboard         # Launch the dashboard
  
  python main.py scrape            # Run web scraper
  python main.py etl --input file  # Process scraped data
  python main.py full-pipeline     # Run scrape + ETL
  
  python main.py analytics         # Show all analytics
  python main.py analytics --alerts  # Show price alerts only
        """
    )
    
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    
    subparsers = parser.add_subparsers(dest="command", help="Command to run")
    
    # Scraper command
    scrape_parser = subparsers.add_parser("scrape", help="Run web scraper")
    scrape_parser.add_argument("--playwright", action="store_true", help="Use Playwright browser")
    scrape_parser.add_argument("--output", "-o", type=str, help="Output JSON file")
    scrape_parser.set_defaults(func=run_scraper)
    
    # ETL command
    etl_parser = subparsers.add_parser("etl", help="Run ETL pipeline")
    etl_parser.add_argument("--input", "-i", type=str, help="Input JSON file")
    etl_parser.add_argument("--sample", action="store_true", help="Load sample data")
    etl_parser.set_defaults(func=run_etl)
    
    # Analytics command
    analytics_parser = subparsers.add_parser("analytics", help="Show analytics")
    analytics_parser.add_argument("--alerts", action="store_true", help="Show alerts only")
    analytics_parser.set_defaults(func=run_analytics)
    
    # Dashboard command
    dashboard_parser = subparsers.add_parser("dashboard", help="Launch Streamlit dashboard")
    dashboard_parser.set_defaults(func=run_dashboard)
    
    # Full pipeline command
    pipeline_parser = subparsers.add_parser("full-pipeline", help="Run complete pipeline")
    pipeline_parser.add_argument("--playwright", action="store_true", help="Use Playwright browser")
    pipeline_parser.set_defaults(func=run_full_pipeline)
    
    # Init sample command
    sample_parser = subparsers.add_parser("init-sample", help="Initialize with sample data")
    sample_parser.set_defaults(func=init_sample_data)
    
    # Init database command
    init_parser = subparsers.add_parser("init-db", help="Initialize database")
    init_parser.set_defaults(func=init_database)
    
    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        return
    
    # Ensure directories exist
    setup_environment()
    
    # Run the command
    args.func(args)


if __name__ == "__main__":
    main()
