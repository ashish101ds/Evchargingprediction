# BlindSpot AI

BlindSpot AI is an interactive, Python-backed dataset auditing dashboard for exploring data-quality risks and possible AI blind spots. It features a warm, muted light theme and a persistent dark-mode toggle. Upload a CSV to inspect missingness, duplicate rows, target imbalance, unusual numeric values, highly correlated features, possible leakage signals, group representation, and target-outcome gaps.

The findings are explainable screening signals, not proof of unfairness, a substitute for domain review, or a certification of model performance. The included credit-approval dataset is synthetic and intentionally illustrates potential gaps.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>, then choose **Load interactive demo** or upload your own CSV (up to 8 MB). Choose the column your model is intended to predict before starting an audit. The application uses the uploaded data in memory and does not save it to disk.

## Publish from GitHub

This application uses Flask for CSV analysis, so GitHub Pages cannot host the complete app by itself. The included [`render.yaml`](./render.yaml) configures Render to build and run the Python web service from this GitHub repository.

1. Push the project to the `main` branch on GitHub.
2. Sign in to [Render](https://render.com/) and choose **New → Blueprint**.
3. Connect `ashish101ds/Evchargingprediction` and confirm the `blindspot-ai` service.
4. Wait for the first deployment, then open the public `onrender.com` URL shown in the Render dashboard.

Future pushes to `main` trigger automatic deployments. The free service may take a little while to wake after inactivity.

## API

- `GET /api/health` — reports whether the Python API is online.
- `POST /api/inspect` — accepts a multipart `file` CSV and returns available columns plus a suggested target.
- `POST /api/analyze` — accepts a multipart `file` CSV and optional `target` column; returns an audit report as JSON.
- `GET /api/demo` — audits a reproducible synthetic dataset.

## Checks performed

- Per-column missing-value coverage and data profiles.
- Exact duplicate rows, near-unique identifier candidates, and possible target leakage based on column names.
- Classification target balance and low-support target classes.
- Numeric outliers using the 1.5× IQR rule and numeric feature pairs with absolute correlation of at least 0.95.
- Representation and positive-target rates for low-cardinality categories, plus quartile groups for numeric fields with sensitive-looking names (for example, age). Outcome gaps compare groups with at least 10 rows and are presented as review signals, not causal conclusions.

The health score is a transparent heuristic based on the number and severity of detected signals; it is not a trained model metric.

## Run tests

```bash
python -m unittest discover -s tests
```

## Train the existing EV charging model

The repository also retains its Random Forest training script. Provide a CSV with these columns:

`battery_capacity_kwh,current_charge_pct,target_charge_pct,charger_power_kw,temperature_c,battery_health_pct,charging_time_minutes`

```bash
python trainmodel.py/train.py data/charging_sessions.csv
```

It reports MAE, RMSE, and R², then saves the trained model to `models/charging_time.joblib`.
