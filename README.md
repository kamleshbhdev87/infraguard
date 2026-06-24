# InfraGuard 🛡️
### Predictive Unix Infrastructure Intelligence Agent

> AI-powered predictive monitoring for enterprise Linux/Unix servers.  
> Detects anomalies before they become incidents. Alerts via WhatsApp, Slack, and Email.  
> Built with LangGraph, scikit-learn, Streamlit, and Claude API.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  Layer 1: COLLECTOR                                         │
│  psutil (simulated) + SSH (real hosts) → metrics every 60s │
└─────────────────────┬───────────────────────────────────────┘
                      ↓
┌─────────────────────────────────────────────────────────────┐
│  Layer 2: ML ANOMALY DETECTION                              │
│  IsolationForest + Prophet (disk forecast) + KMeans         │
└─────────────────────┬───────────────────────────────────────┘
                      ↓ anomaly detected
┌─────────────────────────────────────────────────────────────┐
│  Layer 3: LANGGRAPH AI AGENT                                │
│  Classify → Investigate → Correlate → Recommend → Alert    │
└─────────────────────┬───────────────────────────────────────┘
                      ↓
┌─────────────────────────────────────────────────────────────┐
│  Layer 4: ALERTS + DASHBOARD                                │
│  WhatsApp (Twilio) + Slack + Email + Streamlit              │
└─────────────────────────────────────────────────────────────┘
```

## Project Structure

```
infraguard/
├── config/
│   ├── settings.py          # All credentials and config
│   └── servers.yaml         # Server inventory
├── collector/
│   ├── base.py              # Abstract collector interface
│   ├── simulated.py         # psutil-based simulated servers
│   └── ssh_collector.py     # Real SSH-based collection
├── ml/
│   ├── anomaly.py           # IsolationForest anomaly detection
│   ├── forecaster.py        # Prophet disk/CPU forecasting
│   └── baseline.py          # KMeans baseline profiling
├── agent/
│   ├── graph.py             # LangGraph agent definition
│   ├── nodes.py             # Agent nodes (classify, investigate, etc.)
│   └── prompts.py           # Claude prompt templates
├── alerts/
│   ├── whatsapp.py          # Twilio WhatsApp alerts
│   ├── slack.py             # Slack webhook alerts
│   └── email_alert.py       # SMTP email alerts
├── storage/
│   └── db.py                # SQLite metrics + alert history
├── dashboard/
│   └── app.py               # Streamlit dashboard
├── scripts/
│   └── scheduler.py         # APScheduler — runs every 60s
├── tests/
│   └── test_collector.py    # Basic tests
├── main.py                  # Entry point
├── requirements.txt
└── .env.example
```

## Quick Start

```bash
# 1. Clone and install
pip install -r requirements.txt

# 2. Configure credentials
cp .env.example .env
# Fill in your API keys in .env

# 3. Configure servers
# Edit config/servers.yaml

# 4. Run the scheduler (background metric collection + ML)
python main.py

# 5. Run the dashboard (separate terminal)
streamlit run dashboard/app.py
```

## Key Features

- **Predictive alerts** — ML detects anomalies before they become incidents
- **AI-powered diagnosis** — LangGraph agent investigates and explains root cause
- **Human-in-the-loop** — WhatsApp commands: `ack`, `investigate`, `snooze 30`
- **Multi-channel alerts** — WhatsApp + Slack + Email simultaneously
- **Simulated + real** — works with psutil locally or SSH to real Linux hosts
- **Disk forecasting** — predicts when disk will hit 90% based on trend

## WhatsApp Commands

| Command | Action |
|---------|--------|
| `ack <alert_id>` | Acknowledge alert |
| `investigate <alert_id>` | Trigger deep agent investigation |
| `snooze <alert_id> 30` | Snooze alert for 30 minutes |
| `status` | Get current health summary of all servers |
| `history` | Last 10 alerts |
