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
STALE_DAYS_DAILY = 4      # Soglia per dati giornalieri
STALE_DAYS_MONTHLY = 75   # Soglia per serie mensili FRED (circa 2.5 mesi)

INDICI = [
    ("S&P 500", "^GSPC", "Yahoo Finance", 252),
    ("Nasdaq 100", "^NDX", "Yahoo Finance", 252),
    ("Dow Jones", "^DJI", "Yahoo Finance", 252),
    ("Russell 2000", "^RUT", "Yahoo Finance", 252),
    ("SOXX (Semiconduttori)", "SOXX", "Yahoo Finance", 252),
    ("FTSE MIB", "FTSEMIB.MI", "Yahoo Finance", 252),
    ("DAX", "^GDAXI", "Yahoo Finance", 252),
    ("Euro Stoxx 50", "^STOXX50E", "Yahoo Finance", 252),
]

VALUTE_YF = [
    ("DXY (Dollar Index)", "DX-Y.NYB", "Yahoo Finance", 2, 252),
    ("EUR/USD", "EURUSD=X", "Yahoo Finance", 4, 365),
    ("USD/JPY", "USDJPY=X", "Yahoo Finance", 2, 365),
]

COMMODITIES_CRYPTO = [
    ("Oro (Future)", "GC=F", "Yahoo Finance", 2, 252),
    ("Argento (Future)", "SI=F", "Yahoo Finance", 2, 252),
    ("Rame (Future)", "HG=F", "Yahoo Finance", 2, 252),
    ("WTI Petrolio", "CL=F", "Yahoo Finance", 2, 252),
    ("Brent Petrolio", "BZ=F", "Yahoo Finance", 2, 252),
    ("Bitcoin (USD)", "BTC-USD", "Yahoo Finance", 2, 365),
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
# UTILITY
# ==========================================
def fmt(val, dec=2):
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return "n.d."
    return f"{float(val):.{dec}f}"

def is_stale(date_str, today_date, max_days=STALE_DAYS_DAILY):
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

def compute_metrics(series, name, source, decimals=2, dd_window=252):
    """Metriche percentuali standard per prezzi, indici, valute, crypto e rapporti."""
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

    max_1y = float(s.tail(dd_window).max()) if len(s) >= 1 else None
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

def compute_yield_metrics(series, name, source, decimals=2, scale_to_bps=100.0):
    """Metriche in punti base (pb) per rendimenti e spread giornalieri."""
    if series is None or series.dropna().empty:
        return {
            "name": name, "source": source, "date": "n.d.",
            "val": "n.d.", "prev_val": "n.d.", "prev_date": "n.d.",
            "d1_pb": "n.d.", "d5_pb": "n.d.", "d20_pb": "n.d."
        }
    s = series.dropna().sort_index()
    last_val = float(s.iloc[-1])
    last_date = s.index[-1].strftime("%Y-%m-%d")
    prev_val = float(s.iloc[-2]) if len(s) >= 2 else None
    prev_date = s.index[-2].strftime("%Y-%m-%d") if len(s) >= 2 else "n.d."

    def diff_pb(n):
        if len(s) > n:
            return (last_val - float(s.iloc[-(n + 1)])) * scale_to_bps
        return None

    return {
        "name": name,
        "source": source,
        "date": last_date,
        "val": fmt(last_val, decimals),
        "prev_val": fmt(prev_val, decimals),
        "prev_date": prev_date,
        "d1_pb": fmt(diff_pb(1), 1),
        "d5_pb": fmt(diff_pb(5), 1),
        "d20_pb": fmt(diff_pb(20), 1),
    }

def compute_monthly_yield_metrics(series, name, source, decimals=2, scale_to_bps=100.0):
    """Metriche in punti base su serie mensili (1M, 3M, 12M)."""
    if series is None or series.dropna().empty:
        return {
            "name": name, "source": source, "date": "n.d.",
            "val": "n.d.", "prev_val": "n.d.", "prev_date": "n.d.",
            "m1_pb": "n.d.", "m3_pb": "n.d.", "m12_pb": "n.d."
        }
    s = series.dropna().sort_index()
    last_val = float(s.iloc[-1])
    last_date = s.index[-1].strftime("%Y-%m-%d")
    prev_val = float(s.iloc[-2]) if len(s) >= 2 else None
    prev_date = s.index[-2].strftime("%Y-%m-%d") if len(s) >= 2 else "n.d."

    def diff_pb(n):
        if len(s) > n:
            return (last_val - float(s.iloc[-(n + 1)])) * scale_to_bps
        return None

    return {
        "name": name,
        "source": source,
        "date": last_date,
        "val": fmt(last_val, decimals),
        "prev_val": fmt(prev_val, decimals),
        "prev_date": prev_date,
        "m1_pb": fmt(diff_pb(1), 1),
        "m3_pb": fmt(diff_pb(3), 1),
        "m12_pb": fmt(diff_pb(12), 1),
    }

def compute_ratio_metrics(s_num, s_den, name, source="Yahoo Finance", decimals=4, dd_window=252):
    if s_num is None or s_den is None:
        return compute_metrics(None, name, source, decimals, dd_window)
    df = pd.concat([s_num.rename("n"), s_den.rename("d")], axis=1).dropna()
    if df.empty:
        return compute_metrics(None, name, source, decimals, dd_window)
    r = (df["n"] / df["d"]).dropna()
    return compute_metrics(r, name, source, decimals=decimals, dd_window=dd_window)

def download_yf_close(tickers):
    data = yf.download(tickers, period="2y", interval="1d", auto_adjust=False, progress=False)
    closes = {}
    if isinstance(data.columns, pd.MultiIndex):
        for t in tickers:
            try:
                closes[t] = data["Close"][t].dropna()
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

    # Download Yahoo Finance
    all_yf_tickers = sorted(list(set(
        [t for _, t, _, _ in INDICI] +
        [t for _, t, _, _, _ in VALUTE_YF] +
        [t for _, t, _, _, _ in COMMODITIES_CRYPTO] +
        [t for _, t in SETTORI] +
        [num for _, num, _ in RAPPORTI_DEF] +
        [den for _, _, den in RAPPORTI_DEF] +
        ["^VIX", "^TNX", "^TYX", "SPY", "RSP", "SMH"]
    )))
    yf_closes = download_yf_close(all_yf_tickers)

    # 1. INDICI + VIX (separato concettualmente)
    indici_rows = [compute_metrics(yf_closes.get(t), name, src, 2, dd_w) for name, t, src, dd_w in INDICI]
    vix_s = yf_closes.get("^VIX")
    vix_m = compute_metrics(vix_s, "VIX", "Yahoo Finance", 2, 252)
    vix_val = float(vix_s.dropna().iloc[-1]) if vix_s is not None and not vix_s.dropna().empty else None
    if vix_val is None:
        vix_regime = "n.d."
    elif vix_val < 20:
        vix_regime = "Sotto 20 (calma)"
    elif vix_val < 30:
        vix_regime = "20-30 (tensione)"
    else:
        vix_regime = "Sopra 30 (stress)"

    # 2. VALUTE
    valute_rows = [compute_metrics(yf_closes.get(t), name, src, dec, dd_w) for name, t, src, dec, dd_w in VALUTE_YF]

    # 3. TASSI GIORNALIERI (in punti base, zero duplicati)
    dgs2 = fetch_fred_csv("DGS2")
    dgs10 = fetch_fred_csv("DGS10")
    dfii10 = fetch_fred_csv("DFII10")

    tassi_daily_rows = [
        compute_yield_metrics(dgs2, "Treasury 2Y (%)", "FRED (DGS2)", 2, 100.0),
        compute_yield_metrics(yf_closes.get("^TNX"), "Treasury 10Y (%)", "Yahoo Finance (^TNX)", 2, 100.0),
        compute_yield_metrics(yf_closes.get("^TYX"), "Treasury 30Y (%)", "Yahoo Finance (^TYX)", 2, 100.0),
        compute_yield_metrics(dfii10, "Tasso Reale 10Y TIPS (%)", "FRED (DFII10)", 2, 100.0),
    ]
    # Pendenza 2-10 calcolata rigorosamente su date uguali FRED (DGS10 - DGS2)
    if dgs10 is not None and dgs2 is not None:
        df_sp = pd.concat([dgs10.rename("y10"), dgs2.rename("y2")], axis=1).dropna()
        s_210 = df_sp["y10"] - df_sp["y2"]
        tassi_daily_rows.append(compute_yield_metrics(s_210, "Pendenza 2-10 (punti %)", "FRED (DGS10-DGS2 pari data)", 2, 100.0))
    else:
        tassi_daily_rows.append(compute_yield_metrics(None, "Pendenza 2-10 (punti %)", "FRED", 2, 100.0))

    # 4. DATI MENSILI (blocco separato con colonne 1M / 3M / 12M in pb e soglia 75 gg)
    bund_m = fetch_fred_csv("IRLTLT01DEM156N")
    btp_m = fetch_fred_csv("IRLTLT01ITM156N")
    monthly_rows = [
        compute_monthly_yield_metrics(bund_m, "Bund 10Y (%)", "FRED mensile", 2, 100.0),
        compute_monthly_yield_metrics(btp_m, "BTP 10Y (%)", "FRED mensile", 2, 100.0),
    ]
    if btp_m is not None and bund_m is not None:
        df_bb = pd.concat([btp_m.rename("btp"), bund_m.rename("bund")], axis=1).dropna()
        s_spread = (df_bb["btp"] - df_bb["bund"]) * 100.0  # già in bps
        monthly_rows.append(compute_monthly_yield_metrics(s_spread, "Spread BTP-Bund 10Y (bps)", "FRED mensile (pari data)", 1, 1.0))
    else:
        monthly_rows.append(compute_monthly_yield_metrics(None, "Spread BTP-Bund 10Y (bps)", "FRED mensile", 1, 1.0))

    # 5. MATERIE PRIME E CRYPTO (senza duplicare Oro/Argento)
    comm_rows = [compute_metrics(yf_closes.get(t), name, src, dec, dd_w) for name, t, src, dec, dd_w in COMMODITIES_CRYPTO]

    # 6. SETTORI + FORZA RELATIVA SU SPY
    spy_s = yf_closes.get("SPY")
    settori_rows = []
    for name, ticker in SETTORI:
        s = yf_closes.get(ticker)
        m = compute_metrics(s, f"{name} ({ticker})", "Yahoo Finance", 2, 252)
        rs = compute_ratio_metrics(s, spy_s, f"{ticker}/SPY", "Yahoo Finance", 4, 252)
        m["rs5"] = rs["d5"]
        m["rs20"] = rs["d20"]
        settori_rows.append(m)

    # 7. RAPPORTI (include Oro/Argento una volta sola)
    rapporti_rows = []
    for name, num, den in RAPPORTI_DEF:
        decimals = 4 if any(k in name for k in ("SPY", "XLP", "XLU", "SOXX")) else 2
        rapporti_rows.append(
            compute_ratio_metrics(yf_closes.get(num), yf_closes.get(den), name, "Yahoo Finance", decimals, 252)
        )

    # 8. SALVATAGGIO CHIUSURA SETTIMANALE (solo venerdì dopo le 22:00 IT)
    weekly_data = {}
    if os.path.exists(WEEKLY_FILE):
        try:
            with open(WEEKLY_FILE, "r", encoding="utf-8") as f:
                weekly_data = json.load(f)
        except Exception:
            weekly_data = {}

    if now_it.weekday() == 4 and now_it.hour >= 22:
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
    def render_price_table(rows, include_rs=False, dd_label="Drawdown 1A (%)"):
        rs_hdr = "<th>RS vs SPY 5g (%)</th><th>RS vs SPY 20g (%)</th>" if include_rs else ""
        trs = []
        for r in rows:
            stale_cls = ' class="stale"' if is_stale(r["date"], today_date, STALE_DAYS_DAILY) else ""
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
                    <th>{dd_label}</th>
                    {rs_hdr}
                    <th>Ultimo Dato</th>
                    <th class="left">Fonte</th>
                </tr>
            </thead>
            <tbody>{''.join(trs)}</tbody>
        </table>
        </div>"""

    def render_yield_table(rows):
        trs = []
        for r in rows:
            stale_cls = ' class="stale"' if is_stale(r["date"], today_date, STALE_DAYS_DAILY) else ""
            trs.append(f"""
            <tr{stale_cls}>
                <td class="left">{r['name']}</td>
                <td>{r['val']}</td>
                <td>{r['prev_val']}</td>
                <td>{r['prev_date']}</td>
                <td>{r['d1_pb']}</td>
                <td>{r['d5_pb']}</td>
                <td>{r['d20_pb']}</td>
                <td>{r['date']}</td>
                <td class="left">{r['source']}</td>
            </tr>""")
        return f"""
        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th class="left">Strumento</th>
                    <th>Valore</th>
                    <th>Prec.</th>
                    <th>Data Prec.</th>
                    <th>1g (pb)</th>
                    <th>5g (pb)</th>
                    <th>20g (pb)</th>
                    <th>Ultimo Dato</th>
                    <th class="left">Fonte</th>
                </tr>
            </thead>
            <tbody>{''.join(trs)}</tbody>
        </table>
        </div>"""

    def render_monthly_table(rows):
        trs = []
        for r in rows:
            stale_cls = ' class="stale"' if is_stale(r["date"], today_date, STALE_DAYS_MONTHLY) else ""
            trs.append(f"""
            <tr{stale_cls}>
                <td class="left">{r['name']}</td>
                <td>{r['val']}</td>
                <td>{r['prev_val']}</td>
                <td>{r['prev_date']}</td>
                <td>{r['m1_pb']}</td>
                <td>{r['m3_pb']}</td>
                <td>{r['m12_pb']}</td>
                <td>{r['date']}</td>
                <td class="left">{r['source']}</td>
            </tr>""")
        return f"""
        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th class="left">Strumento</th>
                    <th>Valore</th>
                    <th>Mese Prec.</th>
                    <th>Data Prec.</th>
                    <th>1M (pb)</th>
                    <th>3M (pb)</th>
                    <th>12M (pb)</th>
                    <th>Ultimo Dato</th>
                    <th class="left">Fonte</th>
                </tr>
            </thead>
            <tbody>{''.join(trs)}</tbody>
        </table>
        </div>"""

    vix_stale = ' class="stale"' if is_stale(vix_m["date"], today_date, STALE_DAYS_DAILY) else ""
    vix_table = f"""
    <div class="table-wrap" style="margin-top: 12px;">
    <table>
        <thead>
            <tr>
                <th class="left">Volatilità</th>
                <th>Livello</th>
                <th>Chius. Prec.</th>
                <th>Data Prec.</th>
                <th>1g (%)</th>
                <th>5g (%)</th>
                <th>20g (%)</th>
                <th class="left">Soglie 20 / 30</th>
                <th>Ultimo Dato</th>
                <th class="left">Fonte</th>
            </tr>
        </thead>
        <tbody>
            <tr{vix_stale}>
                <td class="left">VIX</td>
                <td>{vix_m['price']}</td>
                <td>{vix_m['prev_close']}</td>
                <td>{vix_m['prev_date']}</td>
                <td>{vix_m['d1']}</td>
                <td>{vix_m['d5']}</td>
                <td>{vix_m['d20']}</td>
                <td class="left">{vix_regime}</td>
                <td>{vix_m['date']}</td>
                <td class="left">Yahoo Finance</td>
            </tr>
        </tbody>
    </table>
    </div>"""

    if last_weekly:
        weekly_html = f"""
        <div class="card">
            <strong>Ultima chiusura settimanale salvata ({last_weekly_key} - {last_weekly['saved_utc']}):</strong>
            S&amp;P 500: {last_weekly['sp500']} | Nasdaq 100: {last_weekly['nasdaq100']} | FTSE MIB: {last_weekly['ftsemib']} | Oro: {last_weekly['oro']} | BTC: {last_weekly['btc']}
        </div>"""
    else:
        weekly_html = '<div class="card">Nessuna chiusura settimanale salvata finora (il salvataggio automatico avviene solo il venerdì dopo le 22:00 IT).</div>'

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
    Date di riferimento: vedi colonna <strong>Ultimo Dato</strong> di ogni riga (orari USA/EU/FX non sincronizzati)
  </div>

  {weekly_html}

  <h2>Indici e Volatilità</h2>
  {render_price_table(indici_rows)}
  {vix_table}

  <h2>Valute</h2>
  {render_price_table(valute_rows, dd_label="Drawdown 1A (365g FX)")}

  <h2>Tassi USA Giornalieri (variazioni in punti base)</h2>
  {render_yield_table(tassi_daily_rows)}

  <h2>Dati mensili (Bund, BTP e Spread — variazioni in pb)</h2>
  {render_monthly_table(monthly_rows)}

  <h2>Materie Prime e Crypto</h2>
  {render_price_table(comm_rows, dd_label="Drawdown 1A (252/365g)")}

  <h2>Settori (11 ETF SPDR — Forza Relativa su benchmark SPY)</h2>
  {render_price_table(settori_rows, include_rs=True)}

  <h2>Rapporti</h2>
  {render_price_table(rapporti_rows)}

  <div class="defs">
    <h2>Definizioni e Metodologia</h2>
    <ul>
      <li><strong>Date eterogenee:</strong> gli indici USA riflettono l'ultima chiusura di New York, mentre FTSE MIB, DAX, cambi e future possono riportare rilevazioni intraday del giorno successivo; fa fede la colonna <em>Ultimo Dato</em> di ogni singola riga.</li>
      <li><strong>Chiusura settimanale:</strong> viene registrata in <code>data/weekly_snapshot.json</code> solo quando lo script viene eseguito di venerdì dopo le 22:00 IT, per includere la chiusura effettiva della settimana USA.</li>
      <li><strong>Rendimenti e spread:</strong> espressi in punti base (pb) per le variazioni (1g, 5g, 20g sulle serie giornaliere; 1M, 3M, 12M sulle serie mensili). La pendenza 2-10 usa esclusivamente date uguali di FRED (<code>DGS10 - DGS2</code>); lo spread BTP-Bund mensile allinea le osservazioni pari data di FRED (media mensile, non dato di mercato spot).</li>
      <li><strong>Drawdown 1A e medie:</strong> 252 sedute per azioni/indici/materie prime; 365 osservazioni per Bitcoin e cambi (che non hanno calendario di sedute borsistiche). Le medie a 50 e 200 periodi sono medie aritmetiche semplici sulle chiusure disponibili.</li>
      <li><strong>EUR/USD su Yahoo Finance:</strong> la candela giornaliera FX segue il cambio data di Londra (00:00 GMT/BST), quindi il valore di chiusura può discostarsi da rilevazioni serali (es. 22:35 IT) di altri report.</li>
      <li><strong>Evidenziazione dati vecchi:</strong> soglia di {STALE_DAYS_DAILY} giorni per le serie giornaliere e di {STALE_DAYS_MONTHLY} giorni per la tabella <em>Dati mensili</em> (in cui Bund e BTP vengono pubblicati con ritardo fisiologico di circa 1 mese).</li>
      <li><strong>Forza Relativa (RS vs SPY):</strong> variazione percentuale a 5 e 20 sedute del rapporto <code>Prezzo Settore / Prezzo SPY</code> (benchmark: <code>SPY</code>).</li>
      <li><strong>Formattazione numerica:</strong> punto decimale standard e nessun simbolo dentro le celle; dove un dato manca compare <code>n.d.</code>.</li>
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
