import streamlit as st
import yfinance as yf
import pandas as pd
import requests
from bs4 import BeautifulSoup
import urllib3
import plotly.graph_objects as go
from datetime import datetime, timedelta

# 1. 基礎設定
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
st.set_page_config(page_title="台股全能分析系統 - 多時段版", layout="wide")

if 'raw_results' not in st.session_state:
    st.session_state.raw_results = []

@st.cache_data(ttl=86400)
def get_taiwan_stock_info():
    stock_map = {}
    headers = {'User-Agent': 'Mozilla/5.0'}
    sources = [("上市", "https://isin.twse.com.tw/isin/C_public.jsp?strMode=2"),
               ("上櫃", "https://isin.twse.com.tw/isin/C_public.jsp?strMode=4")]
    for name, url in sources:
        try:
            res = requests.get(url, headers=headers, verify=False, timeout=10)
            res.encoding = 'big5'
            soup = BeautifulSoup(res.text, "lxml")
            table = soup.find("table", {"class": "h4"})
            if table:
                for row in table.find_all("tr")[2:]:
                    cols = row.find_all("td")
                    if len(cols) > 0:
                        raw_text = cols[0].text.split("\u3000")
                        if len(raw_text) == 2 and len(raw_text[0]) == 4:
                            symbol = f"{raw_text[0]}.TW" if name == "上市" else f"{raw_text[0]}.TWO"
                            stock_map[symbol] = raw_text[1]
        except: pass
    return stock_map

stock_info_map = get_taiwan_stock_info()
all_tickers = list(stock_info_map.keys())

# --- 2. 側邊欄 ---
with st.sidebar:
    st.header("⚙️ 掃描設定")
    scan_limit = st.number_input("掃描數量", 5, 2500, 100)
    st.divider()
    use_price_above = st.checkbox("股價 > 20週均線", value=True)
    use_ma_up = st.checkbox("20週均線 趨勢向上", value=True)
    vol_ratio = st.slider("成交量放大倍數", 1.0, 3.0, 1.2, 0.1)

st.title("📈 台股全能分析系統 (多區間切換)")

if st.button("🚀 開始掃描市場"):
    st.session_state.raw_results = []
    progress_bar = st.progress(0)
    status_msg = st.empty()
    selected_stocks = all_tickers[:scan_limit]
    for idx, ticker in enumerate(selected_stocks):
        name = stock_info_map.get(ticker, "未知")
        try:
            df = yf.download(ticker, period="2y", interval="1wk", progress=False)
            if df.empty or len(df) < 21: continue
            if isinstance(df.columns, pd.MultiIndex): df.columns = df.columns.get_level_values(0)
            df['MA20W'] = df['Close'].rolling(window=20).mean()
            df['VolAvg5W'] = df['Volume'].shift(1).rolling(window=5).mean()
            curr, prev = df.iloc[-1], df.iloc[-2]
            st.session_state.raw_results.append({
                "代號": ticker, "名稱": name,
                "收盤價": round(float(curr['Close']), 2),
                "20週均線": round(float(curr['MA20W']), 2),
                "週乖離%": round(((float(curr['Close']) - float(curr['MA20W'])) / float(curr['MA20W'])) * 100, 2),
                "成交量": int(curr['Volume']),
                "量增比": round(float(curr['Volume']) / float(df['VolAvg5W'].iloc[-1]), 2) if df['VolAvg5W'].iloc[-1] > 0 else 0,
                "趨勢向上": float(curr['MA20W']) > float(prev['MA20W'])
            })
        except: pass
        progress_bar.progress((idx + 1) / len(selected_stocks))
    status_msg.success("✅ 掃描完成！")

# --- 3. 數據展示區 ---
if st.session_state.raw_results:
    df_all = pd.DataFrame(st.session_state.raw_results)
    mask = pd.Series([True] * len(df_all))
    if use_price_above: mask &= (df_all["收盤價"] > df_all["20週均線"])
    if use_ma_up: mask &= (df_all["趨勢向上"] == True)
    mask &= (df_all["量增比"] >= vol_ratio)
    filtered_df = df_all[mask].copy()

    st.subheader("🔍 篩選清單 (點選下方項目連動圖表)")
    event = st.dataframe(filtered_df.drop(columns=["趨勢向上"]), use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row")

    if event.selection and len(event.selection.rows) > 0:
        target_stock = filtered_df.iloc[event.selection.rows[0]]
        tid, tname = target_stock['代號'], target_stock['名稱']
        
        st.divider()
        c1, c2 = st.columns([1, 2])
        
        with c1:
            st.header(f"🏢 {tname} ({tid})")
            t_obj = yf.Ticker(tid)
            info = t_obj.info
            
            # 基本面指標
            st.subheader("📊 基本面數據")
            fundamentals = {
                "項目": ["EPS (近四季)", "P/E 本益比", "ROE 報酬率", "股利/殖利率"],
                "數值": [
                    f"{info.get('trailingEps', 'N/A')} 元",
                    f"{info.get('trailingPE', 'N/A')} 倍",
                    f"{info.get('returnOnEquity', 0)*100:.2f} %" if info.get('returnOnEquity') else "N/A",
                    f"{info.get('dividendRate', 'N/A')} / {info.get('dividendYield', 0)*100:.2f} %"
                ]
            }
            st.table(pd.DataFrame(fundamentals))
            st.write("**📝 業務概況：**")
            st.info(info.get('longBusinessSummary', '尚無說明。')[:500] + "...")

        with c2:
            st.subheader("📈 互動 K 線圖表")
            # --- 區間與均線切換器 ---
            time_range = st.select_slider(
                "選擇顯示區間：",
                options=["5日", "1個月", "3個月", "半年", "1年", "3年"],
                value="半年"
            )
            
            # 對應 yfinance 的 period 參數
            range_map = {"5日":"5d", "1個月":"1mo", "3個月":"3mo", "半年":"6mo", "1年":"1y", "3年":"3y"}
            period = range_map[time_range]
            
            with st.spinner('圖表生成中...'):
                # 抓取日線資料
                h = yf.download(tid, period=period, interval="1d", progress=False)
                if isinstance(h.columns, pd.MultiIndex): h.columns = h.columns.get_level_values(0)
                
                fig = go.Figure()
                fig.add_trace(go.Candlestick(x=h.index, open=h['Open'], high=h['High'], low=h['Low'], close=h['Close'], name='日K'))
                
                # 根據區間顯示不同均線
                if time_range in ["5日", "1個月", "3個月"]:
                    h['MA5'] = h['Close'].rolling(window=5).mean()
                    h['MA10'] = h['Close'].rolling(window=10).mean()
                    h['MA20'] = h['Close'].rolling(window=20).mean()
                    fig.add_trace(go.Scatter(x=h.index, y=h['MA5'], line=dict(color='white', width=1), name='5日線'))
                    fig.add_trace(go.Scatter(x=h.index, y=h['MA10'], line=dict(color='yellow', width=1), name='10日線'))
                    fig.add_trace(go.Scatter(x=h.index, y=h['MA20'], line=dict(color='orange', width=1.5), name='月線(20日)'))
                else:
                    h['MA20'] = h['Close'].rolling(window=20).mean()
                    h['MA60'] = h['Close'].rolling(window=60).mean()
                    h['MA240'] = h['Close'].rolling(window=240).mean()
                    fig.add_trace(go.Scatter(x=h.index, y=h['MA20'], line=dict(color='orange', width=1), name='月線'))
                    fig.add_trace(go.Scatter(x=h.index, y=h['MA60'], line=dict(color='green', width=1.5), name='季線(60日)'))
                    fig.add_trace(go.Scatter(x=h.index, y=h['MA240'], line=dict(color='red', width=2), name='年線(240日)'))
                
                fig.update_layout(xaxis_rangeslider_visible=False, height=500, title=f"{tname} {time_range}趨勢圖")
                st.plotly_chart(fig, use_container_width=True)
                
                # 特別按鈕：切換到週線 20W 模式
                if st.toggle("顯示 20週均線 (長線保護模式)"):
                    hw = yf.download(tid, period="2y", interval="1wk", progress=False)
                    if isinstance(hw.columns, pd.MultiIndex): hw.columns = hw.columns.get_level_values(0)
                    hw['MA20W'] = hw['Close'].rolling(window=20).mean()
                    fig_w = go.Figure()
                    fig_w.add_trace(go.Candlestick(x=hw.index, open=hw['Open'], high=hw['High'], low=hw['Low'], close=hw['Close'], name='週K'))
                    fig_w.add_trace(go.Scatter(x=hw.index, y=hw['MA20W'], line=dict(color='cyan', width=2), name='20週線'))
                    fig_w.update_layout(xaxis_rangeslider_visible=False, height=400, title="週線級別大趨勢")
                    st.plotly_chart(fig_w, use_container_width=True)