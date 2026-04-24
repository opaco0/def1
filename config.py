# config.py

WINDOW_TITLE = "BTC Multi-Exchange Aggregator Pro"
WINDOW_SIZE = "1600x900"
REFRESH_INTERVAL_SEC = 3.0

# Parametri Storico
MAX_TRADES_HISTORY = 500000
CANDLE_LIMIT = 250

HEATMAP_MAX_BTC = 4000.0  # Nuovo limite massimo richiesto
HEATMAP_ZONE_INTERVAL = 10.0  # Ampiezza in dollari di ciascuna ZONA (es. blocchi da 100$)

# Nuova scala di verdi (dal piu scuro al piu chiaro/bianco)
COLOR_LEVEL_1 = "#012201"   
COLOR_LEVEL_2 = "#023802" 
COLOR_LEVEL_3 = "#026202"  
COLOR_LEVEL_4 = "#2EAD0B"  
COLOR_LEVEL_5 = "#04EEA4"   
COLOR_LEVEL_6 = "#89FED9"
# UI Colors completi
COLOR_BG = "#0a0a0f"             
COLOR_BG_PANEL = "#111118"       
COLOR_BG_TOOLBAR = "#16161f"     
COLOR_BORDER = "#27273a"         
COLOR_FG = "#e8e8ed"             
COLOR_FG_DIM = "#6b7280"         
COLOR_FG_MUTED = "#4b5563"       
COLOR_CANDLE_UP = "#681683"      
COLOR_CANDLE_DOWN = "#ffa0ef"    
COLOR_TRADE_BUY = "#0d00ff"      
COLOR_TRADE_SELL = "#ff6200"     

FONT_FAMILY = "sans-serif"

# API Endpoints
BINANCE_BASE = "https://api4.binance.com/api/v3" 
# (puoi usare anche api1, api2 o api3 se l'api4 non dovesse andare)
BINANCE_FUTURES_BASE = "https://fapi.binance.com/fapi/v1"
COINBASE_BASE = "https://api.exchange.coinbase.com/products/BTC-USD"
KRAKEN_BASE = "https://api.kraken.com/0/public"
BYBIT_BASE = "https://api.bybit.com/v5/market"
OKX_BASE = "https://www.okx.com/api/v5/market"

# Per Binance usiamo aggTrade (scambi aggregati) per risparmiare banda senza perdere precisione
BINANCE_TRADES_URL = "wss://fstream.binance.com/ws/btcusdt@aggTrade"

PRICE_BUCKET_SIZE = 10.0  
TIMEFRAME = "1h"

# --- NUOVI PARAMETRI PER LE BOLLE (TRADES) ---
# Soglia minima di Delta (Buy - Sell) per visualizzare la bolla, in base al timeframe
MIN_DELTA_BTC = {
    "1m": 500.0,
    "5m": 1000.0,
    "15m": 3000.0,
    "1h": 6000.0,
    "4h": 12000.0,
    "1d": 24000.0
}

# Aumenta questo valore per creare "piu bolle" spezzettando i trade in lassi di tempo piu brevi
TRADE_CLUSTER_RESOLUTION = 60
# In config.py
CLUSTER_SIZE_FACTOR = 0.07 # Unico punto di controllo per la grandezza delle bolle

# --- STEP VISUALIZZAZIONE ORDER BOOK PER TIMEFRAME ---
# Per TF scalping mostra livelli ogni 50$, per TF piu alti ogni 10$ (fino a $50)
ORDERBOOK_STEP_BY_TF = {
    "1m": 100.0,
    "5m": 200.0,
    "15m": 300.0,
    "1h": 500.0,
    "4h": 1000.0,
    "1d": 4000.0,
}


KRAKEN_WS_URL = "wss://ws.kraken.com/v2"
BYBIT_WS_URL = "wss://stream.bybit.com/v5/public/linear"
BINANCE_WS_URL = "wss://fstream.binance.com/ws/btcusdt@depth@100ms"

# ============================================================
# NUOVI PARAMETRI PER HEATMAP STATICA
# ============================================================
# Quando attiva, l'heatmap viene catturata come snapshot e non si aggiorna piu
HEATMAP_STATIC_DEFAULT = False  # Stato iniziale: False = live, True = statica
HEATMAP_SNAPSHOT_DURATION_SEC = 300  # Durata default della finestra statica (5 min)
HEATMAP_FADE_ALPHA = 0.85  # Trasparenza dell'heatmap statica

# ============================================================
# NUOVI PARAMETRI PER SINCRONIZZAZIONE CLUSTER/LEGENDA
# ============================================================
# Fattore di scala minimo/massimo per i cluster in zoom
CLUSTER_SCALE_MIN = 0.6
CLUSTER_SCALE_MAX = 8.0
# Raggio di riferimento in dollari per la scala base (a questo range la scala e 1.0)
CLUSTER_ZOOM_REFERENCE_RANGE = 5000
# Frequenza di aggiornamento forzato in ms quando in zoom (smooth reactivity)
ZOOM_REDRAW_INTERVAL_MS = 100

# ============================================================
# NUOVI PARAMETRI PER BOT ANALYZER + DELTA TRADES
# ============================================================
# Peso del trade_delta_score nel calcolo finale (0.0 = disabilitato, 1.0 = massimo)
TRADE_DELTA_WEIGHT = 0.35
# Finestra in minuti per analizzare il trend del delta trades
TRADE_DELTA_TREND_WINDOW_MIN = 7
# Soglia per considerare il delta trades "significativo" (in BTC)
TRADE_DELTA_SIGNIFICANT_THRESHOLD = 50.0
# Fattore di moltiplicazione per l'influenza del delta trades su target/support
TRADE_DELTA_INFLUENCE_FACTOR = 0.3
