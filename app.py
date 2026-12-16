import streamlit as st
import pandas as pd
import yfinance as yf
import requests
import io
import time
from datetime import datetime

st.set_page_config(page_title="NSE Volume Scanner", layout="wide")
st.title("📈 NSE Cash Segment (EQ) Volume Scanner")

if st.button("🚀 स्कैन शुरू करें (Run Scanner)"):
    status_text = st.empty()
    status_text.info("NSE के सभी Cash Segment (EQ) स्टॉक्स की लिस्ट लोड हो रही है...")

    session = requests.Session()
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Referer': 'https://nseindia.com'
    }

    symbols = []
    try:
        session.get("https://nseindia.com", headers=headers, timeout=10)
        time.sleep(1)
        url = "https://nseindia.com"
        response = session.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        nse_df = pd.read_csv(io.StringIO(response.text))
        nse_df.columns = nse_df.columns.str.strip()
        symbols = nse_df[nse_df['SERIES'] == 'EQ']['SYMBOL'].dropna().unique().tolist()
    except Exception:
        try:
            backup_url = "https://niftyindices.com"
            resp = requests.get(backup_url, headers=headers, timeout=15)
            nse_df = pd.read_csv(io.StringIO(resp.text))
            nse_df.columns = nse_df.columns.str.strip()
            symbols = nse_df['Symbol'].dropna().unique().tolist()
        except Exception as e2:
            st.error(f"लिस्ट डाउनलोड करने में समस्या आई: {e2}")
            st.stop()

    status_text.info(f"कुल {len(symbols)} NSE स्टॉक्स मिले। स्कैन शुरू हो रहा है...")
    progress_bar = st.progress(0)

    results = []
    batch_size = 500
    total_batches = (len(symbols) // batch_size) + 1

    for idx_b, i in enumerate(range(0, len(symbols), batch_size)):
        batch_symbols = symbols[i:i + batch_size]
        batch_tickers = [f"{sym}.NS" for sym in batch_symbols]
        status_text.info(f"बैच {idx_b + 1}/{total_batches} स्कैन हो रहा है...")
        
        try:
            data = yf.download(batch_tickers, period="3mo", interval="1d", group_by="ticker", threads=True, progress=False)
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

                df['Vol_SMA_50'] = df['Volume'].rolling(window=50).mean()
                today = df.iloc[-1]
                yesterday = df.iloc[-2]

                daily_close = float(today['Close'])
                daily_volume = float(today['Volume'])
                vol_sma_50 = float(today['Vol_SMA_50'])
                pct_change = ((daily_close - float(yesterday['Close'])) / float(yesterday['Close'])) * 100

                if (daily_volume > (vol_sma_50 * 3) and 
                    daily_close > 30 and 
                    pct_change >= 6.5 and 
                    vol_sma_50 >= 25000 and 
                    daily_volume > 50000):
                    
                    tv_url = f"https://tradingview.com:{sym}"
                    results.append({
                        "Symbol": sym,
                        "Close Price": round(daily_close, 2),
                        "% Change": round(pct_change, 2),
                        "Daily Volume": int(daily_volume),
                        "50D Avg Volume": int(vol_sma_50),
                        "TradingView": tv_url
                    })
            except Exception:
                continue
        progress_bar.progress(min((idx_b + 1) / total_batches, 1.0))

    status_text.empty()
    if results:
        result_df = pd.DataFrame(results).sort_values(by="% Change", ascending=False).reset_index(drop=True)
        st.success(f"स्कैन पूरा हुआ! कुल {len(result_df)} स्टॉक्स मिले:")
        
        st.dataframe(
            result_df,
            column_config={"TradingView": st.column_config.LinkColumn("Chart Link")},
            use_container_width=True
        )

        output = io.BytesIO()
        display_df = result_df.drop(columns=["TradingView"])
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            display_df.to_excel(writer, index=False, sheet_name="Volume Scan")
            ws = writer.sheets["Volume Scan"]
            for idx, row in result_df.iterrows():
                cell = ws.cell(row=idx + 2, column=1)
                cell.hyperlink = row["TradingView"]
                cell.style = "Hyperlink"
            for col in ws.columns:
                max_len = max(len(str(cell.value or "")) for cell in col)
                ws.column_dimensions[col[0].column_letter].width = max_len + 4

        today_str = datetime.now().strftime("%Y-%m-%d_%H-%M")
        st.download_button(
            label="📥 Excel फाइल डाउनलोड करें",
            data=output.getvalue(),
            file_name=f"Ankur_Volume_Scan_{today_str}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    else:
        st.warning("आज इन शर्तों को पूरा करने वाला कोई स्टॉक नहीं मिला।")
