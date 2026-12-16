import streamlit as st
import pandas as pd
import yfinance as yf
import io
import os
from datetime import datetime
from urllib.parse import quote

st.set_page_config(page_title="NSE Volume Scanner", layout="wide")
st.title("📈 NSE Cash Segment (EQ) Volume Scanner")

# ---------------- स्कैनर चुनें + पैरामीटर ----------------
mode = st.radio(
    "स्कैनर चुनें",
    ["आज का Volume Spike", "Volume Spike के बाद Consolidation"],
    horizontal=True,
)

st.sidebar.header("⚙️ Spike की शर्तें")
vol_mult = st.sidebar.number_input("Volume > 50D Avg का कितने गुना", value=3.0, step=0.5)
min_pct = st.sidebar.number_input("न्यूनतम % Change (Spike दिन)", value=6.5, step=0.5)

if mode == "Volume Spike के बाद Consolidation":
    st.sidebar.header("📦 Consolidation की शर्तें")
    min_days, max_days = st.sidebar.slider(
        "Spike कितने ट्रेडिंग दिन पहले आया था", 1, 30, (2, 15)
    )
    max_range = st.sidebar.number_input(
        "Spike के बाद अधिकतम Range % (High-Low)", value=10.0, step=0.5
    )
    max_pullback = st.sidebar.number_input(
        "Spike Close से अधिकतम गिरावट % (Close आधार पर)", value=5.0, step=0.5
    )
    vol_dry = st.sidebar.number_input(
        "Spike के बाद औसत Volume, Spike Volume का अधिकतम (0.5 = 50%)",
        value=0.5, step=0.1,
    )


def check_spike_today(df, sym):
    df = df.copy()
    df['Vol_SMA_50'] = df['Volume'].rolling(window=50).mean()
    today = df.iloc[-1]
    yesterday = df.iloc[-2]

    daily_close = float(today['Close'])
    daily_volume = float(today['Volume'])
    vol_sma_50 = float(today['Vol_SMA_50'])
    pct_change = ((daily_close - float(yesterday['Close'])) / float(yesterday['Close'])) * 100

    if (daily_volume > (vol_sma_50 * vol_mult) and
            daily_close > 30 and
            pct_change >= min_pct and
            vol_sma_50 >= 25000 and
            daily_volume > 50000):
        return {
            "Symbol": sym,
            "Close Price": round(daily_close, 2),
            "% Change": round(pct_change, 2),
            "Daily Volume": int(daily_volume),
            "50D Avg Volume": int(vol_sma_50),
        }
    return None


def check_spike_consolidation(df, sym):
    df = df.copy()
    # Spike वाले दिन से पहले तक का 50D औसत वॉल्यूम
    df['Vol_SMA_50'] = df['Volume'].rolling(window=50).mean().shift(1)
    df['Pct'] = df['Close'].pct_change() * 100
    n = len(df)

    # सबसे हाल का valid spike ढूँढें (k = spike के बाद बीते दिन)
    for k in range(min_days, max_days + 1):
        s = n - 1 - k
        if s < 51:
            break
        row = df.iloc[s]
        sma = row['Vol_SMA_50']
        if pd.isna(sma):
            continue

        s_close = float(row['Close'])
        s_vol = float(row['Volume'])
        s_pct = float(row['Pct'])

        is_spike = (
            s_vol > sma * vol_mult and
            s_close > 30 and
            s_pct >= min_pct and
            sma >= 25000 and
            s_vol > 50000
        )
        if not is_spike:
            continue

        post = df.iloc[s + 1:]
        range_pct = (post['High'].max() - post['Low'].min()) / s_close * 100
        min_close_pct = (post['Close'].min() - s_close) / s_close * 100
        vol_ratio = float(post['Volume'].mean()) / s_vol

        if (range_pct <= max_range and
                min_close_pct >= -max_pullback and
                vol_ratio <= vol_dry):
            today_close = float(df.iloc[-1]['Close'])
            return {
                "Symbol": sym,
                "Close Price": round(today_close, 2),
                "Spike Date": df.index[s].strftime("%Y-%m-%d"),
                "Days Since Spike": k,
                "Spike % Change": round(s_pct, 2),
                "Spike Vol (x Avg)": round(s_vol / float(sma), 1),
                "Range % (Post-Spike)": round(range_pct, 2),
                "Post Vol / Spike Vol": round(vol_ratio, 2),
                "From Spike Close %": round((today_close - s_close) / s_close * 100, 2),
            }
    return None


if st.button("🚀 स्कैन शुरू करें (Run Scanner)"):
    status_text = st.empty()
    status_text.info("NSE के सभी Cash Segment (EQ) स्टॉक्स की लिस्ट लोड हो रही है...")

    symbols = []
    try:
        if os.path.exists("EQUITY_L.csv"):
            nse_df = pd.read_csv("EQUITY_L.csv")
            nse_df.columns = nse_df.columns.str.strip()
            symbols = nse_df[nse_df['SERIES'] == 'EQ']['SYMBOL'].dropna().unique().tolist()
        else:
            st.error("रिपॉजिटरी में EQUITY_L.csv फाइल नहीं मिली।")
            st.stop()
    except Exception as e:
        st.error(f"लिस्ट पढ़ने में समस्या आई: {e}")
        st.stop()

    status_text.info(f"कुल {len(symbols)} NSE स्टॉक्स मिले। स्कैन शुरू हो रहा है...")
    progress_bar = st.progress(0)

    results = []
    batch_size = 500
    total_batches = (len(symbols) // batch_size) + 1

    # Consolidation मोड में ज़्यादा हिस्ट्री चाहिए (50 SMA + lookback)
    period = "3mo" if mode == "आज का Volume Spike" else "6mo"

    for idx_b, i in enumerate(range(0, len(symbols), batch_size)):
        batch_symbols = symbols[i:i + batch_size]
        batch_tickers = [f"{sym}.NS" for sym in batch_symbols]
        status_text.info(f"बैच {idx_b + 1}/{total_batches} स्कैन हो रहा है...")

        try:
            data = yf.download(batch_tickers, period=period, interval="1d",
                               group_by="ticker", threads=True, progress=False)
        except Exception:
            continue

        for sym in batch_symbols:
            ticker = f"{sym}.NS"
            try:
                if ticker not in data or data[ticker].empty:
                    continue
                df = data[ticker].dropna()
                if len(df) < 51:
                    continue

                if mode == "आज का Volume Spike":
                    res = check_spike_today(df, sym)
                else:
                    res = check_spike_consolidation(df, sym)

                if res:
                    # & जैसे अक्षरों (M&M) के लिए सुरक्षित URL
                    res["TradingView"] = f"https://www.tradingview.com/chart/?symbol=NSE%3A{quote(sym, safe='')}"
                    results.append(res)
            except Exception:
                continue
        progress_bar.progress(min((idx_b + 1) / total_batches, 1.0))

    status_text.empty()
    if results:
        sort_col = "% Change" if mode == "आज का Volume Spike" else "Days Since Spike"
        ascending = (mode != "आज का Volume Spike")
        result_df = (pd.DataFrame(results)
                     .sort_values(by=sort_col, ascending=ascending)
                     .reset_index(drop=True))
        st.success(f"स्कैन पूरा हुआ! कुल {len(result_df)} स्टॉक्स मिले:")

        # ---- Symbol के नाम पर ही TradingView लिंक ----
        # URL के अंत में &name=<असली नाम> जोड़ा है ताकि टेबल में सही नाम (M&M भी) दिखे
        show_df = result_df.copy()
        show_df["Symbol"] = show_df.apply(
            lambda r: f"{r['TradingView']}&name={r['Symbol']}", axis=1
        )
        show_df = show_df.drop(columns=["TradingView"])

        st.dataframe(
            show_df,
            column_config={
                "Symbol": st.column_config.LinkColumn(
                    "Symbol",
                    display_text=r"&name=(.*)$"
                )
            },
            use_container_width=True
        )

        # ---- Excel डाउनलोड (Symbol पर लिंक) ----
        output = io.BytesIO()
        display_df = result_df.drop(columns=["TradingView"])
        sheet_name = "Volume Scan" if mode == "आज का Volume Spike" else "Spike Consolidation"
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            display_df.to_excel(writer, index=False, sheet_name=sheet_name)
            ws = writer.sheets[sheet_name]
            for idx, row in result_df.iterrows():
                cell = ws.cell(row=idx + 2, column=1)
                cell.hyperlink = row["TradingView"]
                cell.style = "Hyperlink"
            for col in ws.columns:
                max_len = max(len(str(cell.value or "")) for cell in col)
                ws.column_dimensions[col[0].column_letter].width = max_len + 4

        today_str = datetime.now().strftime("%Y-%m-%d_%H-%M")
        prefix = "Volume_Scan" if mode == "आज का Volume Spike" else "Spike_Consolidation"
        st.download_button(
            label="📥 Excel फाइल डाउनलोड करें",
            data=output.getvalue(),
            file_name=f"Ankur_{prefix}_{today_str}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    else:
        st.warning("इन शर्तों को पूरा करने वाला कोई स्टॉक नहीं मिला।")
