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

OUTPUT_HTML = "docs/bacheca.html"
WEEKLY_FILE = "data/weekly_snapshot.json"
STALE_DAYS_DAILY = 4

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
    # Rapporti US500 (Forza Relativa) allineati al report HTML/email
    ("US500 / XAUUSD*10", "^GSPC", "GC=F", 10.0),
    ("US500 / BTCUSD*100", "^GSPC", "BTC-USD", 100.0),
    ("US500 / GOOG", "^GSPC", "GOOG", 1.0),
    ("US500 / NVDA", "^GSPC", "NVDA", 1.0),
    ("US500 / AMZN", "^GSPC", "AMZN", 1.0),
    ("US500 / MSFT", "^GSPC", "MSFT", 1.0),
    ("US500 / US100*100", "^GSPC", "^NDX", 100.0),
    # Altri rapporti chiave e settoriali
    ("Oro / Argento", "GC=F", "SI=F", 1.0),
    ("XLY / XLP", "XLY", "XLP", 1.0),
    ("SMH / SOXX", "SMH", "SOXX", 1.0),
    ("RSP / SPY", "RSP", "SPY", 1.0),
    ("XLE / SPY", "XLE", "SPY", 1.0),
    ("SOXX / SPY", "SOXX", "SPY", 1.0),
    ("SMH / SPY", "SMH", "SPY", 1.0),
    ("XLF / XLU", "XLF", "XLU", 1.0),
    ("XLI / XLU", "XLI", "XLU", 1.0),
    ("XLK / XLU", "XLK", "XLU", 1.0),
]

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
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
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
        next(reader, None)
        for r in reader:
            if len(r) >= 2 and r[0] not in ("", "observation_date", "DATE") and r[1] not in ("", "."):
                try:
                    rows.append((r[0], float(r[1])))
                except ValueError:
                    pass
        if not rows:
            return None
        s = pd.Series([v for _, v in rows], index=pd.to_datetime([d for d, _ in rows]))
        return s.sort_index()
    except Exception as e:
        print(f"[FRED ERR] {series_id}: {type(e).__name__}: {e}")
        return None

def download_yf_close(tickers, period="2y", interval="1d"):
    data = yf.download(tickers, period=period, interval=interval, auto_adjust=False, progress=False)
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

def last_trading_day_in_week(daily_series, week_start_date, is_crypto=False):
    if daily_series is None or daily_series.dropna().empty:
        return None
    s = daily_series.dropna().sort_index()
    max_offset = 6 if is_crypto else 4
    week_end = week_start_date + dt.timedelta(days=max_offset)
    sub = s[(s.index.date >= week_start_date) & (s.index.date <= week_end)]
    if not sub.empty:
        return sub.index[-1].date()
    sub_any = s[s.index.date >= week_start_date]
    if not sub_any.empty:
        return sub_any.index[min(len(sub_any) - 1, max_offset)].date()
    return None

def weekly_stats(daily_series, wk_series, current_price, decimals=2, is_crypto=False):
    if wk_series is None or wk_series.dropna().empty:
        return {"wk_close": "n.d.", "wk_date": "n.d.", "w1": "n.d.", "curr_wk": "n.d."}
    w = wk_series.dropna().sort_index()
    if len(w) >= 3:
        wk_start = w.index[-2].date()
        last_closed = float(w.iloc[-2])
        prev_closed = float(w.iloc[-3])
        w1 = ((last_closed / prev_closed) - 1.0) * 100.0 if prev_closed != 0 else None
    elif len(w) >= 2:
        wk_start = w.index[-1].date()
        last_closed = float(w.iloc[-1])
        prev_closed = float(w.iloc[-2])
        w1 = ((last_closed / prev_closed) - 1.0) * 100.0 if prev_closed != 0 else None
    else:
        return {
            "wk_close": fmt(float(w.iloc[-1]), decimals),
            "wk_date": w.index[-1].strftime("%Y-%m-%d"),
            "w1": "n.d.",
            "curr_wk": "n.d.",
        }

    eff_date = last_trading_day_in_week(daily_series, wk_start, is_crypto=is_crypto)
    wk_date_str = eff_date.isoformat() if eff_date else wk_start.strftime("%Y-%m-%d")
    curr_wk = ((current_price / last_closed) - 1.0) * 100.0 if (current_price is not None and last_closed != 0) else None
    return {
        "wk_close": fmt(last_closed, decimals),
        "wk_date": wk_date_str,
        "w1": fmt(w1, 2),
        "curr_wk": fmt(curr_wk, 2),
    }

def compute_metrics(series, wk_series, name, source, decimals=2, dd_window=252, is_crypto=False):
    if series is None or series.dropna().empty:
        base = {
            "name": name, "source": source, "date": "n.d.",
            "price": "n.d.", "prev_close": "n.d.", "prev_date": "n.d.",
            "d1": "n.d.", "d5": "n.d.", "d20": "n.d.",
            "dist50": "n.d.", "dist200": "n.d.", "dd": "n.d.",
        }
        base.update(weekly_stats(None, None, None, decimals, is_crypto=is_crypto))
        return base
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
    max_w = float(s.tail(dd_window).max()) if len(s) >= 1 else None
    dd = ((last_val / max_w) - 1.0) * 100.0 if max_w else None

    out = {
        "name": name, "source": source, "date": last_date,
        "price": fmt(last_val, decimals), "prev_close": fmt(prev_val, decimals), "prev_date": prev_date,
        "d1": fmt(pct(1), 2), "d5": fmt(pct(5), 2), "d20": fmt(pct(20), 2),
        "dist50": fmt(dist50, 2), "dist200": fmt(dist200, 2), "dd": fmt(dd, 2),
    }
    out.update(weekly_stats(s, wk_series, last_val, decimals, is_crypto=is_crypto))
    return out

def compute_yield_metrics(series, name, source, decimals=2, scale_to_bps=100.0):
    if series is None or series.dropna().empty:
        return {
            "name": name, "source": source, "date": "n.d.",
            "val": "n.d.", "prev_val": "n.d.", "prev_date": "n.d.",
            "d1_pb": "n.d.", "d5_pb": "n.d.", "d20_pb": "n.d.",
        }
    s = series.dropna().sort_index()
    last_val = float(s.iloc[-1])
    last_date = s.index[-1].strftime("%Y-%m-%d")
    prev_val = float(s.iloc[-2]) if len(s) >= 2 else None
    prev_date = s.index[-2].strftime("%Y-%m-%d") if len(s) >= 2 else "n.d."

    def diff_pb(n):
        return (last_val - float(s.iloc[-(n + 1)])) * scale_to_bps if len(s) > n else None

    return {
        "name": name, "source": source, "date": last_date,
        "val": fmt(last_val, decimals), "prev_val": fmt(prev_val, decimals), "prev_date": prev_date,
        "d1_pb": fmt(diff_pb(1), 1), "d5_pb": fmt(diff_pb(5), 1), "d20_pb": fmt(diff_pb(20), 1),
    }

def compute_ratio_metrics(
    s_num, s_den, wk_num, wk_den, name,
    source="Yahoo Finance", decimals=4, dd_window=252,
    is_crypto=False, multiplier=1.0
):
    if s_num is None or s_den is None:
        return compute_metrics(None, None, name, source, decimals, dd_window, is_crypto=is_crypto)
    df = pd.concat([s_num.rename("n"), s_den.rename("d")], axis=1).dropna()
    if df.empty:
        return compute_metrics(None, None, name, source, decimals, dd_window, is_crypto=is_crypto)
    r = ((df["n"] / df["d"]) * multiplier).dropna()
    wk_r = None
    if wk_num is not None and wk_den is not None:
        df_w = pd.concat([wk_num.rename("n"), wk_den.rename("d")], axis=1).dropna()
        if not df_w.empty:
            wk_r = ((df_w["n"] / df_w["d"]) * multiplier).dropna()
    return compute_metrics(r, wk_r, name, source, decimals, dd_window, is_crypto=is_crypto)

def main():
    os.makedirs("docs", exist_ok=True)
    os.makedirs("data", exist_ok=True)

    now_utc = dt.datetime.now(dt.timezone.utc)
    now_it = now_utc.astimezone(pytz.timezone("Europe/Rome"))
    today_date = now_it.date()

    all_yf_tickers = sorted(list(set(
        [t for _, t, _, _ in INDICI] +
        [t for _, t, _, _, _ in VALUTE_YF] +
        [t for _, t, _, _, _ in COMMODITIES_CRYPTO] +
        [t for _, t in SETTORI] +
        [num for _, num, _, _ in RAPPORTI_DEF] +
        [den for _, _, den, _ in RAPPORTI_DEF] +
        ["^VIX", "^TNX", "^TYX", "SPY", "RSP", "SMH"]
    )))
    yf_closes = download_yf_close(all_yf_tickers, period="2y", interval="1d")
    yf_weekly = download_yf_close(all_yf_tickers, period="2y", interval="1wk")

    indici_rows = [
        compute_metrics(yf_closes.get(t), yf_weekly.get(t), name, src, 2, dd_w)
        for name, t, src, dd_w in INDICI
    ]
    vix_s = yf_closes.get("^VIX")
    vix_m = compute_metrics(vix_s, yf_weekly.get("^VIX"), "VIX", "Yahoo Finance", 2, 252)
    vix_val = float(vix_s.dropna().iloc[-1]) if vix_s is not None and not vix_s.dropna().empty else None
    vix_regime = (
        "n.d." if vix_val is None else
        ("Sotto 20 (calma)" if vix_val < 20 else ("20-30 (tensione)" if vix_val < 30 else "Sopra 30 (stress)"))
    )

    valute_rows = [
        compute_metrics(yf_closes.get(t), yf_weekly.get(t), name, src, dec, dd_w)
        for name, t, src, dec, dd_w in VALUTE_YF
    ]

    dgs2 = fetch_fred_csv("DGS2")
    dgs10 = fetch_fred_csv("DGS10")
    dfii10 = fetch_fred_csv("DFII10")

    tassi_daily_rows = [
        compute_yield_metrics(dgs2, "Treasury 2Y (%)", "FRED (DGS2)", 2, 100.0),
        compute_yield_metrics(yf_closes.get("^TNX"), "Treasury 10Y (%)", "Yahoo Finance (^TNX)", 2, 100.0),
        compute_yield_metrics(yf_closes.get("^TYX"), "Treasury 30Y (%)", "Yahoo Finance (^TYX)", 2, 100.0),
        compute_yield_metrics(dfii10, "Tasso Reale 10Y TIPS (%)", "FRED (DFII10)", 2, 100.0),
    ]
    if dgs10 is not None and dgs2 is not None:
        df_sp = pd.concat([dgs10.rename("y10"), dgs2.rename("y2")], axis=1).dropna()
        s_210 = df_sp["y10"] - df_sp["y2"]
        tassi_daily_rows.append(compute_yield_metrics(s_210, "Pendenza 2-10 (punti %)", "FRED (DGS10-DGS2 pari data)", 2, 100.0))
    else:
        tassi_daily_rows.append(compute_yield_metrics(None, "Pendenza 2-10 (punti %)", "FRED", 2, 100.0))

    comm_rows = [
        compute_metrics(yf_closes.get(t), yf_weekly.get(t), name, src, dec, dd_w, is_crypto=("BTC" in t))
        for name, t, src, dec, dd_w in COMMODITIES_CRYPTO
    ]

    spy_s, spy_w = yf_closes.get("SPY"), yf_weekly.get("SPY")
    settori_rows = []
    for name, ticker in SETTORI:
        s, w = yf_closes.get(ticker), yf_weekly.get(ticker)
        m = compute_metrics(s, w, f"{name} ({ticker})", "Yahoo Finance", 2, 252)
        rs = compute_ratio_metrics(s, spy_s, w, spy_w, f"{ticker}/SPY", "Yahoo Finance", 4, 252)
        m["rs5"] = rs["d5"]
        m["rs20"] = rs["d20"]
        settori_rows.append(m)

    rapporti_rows = []
    for name, num, den, mult in RAPPORTI_DEF:
        if name.startswith("US500 /"):
            decimals = 1
        elif any(k in name for k in ("SPY", "XLP", "XLU", "SOXX")):
            decimals = 4
        else:
            decimals = 2
        rapporti_rows.append(
            compute_ratio_metrics(
                yf_closes.get(num), yf_closes.get(den),
                yf_weekly.get(num), yf_weekly.get(den),
                name, "Yahoo Finance", decimals, 252,
                is_crypto=("BTC" in num or "BTC" in den),
                multiplier=mult,
            )
        )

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
    sp_wk = next((r for r in indici_rows if r["name"] == "S&P 500"), None)

    weekly_html = (
        f'<div class="card"><strong>Ultima chiusura settimanale salvata ({last_weekly_key} - {last_weekly["saved_utc"]}):</strong> '
        f'S&amp;P 500: {last_weekly["sp500"]} | Nasdaq 100: {last_weekly["nasdaq100"]} | FTSE MIB: {last_weekly["ftsemib"]} | Oro: {last_weekly["oro"]} | BTC: {last_weekly["btc"]}</div>'
        if last_weekly
        else f'<div class="card">Snapshot manuale venerdì (dopo 22:00 IT): <strong>n.d.</strong> — Chiusura settimanale consolidata (S&amp;P 500): <strong>{sp_wk["wk_close"] if sp_wk else "n.d."}</strong> al <strong>{sp_wk["wk_date"] if sp_wk else "n.d."}</strong> (1w: <strong>{sp_wk["w1"] if sp_wk else "n.d."}%</strong> | Sett. corrente: <strong>{sp_wk["curr_wk"] if sp_wk else "n.d."}%</strong>).</div>'
    )

    def render_price_table(rows, include_rs=False, dd_label="Drawdown 1A (%)"):
        rs_hdr = "<th>RS vs SPY 5g (%)</th><th>RS vs SPY 20g (%)</th>" if include_rs else ""
        trs = []
        for r in rows:
            stale_cls = ' class="stale"' if is_stale(r["date"], today_date, STALE_DAYS_DAILY) else ""
            rs_cols = f"<td>{r.get('rs5','n.d.')}</td><td>{r.get('rs20','n.d.')}</td>" if include_rs else ""
            trs.append(f"""
            <tr{stale_cls}>
                <td class="left">{r['name']}</td>
                <td>{r['price']}</td><td>{r['prev_close']}</td><td>{r['prev_date']}</td>
                <td>{r['d1']}</td><td>{r['d5']}</td><td>{r['d20']}</td>
                <td>{r['wk_close']}</td><td>{r['wk_date']}</td><td>{r['w1']}</td><td>{r['curr_wk']}</td>
                <td>{r['dist50']}</td><td>{r['dist200']}</td><td>{r['dd']}</td>
                {rs_cols}
                <td>{r['date']}</td><td class="left">{r['source']}</td>
            </tr>""")
        return f"""
        <div class="table-wrap"><table><thead><tr>
            <th class="left">Strumento</th><th>Prezzo</th><th>Chius. Prec.</th><th>Data Prec.</th>
            <th>1g (%)</th><th>5g (%)</th><th>20g (%)</th>
            <th>Chius. Sett.</th><th>Data Sett.</th><th>1w (%)</th><th>Sett. corrente (%)</th>
            <th>Dist. SMA50 (%)</th><th>Dist. SMA200 (%)</th><th>{dd_label}</th>
            {rs_hdr}<th>Ultimo Dato</th><th class="left">Fonte</th>
        </tr></thead><tbody>{''.join(trs)}</tbody></table></div>"""

    def render_yield_table(rows):
        trs = []
        for r in rows:
            stale_cls = ' class="stale"' if is_stale(r["date"], today_date, STALE_DAYS_DAILY) else ""
            trs.append(f"""<tr{stale_cls}><td class="left">{r['name']}</td><td>{r['val']}</td><td>{r['prev_val']}</td><td>{r['prev_date']}</td><td>{r['d1_pb']}</td><td>{r['d5_pb']}</td><td>{r['d20_pb']}</td><td>{r['date']}</td><td class="left">{r['source']}</td></tr>""")
        return f"""<div class="table-wrap"><table><thead><tr><th class="left">Strumento</th><th>Valore</th><th>Prec.</th><th>Data Prec.</th><th>1g (pb)</th><th>5g (pb)</th><th>20g (pb)</th><th>Ultimo Dato</th><th class="left">Fonte</th></tr></thead><tbody>{''.join(trs)}</tbody></table></div>"""

    vix_stale = ' class="stale"' if is_stale(vix_m["date"], today_date, STALE_DAYS_DAILY) else ""
    vix_table = f"""<div class="table-wrap" style="margin-top:12px;"><table><thead><tr><th class="left">Volatilità</th><th>Livello</th><th>Chius. Prec.</th><th>Data Prec.</th><th>1g (%)</th><th>5g (%)</th><th>20g (%)</th><th>1w (%)</th><th>Sett. corrente (%)</th><th class="left">Soglie 20 / 30</th><th>Ultimo Dato</th><th class="left">Fonte</th></tr></thead><tbody><tr{vix_stale}><td class="left">VIX</td><td>{vix_m['price']}</td><td>{vix_m['prev_close']}</td><td>{vix_m['prev_date']}</td><td>{vix_m['d1']}</td><td>{vix_m['d5']}</td><td>{vix_m['d20']}</td><td>{vix_m['w1']}</td><td>{vix_m['curr_wk']}</td><td class="left">{vix_regime}</td><td>{vix_m['date']}</td><td class="left">Yahoo Finance</td></tr></tbody></table></div>"""

    html = f"""<!DOCTYPE html><html lang="it"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>Bacheca Mercati Personale</title>
<style>
  body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:16px;background:#0f172a;color:#e2e8f0}}
  h1,h2{{color:#f8fafc;margin-top:24px}}.meta{{color:#94a3b8;font-size:0.9rem;margin-bottom:12px}}
  .controls{{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px}}
  button{{font:inherit;font-size:0.88rem;padding:6px 14px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;border-radius:6px;cursor:pointer}}
  button:hover{{background:#334155}}
  .card{{background:#1e293b;border:1px solid #334155;padding:12px;border-radius:8px;margin-bottom:16px;font-size:0.9rem}}
  .table-wrap{{overflow-x:auto;border:1px solid #334155;border-radius:8px}}
  table{{width:100%;border-collapse:collapse;font-size:0.85rem;background:#1e293b}}
  th,td{{padding:8px 10px;border-bottom:1px solid #334155;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}}
  th{{background:#0f172a;color:#cbd5e1;position:sticky;top:0}}.left{{text-align:left}}
  tr.stale{{background:#451a03;color:#fde68a}}tr.stale td:first-child::after{{content:" [DATO VECCHIO]";font-size:0.72rem;color:#fbbf24}}
  .defs{{background:#1e293b;border:1px solid #334155;padding:16px;border-radius:8px;margin-top:24px;font-size:0.88rem;line-height:1.5}}
</style></head><body>
  <h1>Bacheca Mercati Personale</h1>
  <div class="meta">Aggiornamento (IT): <strong>{now_it.strftime('%Y-%m-%d %H:%M:%S %Z')}</strong> | UTC: <strong>{now_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}</strong> | Date di riferimento: vedi colonna <strong>Ultimo Dato</strong> di ogni riga</div>
  <div class="controls">
    <button id="copiaTxt" type="button">Copia testo</button>
    <button id="salvaTxt" type="button">Salva .txt</button>
  </div>
  {weekly_html}
  <h2>Indici e Volatilità</h2>{render_price_table(indici_rows)}{vix_table}
  <h2>Valute</h2>{render_price_table(valute_rows, dd_label="Drawdown 1A (365g FX)")}
  <h2>Tassi USA Giornalieri (pb)</h2>{render_yield_table(tassi_daily_rows)}
  <h2>Materie Prime e Crypto</h2>{render_price_table(comm_rows, dd_label="Drawdown 1A (252/365g)")}
  <h2>Settori (11 ETF SPDR — Forza Relativa su SPY)</h2>{render_price_table(settori_rows, include_rs=True)}
  <h2>Rapporti</h2>{render_price_table(rapporti_rows)}
  <div class="defs"><h2>Definizioni e Metodologia</h2><ul>
    <li><strong>Chiusura settimanale e 1w:</strong> calcolati su candele settimanali (<code>1wk</code>) escludendo la settimana in corso; <em>Data Sett.</em> indica l'ultima seduta effettiva della settimana (venerdì per i mercati, domenica per Bitcoin).</li>
    <li><strong>Sett. corrente (%):</strong> variazione percentuale del prezzo attuale rispetto all'ultima chiusura settimanale consolidata.</li>
    <li><strong>Rapporti US500:</strong> includono i moltiplicatori (<code>*10</code> e <code>*100</code>) usati nel report email/HTML per confrontare S&amp;P 500 con oro, Bitcoin, Nasdaq 100 e big tech (GOOG, NVDA, AMZN, MSFT).</li>
    <li><strong>Tassi giornalieri:</strong> Treasury 2Y, TIPS 10Y e pendenza 2-10 da FRED (date allineate); Treasury 10Y e 30Y da Yahoo Finance (<code>^TNX</code>, <code>^TYX</code>); variazioni in punti base (pb).</li>
    <li><strong>Soglia dati vecchi:</strong> {STALE_DAYS_DAILY} giorni per le serie giornaliere.</li>
  </ul></div>
<script>
function generaTesto() {{
  const righe = [];
  const h1 = document.querySelector('h1');
  if (h1) righe.push(h1.innerText.trim());
  const meta = document.querySelector('.meta');
  if (meta) righe.push(meta.innerText.trim());
  const card = document.querySelector('.card');
  if (card) righe.push('', card.innerText.trim());

  document.querySelectorAll('body > h2').forEach(h2 => {{
    righe.push('', `[${{h2.innerText.trim()}}]`);
    let el = h2.nextElementSibling;
    while (el && el.tagName !== 'H2' && !el.classList.contains('defs')) {{
      const tbl = el.querySelector('table');
      if (tbl) {{
        const headers = [...tbl.querySelectorAll('thead th')].map(th => th.innerText.trim());
        if (headers.length) righe.push(headers.join(' | '));
        tbl.querySelectorAll('tbody tr').forEach(tr => {{
          const cols = [...tr.querySelectorAll('td')].map(td => td.innerText.trim());
          if (cols.length) righe.push(cols.join(' | '));
        }});
        righe.push('');
      }}
      el = el.nextElementSibling;
    }}
  }});
  return righe.join(String.fromCharCode(10));
}}

function nomeFileTxt() {{
  const d = new Date(), p = n => String(n).padStart(2, '0');
  return `bacheca-mercati-${{d.getFullYear()}}-${{p(d.getMonth() + 1)}}-${{p(d.getDate())}}_${{p(d.getHours())}}-${{p(d.getMinutes())}}.txt`;
}}

document.getElementById('copiaTxt').onclick = async (e) => {{
  const txt = generaTesto();
  if (!txt) return;
  const b = e.target;
  try {{
    await navigator.clipboard.writeText(txt);
  }} catch {{
    const ta = document.createElement('textarea');
    ta.value = txt;
    document.body.append(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
  }}
  b.textContent = 'Copiato!';
  setTimeout(() => b.textContent = 'Copia testo', 1800);
}};

document.getElementById('salvaTxt').onclick = (e) => {{
  const txt = generaTesto();
  if (!txt) return;
  const blob = new Blob([txt], {{ type: 'text/plain;charset=utf-8' }});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = nomeFileTxt();
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  const b = e.target;
  b.textContent = 'Salvato!';
  setTimeout(() => b.textContent = 'Salva .txt', 1800);
}};
</script>
</body></html>"""

    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Generata {OUTPUT_HTML} con successo.")

if __name__ == "__main__":
    main()
