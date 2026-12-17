---
title: Install and start
description: Start the bundled sample and run it from your AI client.
---

# Install and start

You need **Python 3.11+** and a running **Docker Engine with Compose v2**. In an empty directory, run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install decision-layer
decision-layer demo
```

The demo startup, server, and MCP messages default to Korean. To use English, start with `DL_LOCALE=en decision-layer demo` and set `DL_LOCALE=en` in the MCP client configuration. The Web console has its own language selector.

The demo downloads the Complete Journey source data, loads it into PostgreSQL, and starts Cube and the isolated Python worker. The terminal prints the local Web URL and MCP connection details. The initial startup prepares the tutorial and leaves the Run list empty.

## Run the campaign tutorial

Connect your Agent using the local MCP details and use the seeded campaign tutorial. Ask it to compare the later retailer receipts of households on and off the target list for **campaign 8**, adjusting for prior receipts and purchase frequency. Use the tutorial dates **January through June 2001**.

1. Python ranks campaign candidates. The Agent records the selected campaign and its reason.
2. A Skill checks the same campaign and records the Cube query.
3. Isolated Python runs OLS on the confirmed campaign.
4. A Skill links a summary to the recorded analysis evidence.

Open the returned Run in Web. Check the selected campaign, both handoffs, query evidence, **2,008 observations** and an adjusted association of about **+32.4658**. The comparison is observational. An optional matching exercise can show insufficient overlap.

## Save and try your own Method

Create a `SKILL.md` and a `method.py` containing `analyze(data)`. Ask your Agent to validate and save the reviewed source with `save_method`. Use the Method in a Recipe, save the Recipe, then ask the Agent to execute it. Read the Run evidence in Web. A Recipe compile checks the plan against metadata without running it.

Press `Ctrl+C` to stop. Run `decision-layer demo` in the same directory to restart with the existing data and records.

For the data source, see [Complete Journey](https://github.com/IDK2-HC/decision-layer/blob/main/examples/complete-journey/README.md).
