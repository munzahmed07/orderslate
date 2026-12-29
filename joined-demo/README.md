# Joined demo: OrderSlate → PortalPilot

```
shop messages ─▶ OrderSlate (extract, match, ask) ─▶ confirmed orders ─▶ CSV
CSV ─▶ PortalPilot (search, file, read back) ─▶ mock supplier portal ─▶ verified portal refs
```

Run (offline, no API key), from this folder, with [PortalPilot](https://github.com/munzahmed07/portalpilot) cloned next to this repository (or `PORTALPILOT_DIR` set to its path) and both projects' requirements installed:

```bash
PYTHON=python ./run.sh
```

What you should see: four messages, one of which ("parle g 4 peti") needs a question that a scripted shop owner answers; six CSV rows; six orders created in the portal with references SD-000001…6; then the same CSV filed again with every row reported `already_existed` and no new orders.

Recorded output from 29 Dec 2026 is in [sample-output.txt](sample-output.txt).
