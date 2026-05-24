@echo off
cd /d "%~dp0"
python cross_exchange_tradability_scanner.py --exchange kraken --symbols common --sample-seconds 900 --interval 5 --top 20
pause
