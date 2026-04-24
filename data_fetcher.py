import requests
import concurrent.futures
import threading
import json
import websocket
import config
import time

session = requests.Session()
executor = concurrent.futures.ThreadPoolExecutor(max_workers=5)

class MultiExchangeWSManager(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        # Struttura dati interna per i book e i buffer dei trades
        self.books = {
            "kraken_spot": {"bids": {}, "asks": {}},
            "bybit_futures": {"bids": {}, "asks": {}},
            "binance_futures": {"bids": {}, "asks": {}}
        }
        self.trades = {
            "kraken_spot": [],
            "bybit_futures": [],
            "binance_futures": []
        }
        self.lock = threading.Lock()

    def run(self):
        # Avvio dei thread dedicati per ogni connessione
        threading.Thread(target=self._kraken_loop, daemon=True).start()
        threading.Thread(target=self._bybit_loop, daemon=True).start()
        threading.Thread(target=self._binance_depth_loop, daemon=True).start()
        threading.Thread(target=self._binance_trades_loop, daemon=True).start()

    def _update_book(self, exchange, bids, asks, is_snapshot=False):
        with self.lock:
            if is_snapshot:
                self.books[exchange]["bids"] = {float(p): float(q) for p, q in bids}
                self.books[exchange]["asks"] = {float(p): float(q) for p, q in asks}
            else:
                for p, q in bids:
                    p_f, q_f = float(p), float(q)
                    if q_f == 0: self.books[exchange]["bids"].pop(p_f, None)
                    else: self.books[exchange]["bids"][p_f] = q_f
                for p, q in asks:
                    p_f, q_f = float(p), float(q)
                    if q_f == 0: self.books[exchange]["asks"].pop(p_f, None)
                    else: self.books[exchange]["asks"][p_f] = q_f

    def _kraken_loop(self):
        def on_open(ws):
            # Sottoscrizione a Book (L3/Full) e Trades
            ws.send(json.dumps({"method": "subscribe", "params": {"channel": "book", "symbol": ["BTC/USD"], "depth": 1000}}))
            ws.send(json.dumps({"method": "subscribe", "params": {"channel": "trade", "symbol": ["BTC/USD"]}}))
        
        def on_message(ws, message):
            data = json.loads(message)
            if "channel" in data:
                if data["channel"] == "book":
                    for item in data["data"]:
                        b = [(x["price"], x["qty"]) for x in item.get("bids", [])]
                        a = [(x["price"], x["qty"]) for x in item.get("asks", [])]
                        self._update_book("kraken_spot", b, a, is_snapshot=(data["type"]=="snapshot"))
                elif data["channel"] == "trade":
                    with self.lock:
                        for t in data["data"]:
                            self.trades["kraken_spot"].append({"p": t["price"], "q": t["qty"], "ts": t["timestamp"], "buy": t["side"]=="buy"})
        while True:
            try:
                ws = websocket.WebSocketApp(config.KRAKEN_WS_URL, on_open=on_open, on_message=on_message)
                ws.run_forever(ping_interval=30, ping_timeout=10)
            except:
                pass
            time.sleep(3) # Tenta di ricollegarsi dopo 3 secondi

    def _bybit_loop(self):
        def on_open(ws):
            # Sottoscrizione a 1000 livelli di profondita e Trades pubblici
            ws.send(json.dumps({"op": "subscribe", "args": ["orderbook.500.BTCUSDT", "publicTrade.BTCUSDT"]}))
        
        def on_message(ws, message):
            data = json.loads(message)
            if "topic" in data:
                if "orderbook.1000" in data["topic"]:
                    d = data["data"]
                    self._update_book("bybit_futures", d.get("b", []), d.get("a", []), is_snapshot=(data["type"]=="snapshot"))
                elif "publicTrade" in data["topic"]:
                    with self.lock:
                        for t in data["data"]:
                            self.trades["bybit_futures"].append({"p": t["p"], "q": t["v"], "ts": t["T"], "buy": t["S"].lower()=="buy"})
        
        while True:
            try:
                ws = websocket.WebSocketApp(config.BYBIT_WS_URL, on_open=on_open, on_message=on_message)
                ws.run_forever(ping_interval=30, ping_timeout=10)
            except:
                pass
            time.sleep(3)

    def _binance_depth_loop(self):
        # Flusso Delta profondo (Non cancella più i livelli lontani!)
        def on_message(ws, message):
            data = json.loads(message)
            # ATTENZIONE: is_snapshot=False è il segreto per accumulare i dati come Coinglass
            self._update_book("binance_futures", data.get("b", []), data.get("a", []), is_snapshot=False)
            
        while True:
            try:
                ws = websocket.WebSocketApp(config.BINANCE_WS_URL, on_message=on_message)
                ws.run_forever(ping_interval=30, ping_timeout=10)
            except:
                pass
            import time
            time.sleep(3)

    def _binance_trades_loop(self):
        def on_message(ws, message):
            data = json.loads(message)
            with self.lock:
                self.trades["binance_futures"].append({"p": data["p"], "q": data["q"], "ts": data["T"], "buy": not data["m"]})
                if len(self.trades["binance_futures"]) > 2000: self.trades["binance_futures"].pop(0)
        
        while True:
            try:
                ws = websocket.WebSocketApp(config.BINANCE_TRADES_URL, on_message=on_message)
                ws.run_forever(ping_interval=30, ping_timeout=10)
            except:
                pass
            time.sleep(3)

    def get_data(self, exchange):
        with self.lock:
            book = {"bids": list(self.books[exchange]["bids"].items()), "asks": list(self.books[exchange]["asks"].items())}
            trades_copy = list(self.trades[exchange])
            self.trades[exchange] = [] # Svuota il buffer dopo la lettura
            return book, trades_copy

# Avvio globale del gestore
ws_manager = MultiExchangeWSManager()
ws_manager.start()

def _get(url, params=None):
    try:
        r = session.get(url, params=params, timeout=3)
        return r.json() if r.status_code == 200 else None
    except: return None

def fetch_exchange_data(item):
    ex, market_type = item
    source_id = f"{ex}_{market_type}"
    
    if source_id in ws_manager.books:
        book, trades = ws_manager.get_data(source_id)
        return source_id, book, trades

    # REST Fallback per OKX o altri
    book, trades = {}, []
    try:
        if ex == "okx":
            inst = "BTC-USDT-SWAP" if market_type == "futures" else "BTC-USDT"
            book = _get(f"{config.OKX_BASE}/books", {"instId": inst, "sz": 400})
            trades = _get(f"{config.OKX_BASE}/trades", {"instId": inst})
    except: pass
    return source_id, book, trades

def fetch_all():
    candles = _get(f"{config.BINANCE_FUTURES_BASE}/klines", {
        "symbol": "BTCUSDT", "interval": config.TIMEFRAME, "limit": config.CANDLE_LIMIT
    })
    
    targets = [("binance", "futures"), ("bybit", "futures"), ("kraken", "spot"), ("okx", "futures")]
    results = list(executor.map(fetch_exchange_data, targets))
    
    aggregated = []
    for sid, book, trades in results:
        if book or trades:
            aggregated.append({"source": sid, "book": book, "trades": trades})
    
    return {"candles": candles or [], "aggregated": aggregated}
