---
title: SENTRY API
emoji: 🛡️
colorFrom: gray
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Cross-bank mule network detection API on synthetic data
---

# SENTRY API (public demo)

FastAPI backend of **SENTRY**, a HACKDAY 2.0 prototype for problem FIN06: Cross-Bank Mule Network Detection.

- **All data is synthetic.** On every start the Space generates a fictional banking dataset and runs detection.
  Review decisions are kept only until the Space restarts.
- **Demo mode is on:** generated datasets are limited to 5,000 accounts and 60,000 transactions, with a 30-second
  pause between generations.
- There is no login. Do not enter real personal or financial information.

Source code, documentation and the dashboard: https://github.com/ayushk-spec/sentry-cross-bank-mule-detection

API documentation for this Space is at `/docs`.
