"""Allow `python -m crypto_vol_scanner` when repo root is on PYTHONPATH."""

from crypto_vol_scanner.main import main

if __name__ == "__main__":
    main()