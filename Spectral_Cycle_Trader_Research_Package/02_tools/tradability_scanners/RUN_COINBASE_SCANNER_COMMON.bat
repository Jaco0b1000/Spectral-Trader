@echo off
cd /d "%~dp0"
python cross_exchange_tradability_scanner.py --exchange coinbase --symbols common --sample-seconds 900 --interval 5 --top 20
pause
