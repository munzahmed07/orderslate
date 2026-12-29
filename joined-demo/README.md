# Joined demo: OrderSlate → PortalPilot

```
shop messages ─▶ OrderSlate (extract, match, ask) ─▶ confirmed orders ─▶ CSV
CSV ─▶ PortalPilot (search, file, read back) ─▶ mock supplier portal ─▶ verified portal refs
```

This folder lives in the orderslate repository. Clone [PortalPilot](https://github.com/munzahmed07/portalpilot) next to the orderslate checkout (so it is at `../../portalpilot` from here), or point `PORTALPILOT_DIR` at it.

Run (offline, no API key), from this folder, with both projects' requirements installed:

```bash
PYTHON=python ./run.sh
```

`run.sh` is a bash script. On Windows, run it from Git Bash or WSL, or run its three steps by hand: `python -m scripts.joined_demo_orders --out orders.csv` in the orderslate folder, then `python -m pilot.file_csv <path to orders.csv> --yes --local-portal --portal-db portal.db` twice in the portalpilot folder.

What you should see: four messages, one of which ("parle g 4 peti") needs a question that a scripted shop owner answers; six CSV rows; six orders created in the portal with references SD-000001…6; then the same CSV filed again with every row reported `already_existed` and no new orders.

Recorded output from 29 Dec 2026 is in [sample-output.txt](sample-output.txt).
