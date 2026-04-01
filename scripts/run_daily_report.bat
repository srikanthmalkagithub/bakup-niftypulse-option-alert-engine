@echo off
python scripts\daily_report.py --date %date:~10,4%-%date:~4,2%-%date:~7,2%
