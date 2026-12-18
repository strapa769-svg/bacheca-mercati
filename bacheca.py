import os
import json
import math
import datetime as dt
import urllib.request
import csv
import io

import pytz
import pandas as pd
import yfinance as yf

# ==========================================
# CONFIGURAZIONE
# ==========================================
OUTPUT_HTML = "docs/bacheca.html"
WEEKLY_FILE = "data/weekly_snapshot.json"
STALE_DAYS_THRESHOLD = 4  # Evidenzia se l'ultimo dato ha più di N giorni di calendario

INDICI = [
    ("S&P 500", "^GSPC", "Yahoo Finance"),
    ("Nasdaq 100", "^NDX", "Yahoo Finance"),
    ("Dow Jones", "^DJI", "Yahoo Finance"),
    ("Russell 2000", "^RUT", "Yahoo Finance"),
    ("SOXX (Semiconduttori)", "SOXX", "Yahoo Finance"),
    ("FTSE MIB", "FTSEMIB.MI", "Yahoo Finance"),
    ("DAX", "^GDAXI", "Yahoo Finance"),
    ("Euro Stoxx 50", "^STOXX50E", "Yahoo Finance"),
    ("VIX", "^VIX", "Yahoo Finance"),
]

VALUTE_E_TASSI_YF = [
    ("DXY (Dollar Index)", "DX-Y.NYB", "Yahoo Finance"),
    ("EUR/USD", "EURUSD=X", "Yahoo Finance"),
    ("USD/JPY", "USDJPY=X", "Yahoo Finance"),
    ("Treasury 10Y (%)", "^TNX", "Yahoo Finance"),
    ("Treasury 30Y (%)", "^TYX", "Yahoo Finance"),
]

# Serie FRED pubbliche CSV (nessuna API key richiesta)
FRED_SERIES = [
    ("Treasury 2Y (%)", "DGS2", "FRED"),
    ("Treasury 10Y (%)", "DGS10", "FRED"),
    ("Treasury 30Y (%)", "DGS30", "FRED"),
    ("Tasso Reale 10Y TIPS (%)", "DFII10", "FRED"),
    ("Bund 10Y (%)", "IRLTLT01DEM156N", "FRED (mensile)"),
    ("BTP 10Y (%)", "IRLTLT01ITM156N", "FRED (mensile)"),
]

COMMODITIES_CRYPTO = [
    ("Oro (Future)", "GC=F", "Yahoo Finance"),
    ("Argento (Future)", "SI=F", "Yahoo Finance"),
    ("Rame (Future)", "HG=F", "Yahoo Finance"),
    ("WTI Petrolio", "CL=F", "Yahoo Finance"),
    ("Brent Petrolio", "BZ=F", "Yahoo Finance"),
    ("Bitcoin (USD)", "BTC-USD", "Yahoo Finance"),
]

SETTORI = [
    ("Tecnologia", "XLK"),
    ("Finanziari", "XLF"),
    ("Salute", "XLV"),
    ("Consumi Discrez.", "XLY"),
    ("Consumi Base", "XLP"),
    ("Energia", "XLE"),
    ("Industria", "XLI"),
    ("Materiali", "XLB"),
    ("Utility", "XLU"),
    ("Immobiliare", "XLRE"),
    ("Comunicazione", "XLC"),
]

RAPPORTI_DEF = [
    ("S&P 500 / Oro", "^GSPC", "GC=F"),
    ("S&P 500 / Bitcoin", "^GSPC", "BTC-USD"),
    ("Oro / Argento", "GC=F", "SI=F"),
    ("XLY / XLP", "XLY", "XLP"),
    ("SMH / SOXX", "SMH", "SOXX"),
    ("RSP / SPY", "RSP", "SPY"),
    ("XLE / SPY", "XLE", "SPY"),
    ("SOXX / SPY", "SOXX", "SPY"),
    ("SMH / SPY", "SMH", "SPY"),
    ("XLF / XLU", "XLF", "XLU"),
    ("XLI / XLU", "XLI", "XLU"),
    ("XLK / XLU", "XLK", "XLU"),
]

# ==========================================
# UTILITY DI FORMATTAZIONE
# ==========================================
def fmt(val, dec=2):
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return "n.d."
    return f"{float(val):.{dec}f}"

def is_stale(date_str, today_date, max_days=STALE_DAYS_THRESHOLD):
    if not date_str or date_str == "n.d.":
        return True
    try:
        d = dt.date.fromisoformat(date_str)
        return (today_date - d).days > max_days
    except Exception:
        return True

def fetch_fred_csv(series_id):
    """Scarica una serie storica FRED in formato CSV pubblico con log diagnostico."""
    urls = [
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}",
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&vintage_date=9999-12-31",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "text/csv,text/plain,*/*",
                },
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            rows = []
            reader = csv.reader(io.StringIO(text))
            header = next(reader, None)
            if not header or len(header) < 2:
                print(f"[FRED WARN] {series_id}: intestazione CSV non valida da {url}")
                continue
            for r in reader:
                if len(r) >= 2 and r[0] not in ("", "observation_date", "DATE") and r[1] not in ("", "."):
                    try:
                        rows.append((r[0], float(r[1])))
                    except ValueError:
                        pass
            if not rows:
                print(f"[FRED WARN] {series_id}: nessuna riga numerica valida da {url}")
                continue
            s = pd.Series([v for _, v in rows], index=pd.to_datetime([d for d, _ in rows]))
            return s.sort_index()
        except Exception as e:
            print(f"[FRED ERR] {series_id} ({url}): {type(e).__name__}: {e}")
    return None

def compute_metrics(series, name, source, decimals=2):
    """Calcola metriche standard da una pandas Series di chiusure."""
    if series is None or series.dropna().empty:
        return {
            "name": name, "source": source, "date": "n.d.",
            "price": "n.d.", "prev_close": "n.d.", "prev_date": "n.d.",
            "d1": "n.d.", "d5": "n.d.", "d20": "n.d.",
            "dist50": "n.d.", "dist200": "n.d.", "dd": "n.d."
        }
    s = series.dropna().sort_index()
    last_val = float(s.iloc[-1])
    last_date = s.index[-1].strftime("%Y-%m-%d")

    prev_val = float(s.iloc[-2]) if len(s) >= 2 else None
    prev_date = s.index[-2].strftime("%Y-%m-%d") if len(s) >= 2 else "n.d."

    def pct(n):
        if len(s) > n and s.iloc[-(n + 1)] != 0:
            return ((last_val / float(s.iloc[-(n + 1)])) - 1.0) * 100.0
        return None

    sma50 = float(s.tail(50).mean()) if len(s) >= 50 else None
    sma200 = float(s.tail(200).mean()) if len(s) >= 200 else None
    dist50 = ((last_val / sma50) - 1.0) * 100.0 if sma50 else None
    dist200 = ((last_val / sma200) - 1.0) * 100.0 if sma200 else None

    max_1y = float(s.tail(252).max()) if len(s) >= 1 else None
    dd = ((last_val / max_1y) - 1.0) * 100.0 if max_1y else None

    return {
        "name": name,
        "source": source,
        "date": last_date,
        "price": fmt(last_val, decimals),
        "prev_close": fmt(prev_val, decimals),
        "prev_date": prev_date,
        "d1": fmt(pct(1), 2),
        "d5": fmt(pct(5), 2),
        "d20": fmt(pct(20), 2),
        "dist50": fmt(dist50, 2),
        "dist200": fmt(dist200, 2),
        "dd": fmt(dd, 2),
    }

def compute_ratio_metrics(s_num, s_den, name, source="Yahoo Finance", decimals=4):
    if s_num is None or s_den is None:
        return {"name": name, "source": source, "date": "n.d.", "price": "n.d.", "d1": "n.d.", "d5": "n.d.", "d20": "n.d."}
    df = pd.concat([s_num.rename("n"), s_den.rename("d")], axis=1).dropna()
    if df.empty:
        return {"name": name, "source": source, "date": "n.d.", "price": "n.d.", "d1": "n.d.", "d5": "n.d.", "d20": "n.d."}
    r = (df["n"] / df["d"]).dropna()
    return compute_metrics(r, name, source, decimals=decimals)

def download_yf_close(tickers):
    data = yf.download(tickers, period="2y", interval="1d", auto_adjust=False, progress=False)
    closes = {}
    if isinstance(data.columns, pd.MultiIndex):
        for t in tickers:
            try:
                s = data["Close"][t].dropna()
                closes[t] = s
            except Exception:
                closes[t] = None
    else:
        t = tickers[0]
        closes[t] = data["Close"].dropna() if "Close" in data else None
    return closes

# ==========================================
# MAIN
# ==========================================
def main():
    os.makedirs("docs", exist_ok=True)
    os.makedirs("data", exist_ok=True)

    now_utc = dt.datetime.now(dt.timezone.utc)
    now_it = now_utc.astimezone(pytz.timezone("Europe/Rome"))
    today_date = now_it.date()

    # Raccolta di tutti i ticker Yahoo Finance in un'unica chiamata
    all_yf_tickers = sorted(list(set(
        [t for _, t, _ in INDICI] +
        [t for _, t, _ in VALUTE_E_TASSI_YF] +
        [t for _, t, _ in COMMODITIES_CRYPTO] +
        [t for _, t in SETTORI] +
        [num for _, num, _ in RAPPORTI_DEF] +
        [den for _, _, den in RAPPORTI_DEF] +
        ["SPY", "RSP", "SMH"]
    )))
    yf_closes = download_yf_close(all_yf_tickers)

    # 1. INDICI
    indici_rows = [compute_metrics(yf_closes.get(t), name, src, 2) for name, t, src in INDICI]

    # 2. TASSI E VALUTE
    tassi_rows = [
        compute_metrics(yf_closes.get(t), name, src, 4 if "EUR/USD" in name else 2)
        for name, t, src in VALUTE_E_TASSI_YF
    ]

    fred_map = {}
    for name, sid, src in FRED_SERIES:
        s = fetch_fred_csv(sid)
        fred_map[sid] = s
        tassi_rows.append(compute_metrics(s, name, src, 2))

    # Pendenza 2-10 (DGS10 - DGS2)
    if fred_map.get("DGS10") is not None and fred_map.get("DGS2") is not None:
        df_sp = pd.concat([fred_map["DGS10"].rename("y10"), fred_map["DGS2"].rename("y2")], axis=1).dropna()
        s_210 = df_sp["y10"] - df_sp["y2"]
        tassi_rows.append(compute_metrics(s_210, "Pendenza 2-10 (punti %)", "FRED (DGS10-DGS2)", 2))
    else:
        tassi_rows.append(compute_metrics(None, "Pendenza 2-10 (punti %)", "FRED", 2))

    # Spread BTP-Bund 10Y (in punti base, da serie mensili FRED)
    if fred_map.get("IRLTLT01ITM156N") is not None and fred_map.get("IRLTLT01DEM156N") is not None:
        df_bb = pd.concat([fred_map["IRLTLT01ITM156N"].rename("btp"), fred_map["IRLTLT01DEM156N"].rename("bund")], axis=1).dropna()
        s_spread = (df_bb["btp"] - df_bb["bund"]) * 100.0
        tassi_rows.append(compute_metrics(s_spread, "Spread BTP-Bund 10Y (bps)", "FRED (mensile)", 1))
    else:
        tassi_rows.append(compute_metrics(None, "Spread BTP-Bund 10Y (bps)", "FRED", 1))

    # 3. MATERIE PRIME E CRYPTO
    comm_rows = [compute_metrics(yf_closes.get(t), name, src, 2) for name, t, src in COMMODITIES_CRYPTO]
    comm_rows.append(compute_ratio_metrics(yf_closes.get("GC=F"), yf_closes.get("SI=F"), "Rapporto Oro/Argento", "Yahoo Finance", 2))

    # 4. SETTORI + FORZA RELATIVA SU SPY (5 e 20 giorni)
    spy_s = yf_closes.get("SPY")
    settori_rows = []
    for name, ticker in SETTORI:
        s = yf_closes.get(ticker)
        m = compute_metrics(s, f"{name} ({ticker})", "Yahoo Finance", 2)
        rs = compute_ratio_metrics(s, spy_s, f"{ticker}/SPY", "Yahoo Finance", 4)
        m["rs5"] = rs["d5"]
        m["rs20"] = rs["d20"]
        settori_rows.append(m)

    # 5. RAPPORTI
    rapporti_rows = []
    for name, num, den in RAPPORTI_DEF:
        decimals = 4 if any(k in name for k in ("SPY", "XLP", "XLU", "SOXX")) else 2
        rapporti_rows.append(
            compute_ratio_metrics(yf_closes.get(num), yf_closes.get(den), name, "Yahoo Finance", decimals)
        )

    # 6. SALVATAGGIO CHIUSURA SETTIMANALE (ogni venerdì)
    weekly_data = {}
    if os.path.exists(WEEKLY_FILE):
        try:
            with open(WEEKLY_FILE, "r", encoding="utf-8") as f:
                weekly_data = json.load(f)
        except Exception:
            weekly_data = {}

    if now_it.weekday() == 4:  # 4 = Venerdì
        key = today_date.isoformat()
        weekly_data[key] = {
            "saved_utc": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
            "sp500": next((r["price"] for r in indici_rows if r["name"] == "S&P 500"), "n.d."),
            "nasdaq100": next((r["price"] for r in indici_rows if r["name"] == "Nasdaq 100"), "n.d."),
            "ftsemib": next((r["price"] for r in indici_rows if r["name"] == "FTSE MIB"), "n.d."),
            "oro": next((r["price"] for r in comm_rows if "Oro" in r["name"]), "n.d."),
            "btc": next((r["price"] for r in comm_rows if "Bitcoin" in r["name"]), "n.d."),
        }
        with open(WEEKLY_FILE, "w", encoding="utf-8") as f:
            json.dump(weekly_data, f, indent=2, ensure_ascii=False)

    last_weekly_key = sorted(weekly_data.keys())[-1] if weekly_data else None
    last_weekly = weekly_data[last_weekly_key] if last_weekly_key else None

    # Helper HTML
    def render_table(rows, include_rs=False):
        rs_hdr = "<th>RS vs SPY 5g (%)</th><th>RS vs SPY 20g (%)</th>" if include_rs else ""
        trs = []
        for r in rows:
            stale_cls = ' class="stale"' if is_stale(r["date"], today_date) else ""
            rs_cols = f"<td>{r.get('rs5','n.d.')}</td><td>{r.get('rs20','n.d.')}</td>" if include_rs else ""
            trs.append(f"""
            <tr{stale_cls}>
                <td class="left">{r['name']}</td>
                <td>{r['price']}</td>
                <td>{r['prev_close']}</td>
                <td>{r['prev_date']}</td>
                <td>{r['d1']}</td>
                <td>{r['d5']}</td>
                <td>{r['d20']}</td>
                <td>{r['dist50']}</td>
                <td>{r['dist200']}</td>
                <td>{r['dd']}</td>
                {rs_cols}
                <td>{r['date']}</td>
                <td class="left">{r['source']}</td>
            </tr>""")
        return f"""
        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th class="left">Strumento</th>
                    <th>Prezzo</th>
                    <th>Chius. Prec.</th>
                    <th>Data Prec.</th>
                    <th>1g (%)</th>
                    <th>5g (%)</th>
                    <th>20g (%)</th>
                    <th>Dist. SMA50 (%)</th>
                    <th>Dist. SMA200 (%)</th>
                    <th>Drawdown 1A (%)</th>
                    {rs_hdr}
                    <th>Ultimo Dato</th>
                    <th class="left">Fonte</th>
                </tr>
            </thead>
            <tbody>{''.join(trs)}</tbody>
        </table>
        </div>"""

    if last_weekly:
        weekly_html = f"""
        <div class="card">
            <strong>Ultima chiusura settimanale salvata ({last_weekly_key} - {last_weekly['saved_utc']}):</strong>
            S&amp;P 500: {last_weekly['sp500']} | Nasdaq 100: {last_weekly['nasdaq100']} | FTSE MIB: {last_weekly['ftsemib']} | Oro: {last_weekly['oro']} | BTC: {last_weekly['btc']}
        </div>"""
    else:
        weekly_html = '<div class="card">Nessuna chiusura settimanale salvata finora (il salvataggio automatico avviene ogni venerdì).</div>'

    html = f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Bacheca Mercati Personale</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 16px; background: #0f172a; color: #e2e8f0; }}
  h1, h2 {{ color: #f8fafc; margin-top: 24px; }}
  .meta {{ color: #94a3b8; font-size: 0.9rem; margin-bottom: 16px; }}
  .card {{ background: #1e293b; border: 1px solid #334155; padding: 12px; border-radius: 8px; margin-bottom: 16px; font-size: 0.9rem; }}
  .table-wrap {{ overflow-x: auto; border: 1px solid #334155; border-radius: 8px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; background: #1e293b; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #334155; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  th {{ background: #0f172a; color: #cbd5e1; position: sticky; top: 0; }}
  .left {{ text-align: left; }}
  tr.stale {{ background: #451a03; color: #fde68a; }}
  tr.stale td:first-child::after {{ content: " [DATO VECCHIO]"; font-size: 0.72rem; color: #fbbf24; }}
  .defs {{ background: #1e293b; border: 1px solid #334155; padding: 16px; border-radius: 8px; margin-top: 24px; font-size: 0.88rem; line-height: 1.5; }}
</style>
</head>
<body>
  <h1>Bacheca Mercati Personale</h1>
  <div class="meta">
    Aggiornamento (IT): <strong>{now_it.strftime('%Y-%m-%d %H:%M:%S %Z')}</strong> &nbsp;|&nbsp;
    UTC: <strong>{now_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}</strong> &nbsp;|&nbsp;
    Base calcolo: chiusura giornaliera disponibile al {today_date.isoformat()}
  </div>

  {weekly_html}

  <h2>Indici</h2>
  {render_table(indici_rows)}

  <h2>Tassi e Valute</h2>
  {render_table(tassi_rows)}

  <h2>Materie Prime e Crypto</h2>
  {render_table(comm_rows)}

  <h2>Settori (11 ETF SPDR — Forza Relativa su benchmark SPY)</h2>
  {render_table(settori_rows, include_rs=True)}

  <h2>Rapporti</h2>
  {render_table(rapporti_rows)}

  <div class="defs">
    <h2>Definizioni e Metodologia</h2>
    <ul>
      <li><strong>Base di calcolo di "ieri" (Chius. Prec.):</strong> penultima chiusura giornaliera valida disponibile nella serie della fonte alla data di esecuzione.</li>
      <li><strong>Finestra delle variazioni:</strong> 1g, 5g e 20g indicano la variazione percentuale rispetto a 1, 5 e 20 sedute/osservazioni precedenti (non giorni di calendario).</li>
      <li><strong>Media mobile a 50 e 200 giorni:</strong> media aritmetica semplice (SMA) calcolata sulle ultime 50 e 200 chiusure valide; la distanza indica <code>(Prezzo / SMA - 1) * 100</code>.</li>
      <li><strong>Drawdown 1A:</strong> distanza percentuale dal massimo delle ultime 252 sedute disponibili (<code>(Prezzo / Max252 - 1) * 100</code>).</li>
      <li><strong>Forza Relativa (RS vs SPY):</strong> variazione percentuale a 5 e 20 sedute del rapporto <code>Prezzo Settore / Prezzo SPY</code> (benchmark: <code>SPY</code>). Un valore positivo indica sovraperformance rispetto a SPY nella finestra dichiarata.</li>
      <li><strong>Formattazione numerica:</strong> punto decimale standard e nessun simbolo dentro le celle; dove un dato manca o la fonte non risponde compare <code>n.d.</code>.</li>
      <li><strong>Evidenziazione dati vecchi:</strong> le righe con data dell'ultimo dato più vecchia di {STALE_DAYS_THRESHOLD} giorni di calendario rispetto alla data odierna sono evidenziate in ambra con etichetta <code>[DATO VECCHIO]</code>. Le serie FRED di BTP/Bund 10Y sono pubblicate con cadenza mensile.</li>
    </ul>
  </div>
</body>
</html>
"""

    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Generata {OUTPUT_HTML} con successo.")

if __name__ == "__main__":
    main()
