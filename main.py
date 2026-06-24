"""
main.py
InfraGuard entry point.
Validates config, then starts the scheduler.

Usage:
  python main.py              # Start with simulated servers
  python main.py --validate   # Just validate config and exit
"""
import argparse
import logging
import sys

logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="InfraGuard — Predictive Unix Infrastructure AI Agent")
    parser.add_argument("--validate", action="store_true", help="Validate config and exit")
    args = parser.parse_args()

    # Basic logging before settings load
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    try:
        from config.settings import settings
        settings.validate()
        logger.info("✅ Configuration validated.")
    except EnvironmentError as e:
        logger.error(f"❌ Configuration error:\n{e}")
        sys.exit(1)

    if args.validate:
        logger.info("Validation complete. Exiting.")
        sys.exit(0)

    from scripts.scheduler import start
    start()


if __name__ == "__main__":
    main()
