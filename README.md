# Macro OS

Macro Trading System — Event-driven macro decision engine.

## Architecture

```
MCP → LLM Parser → Feature Builder → Regime → Score → Decision → Event Store → Feishu
```

### Core Principles

- **Fully stateless**: No runtime memory. All state derived from `EVENTS.log.jsonl`.
- **Event sourcing**: Append-only event store. Every output is an event.
- **Idempotent**: Duplicate events detected and rejected via sha256 `event_id`.
- **Config separated**: All thresholds in `config/thresholds.yaml`. No magic numbers.
- **LLM isolated**: LLM only parses MCP output into structured features. No decision-making.
- **Pure function core**: `regime.py` and `scoring.py` have zero IO or global state.
- **Orchestrator ≠ Strategy**: Orchestrator coordinates calls, contains zero business logic.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Dry run (no events written)
make dry-run

# Single pipeline cycle
make run-runtime

# Run tests
make test

# Validate event ledger
make validate
```

For a step-by-step operator guide covering both `runtime.main` and the `Global Sentinel` Pine webhook path, see [docs/USAGE.md](docs/USAGE.md).

## Configuration

Set environment variables with the `MACRO_OS_` prefix, or create a `.env` file:

```
MACRO_OS_FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/...
MACRO_OS_MCP_SCRIPT_PATH=/path/to/mcp-script.mjs
MACRO_OS_MCP_TIMEOUT_SECONDS=8
MACRO_OS_SCHEDULER_INTERVAL_MINUTES=15
```

## Project Structure

```
macro-os/
├── runtime/           # Entry points and orchestration
│   ├── main.py        # CLI entry point
│   ├── orchestrator.py # Pipeline coordinator (no business logic)
│   └── scheduler.py   # Interval-based scheduler
├── core/              # Pure business logic
│   ├── regime.py      # Regime classifier (pure function)
│   ├── scoring.py     # Risk scoring engine (pure function)
│   ├── features.py    # Feature transformation (no decisions)
│   └── schemas.py     # Pydantic models
├── adapters/          # External integrations
│   ├── tradingview.py # MCP client wrapper
│   ├── feishu.py      # Notification client
│   └── vault.py       # Idempotent event store
├── config/            # Separated configuration
│   ├── settings.py    # pydantic-settings loader
│   └── thresholds.yaml # All magic numbers
├── vault/             # Event store directory
│   ├── EVENTS.log.jsonl # Append-only event ledger
│   ├── OS.md          # System architecture
│   └── STATUS.md      # Current system state
├── scripts/           # Utility scripts
│   └── validate_ledger.py  # Ledger integrity checker
├── tests/             # Test suite
│   ├── test_regime.py
│   ├── test_scoring.py
│   └── test_idempotency.py
├── Makefile
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── muse/              # Isolated Muse snapshot, template, and dashboard builder
├── muse-dashboard/    # Static Muse app; the host serves index.html
└── README.md
```

## Subsystems: Top-Down Flow

Macro OS and Trinity OS together form one end-to-end, **top-down** investment
pipeline — they are independent packages that coexist in this repo and neither
overwrites the other:

- **Macro OS (top)** — macro / sector-rotation analysis. Derives the investable
  universe and risk budget from the macro regime state (`core/`, `runtime/`).
- **Trinity OS (bottom)** — individual-stock buy/sell analysis. Consumes
  candidate symbols and emits entry/exit decisions via the three-pillar model
  (MA state machine × structure × space-time). Lives under `trinity/`.

### Trinity OS entry points

```bash
# Trinity dry run (no ledger written)
python -m trinity --dry-run --symbol 000001 --bars 100
python -m trinity --dry-run --symbol 000001 --save-ledger data/ledger.json

# Validate Trinity config / ledger
python scripts/validate_trinity_macro_config.py
python scripts/validate_trinity_ledger.py

# Trinity tests
python -m pytest tests/test_trinity_runtime_main.py tests/test_trinity_replay.py tests/test_causal_wiring.py -v
```

> Note: Trinity's runtime entry was moved from the top-level `runtime/` into
> `trinity/main.py` so it would not collide with Macro OS's `runtime/main.py`.
> Macro OS keeps `python -m runtime.main`; Trinity uses `python -m trinity`.

## Muse dashboard

The published Muse page is the static folder `muse-dashboard/`. Rebuild it with `python3 muse/build_dashboard.py`, or run one daily update with `python3 muse/daily_update.py`. See [muse/README.md](muse/README.md). The daily snapshot writes `gold_oil_ratio_card` and `fed_net_liquidity_card` back into `muse/snapshot_latest.json`.

## Deployment

```bash
# Docker
docker-compose up -d

# Local dev mode
docker-compose --profile dev run dev
```

## License

Internal — Macro OS
