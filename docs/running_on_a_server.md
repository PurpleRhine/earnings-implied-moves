# Running the study

The pipeline needs Alpaca credentials, so it runs on your own machine or server, not in CI.

```bash
git clone https://github.com/PurpleRhine/earnings-strangle-study.git
cd earnings-strangle-study
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env        # fill in ALPACA_API_KEY, ALPACA_SECRET_KEY, ALPACA_PAPER=true, SEC_USER_AGENT
chmod 600 .env
.venv/bin/earnings-strangle events      # check the printed Tesla timings
.venv/bin/earnings-strangle backtest    # downloads are cached in data/raw; rerunning is fast
.venv/bin/earnings-strangle report      # tables in results/tables, figures in results/figures
```

`--refresh` downloads again instead of using the cache.

## Forward quote collector (optional)

Records the real indicative bid/ask of each stock's near-the-money straddle once a day, so that assumption A6
can later be replaced by observed spreads. Read-only: it never places orders.

`/etc/systemd/system/earnings-quotes.service`

```ini
[Unit]
Description=earnings-strangle-study quote collector

[Service]
Type=oneshot
WorkingDirectory=/opt/earnings-strangle-study
ExecStart=/opt/earnings-strangle-study/.venv/bin/earnings-strangle collect-quotes
```

`/etc/systemd/system/earnings-quotes.timer`

```ini
[Unit]
Description=Collect option quotes shortly before the US close

[Timer]
OnCalendar=Mon..Fri 15:40 America/New_York
Persistent=false

[Install]
WantedBy=timers.target
```

```bash
systemctl daemon-reload && systemctl enable --now earnings-quotes.timer
```
