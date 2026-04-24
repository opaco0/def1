# bot_analyzer.py
import json
import requests
import math
from datetime import datetime, timezone

# ============================================================
# NUOVO: Analisi del trend del delta trades
# ============================================================
def _analyze_trade_delta_trend(trade_delta_history: list) -> dict:
    """
    Analizza il trend del delta trades (pressione aggressiva) e restituisce
    uno score e una tendenza. Utilizza una finestra scorrevole ponderata.
    """
    if not trade_delta_history or len(trade_delta_history) < 5:
        return {
            "score": 0.5,  # Neutrale
            "trend": 0.0,  # Nessuna tendenza
            "current_delta": 0.0,
            "weighted_avg": 0.0,
            "momentum": 0.0
        }
    
    # Prendi gli ultimi N campioni rilevanti
    recent = trade_delta_history[-60:] if len(trade_delta_history) > 60 else list(trade_delta_history)
    
    timestamps = [x[0] for x in recent]
    deltas = [x[1] for x in recent]
    
    current_delta = deltas[-1]
    
    # Calcola media mobile ponderata (piu recente = piu peso)
    n = len(deltas)
    weights = [(i / max(n - 1, 1)) ** 1.5 for i in range(n)]  # Peso quadratico
    weight_sum = sum(weights)
    
    if weight_sum > 0:
        weighted_avg = sum(d * w for d, w in zip(deltas, weights)) / weight_sum
    else:
        weighted_avg = 0.0
    
    # Calcola il momentum: differenza tra ultimo valore e media ponderata
    momentum = current_delta - weighted_avg
    
    # Normalizza lo score in range 0.0 - 1.0 (0 = bear totale, 1 = bull totale)
    # Usa una sigmoide per evitare valori estremi
    raw_score = 0.5 + math.tanh(weighted_avg / 200.0) * 0.5
    
    # Il momentum influenza lo score: momentum positivo sposta verso bull
    trend_adjustment = math.tanh(momentum / 100.0) * 0.15
    final_score = max(0.05, min(0.95, raw_score + trend_adjustment))
    
    # Calcola tendenza direzionale (-1.0 a +1.0)
    if len(deltas) >= 10:
        first_half = sum(deltas[:len(deltas)//2]) / max(len(deltas)//2, 1)
        second_half = sum(deltas[len(deltas)//2:]) / max(len(deltas) - len(deltas)//2, 1)
        trend = math.tanh((second_half - first_half) / 150.0)
    else:
        trend = 0.0
    
    return {
        "score": final_score,
        "trend": trend,
        "current_delta": current_delta,
        "weighted_avg": weighted_avg,
        "momentum": momentum
    }


def _adjust_levels_with_trade_delta(target: float, support: float, current_price: float, 
                                     delta_analysis: dict) -> tuple:
    """
    Affina i livelli di target e support basandosi sul trend del delta trades.
    Se c'e forte pressione buyer nel delta trades, alza leggermente il target.
    Se c'e forte pressione seller, abbassa leggermente il support.
    """
    if not delta_analysis or target <= 0 or support <= 0 or current_price <= 0:
        return target, support
    
    import config
    
    momentum = delta_analysis.get("momentum", 0.0)
    trend = delta_analysis.get("trend", 0.0)
    
    # Calcola fattore di aggiustamento basato su momentum + trend
    combined_force = math.tanh((momentum * 0.6 + trend * 100.0) / 200.0)
    
    # Fattore di influenza dalla config
    influence = getattr(config, 'TRADE_DELTA_INFLUENCE_FACTOR', 0.3)
    
    dist_up = target - current_price
    dist_down = current_price - support
    
    if combined_force > 0:
        # Pressione buyer: alza il target, restringi lo stop
        target = target + dist_up * combined_force * influence
        support = support + dist_down * combined_force * influence * 0.5
    else:
        # Pressione seller: abbassa il support, allarga il target  
        support = support + dist_down * combined_force * influence
        target = target + dist_up * combined_force * influence * 0.5
    
    return round(target, 2), round(support, 2)


# ============================================================
# FUNZIONE PRINCIPALE RIVOLUZIONATA
# ============================================================
def get_live_probability(
    book_history: list, 
    trades: list, 
    current_price_futures: float = None, 
    calculate_levels: bool = True, 
    mode: str = "LAB", 
    strategy_range: float = 0.001,
    trade_delta_history: list = None  # NUOVO PARAMETRO
) -> dict:
    """
    Calcola la probabilita algoritmica basata sulla GRAVITA ISTANTANEA, 
    sull'EVOLUZIONE STORICA dell'Heatmap, sul MOMENTUM dei Trades
    e ora anche sulla PRESSIONE AGGRESSIVA DELTA TRADES.
    """
    if not book_history or not book_history[-1].get("bids"):
        return {"direction": "NEUTRALE", "prob": 50.0, "color": "#f59e0b"}

    current_book = book_history[-1]
    bids = current_book.get("bids", {})
    asks = current_book.get("asks", {})

    best_bid = max(bids.keys(), default=0)
    best_ask = min(asks.keys(), default=0)
    if best_bid == 0 or best_ask == 0: 
        return {"direction": "NEUTRALE", "prob": 50.0, "color": "#f59e0b"}
        
    # Usa il prezzo dei Futures se lo riceviamo dal grafico, altrimenti Order Book
    if current_price_futures is not None and current_price_futures > 0:
        current_price = current_price_futures
    else:
        current_price = (best_bid + best_ask) / 2.0

    def calc_gravity(b_dict, a_dict, price):
        b_grav, a_grav = 0.0, 0.0
        
        # Gestione differenziata LAB vs Strategia
        if mode == "LAB":
            range_limit = float('inf') # Analizza il 100% dell'Order Book
        else:
            range_limit = price * strategy_range # Applica il filtro BUY/SELL (es. 0.1%)
            
        for p, vol in b_dict.items():
            if 0 < (price - p) < range_limit: 
                b_grav += vol / ((price - p) ** 1.2)
        for p, vol in a_dict.items():
            if 0 < (p - price) < range_limit: 
                a_grav += vol / ((p - price) ** 1.2)
        return b_grav, a_grav

    # 1. GRAVITA ATTUALE 
    cur_b_grav, cur_a_grav = calc_gravity(bids, asks, current_price)
    tot_cur_grav = cur_b_grav + cur_a_grav
    ob_score = (cur_b_grav / tot_cur_grav) if tot_cur_grav > 0 else 0.5

    # 2. EVOLUZIONE HEATMAP 
    lookback_idx = max(0, len(book_history) - 180)
    past_book = book_history[lookback_idx]
    
    past_b_grav, past_a_grav = calc_gravity(past_book.get("bids", {}), past_book.get("asks", {}), current_price)

    bid_change = (cur_b_grav - past_b_grav) / past_b_grav if past_b_grav > 0 else 0
    ask_change = (cur_a_grav - past_a_grav) / past_a_grav if past_a_grav > 0 else 0

    evolution_delta = bid_change - ask_change
    heatmap_score = 0.5 + (math.tanh(evolution_delta * 2.0) * 0.5)

    # 3. MOMENTUM TRADES 
    if trades:
        buy_power = sum(t["q"] * 1.5 if t["q"] > 0.5 else t["q"] for t in trades if t["buy"])
        sell_power = sum(t["q"] * 1.5 if t["q"] > 0.5 else t["q"] for t in trades if not t["buy"])
        
        tot_power = buy_power + sell_power
        trade_score = (buy_power / tot_power) if tot_power > 0 else 0.5
    else:
        trade_score = 0.5

    # ============================================================
    # 4. NUOVO: TRADE DELTA SCORE (Pressione Aggressiva)
    # ============================================================
    delta_analysis = _analyze_trade_delta_trend(trade_delta_history or [])
    trade_delta_score = delta_analysis["score"]
    trade_delta_trend = delta_analysis["trend"]
    
    import config
    td_weight = getattr(config, 'TRADE_DELTA_WEIGHT', 0.20)
    
    # ============================================================
    # 5. PUNTEGGIO FINALE PONDERATO (con Trade Delta)
    # ============================================================
    # Ribilanciamo i pesi: il trade delta prende peso dal trade_score
    ob_w = 0.25
    hm_w = 0.35
    tr_w = max(0.0, 0.40 - td_weight)  # Il peso trades si riduce
    td_w = td_weight  # Il peso delta trades
    
    # Normalizza i pesi per sicurezza
    total_w = ob_w + hm_w + tr_w + td_w
    ob_w /= total_w
    hm_w /= total_w
    tr_w /= total_w
    td_w /= total_w
    
    final_score = (ob_score * ob_w) + (heatmap_score * hm_w) + (trade_score * tr_w) + (trade_delta_score * td_w)
    prob_percentage = final_score * 100

    # Inizializziamo a 0. Verranno calcolati solo se richiesto.
    actual_target = 0
    actual_support = 0
    actual_target2 = 0
    actual_support2 = 0
    
    # Eseguiamo il blocco pensante (scansione dizionari) SOLO se il pulsante e ON
    if calculate_levels:
        # 1. DEAD ZONE (Ignora il rumore finto attaccato allo spread)
        dead_zone = 170.0  
        
        # 2. ORIZZONTE VISIVO (Ridotto a 2.857% per prendere i target strutturali vicini)
        search_pct = 0.02
        limit_up = current_price * (1 + search_pct)
        limit_down = current_price * (1 - search_pct)
        
        valid_bids = {
            p: v for p, v in bids.items() 
            if limit_down < p < (current_price - dead_zone)
        }
        
        valid_asks = {
            p: v for p, v in asks.items() 
            if (current_price + dead_zone) < p < limit_up
        }

        # 3. RICERCA A CLUSTER (Sliding Window da 40$)
        def find_best_cluster_peak(order_dict, window=40.0):
            if not order_dict: return None
            levels = sorted(order_dict.keys())
            best_vol = 0
            best_peak_price = None
            for start_p in levels:
                end_p = start_p + window
                cluster_vol = sum(v for p, v in order_dict.items() if start_p <= p <= end_p)
                if cluster_vol > best_vol:
                    best_vol = cluster_vol
                    cluster_items = {p: v for p, v in order_dict.items() if start_p <= p <= end_p}
                    best_peak_price = max(cluster_items.items(), key=lambda x: x[1])[0]
            return best_peak_price

        ai_support_raw = find_best_cluster_peak(valid_bids)
        ai_target_raw = find_best_cluster_peak(valid_asks)
        
       # --- LOGICA DOPPIO TARGET (Bullish) ---
        if ai_target_raw:
            valid_asks_2 = {p: v for p, v in valid_asks.items() if p > ai_target_raw + 100}
            ai_target2_raw = find_best_cluster_peak(valid_asks_2)
            if ai_target2_raw:
                dist_t1 = ai_target_raw - current_price
                dist_t2 = ai_target2_raw - current_price
                # Se T1 è a meno della metà del tragitto verso T2, attiva T2
                if dist_t1 < (dist_t2 / 2.0):
                    actual_target2 = ai_target2_raw

        # --- NUOVA: LOGICA DOPPIO SUPPORTO (Bearish) ---
        actual_support2 = 0
        if ai_support_raw:
            # Cerca un secondo cluster più in basso del primo
            valid_bids_2 = {p: v for p, v in valid_bids.items() if p < ai_support_raw - 100}
            ai_support2_raw = find_best_cluster_peak(valid_bids_2)
            if ai_support2_raw:
                dist_s1 = current_price - ai_support_raw
                dist_s2 = current_price - ai_support2_raw
                # Se S1 è a meno della metà della distanza verso S2, attiva S2
                if dist_s1 < (dist_s2 / 2.0):
                    actual_support2 = ai_support2_raw
        # ----------------------------------

        # Fallback di sicurezza
        actual_support = ai_support_raw if ai_support_raw else current_price - (current_price * 0.005)
        actual_target = ai_target_raw if ai_target_raw else current_price + (current_price * 0.005)

        # Fallback di sicurezza
        actual_support = ai_support_raw if ai_support_raw else current_price - (current_price * 0.005)
        actual_target = ai_target_raw if ai_target_raw else current_price + (current_price * 0.005)

        # ============================================================
        # 4. NUOVO: Aggiusta livelli con Trade Delta
        # ============================================================
        actual_target, actual_support = _adjust_levels_with_trade_delta(
            actual_target, actual_support, current_price, delta_analysis
        )

        # 5. GESTIONE RISK/REWARD (Ultimo passaggio: blinda le proporzioni)
        dist_up = actual_target - current_price
        dist_down = current_price - actual_support
        
        if prob_percentage > 60:  # LONG Confermato
            if dist_down > (dist_up * 0.6):
                actual_support = current_price - (dist_up * 0.6)
                
        elif prob_percentage < 40:  # SHORT Confermato
            if dist_up > (dist_down * 0.6):
                actual_target = current_price + (dist_down * 0.6)
                
        else:  # Fase NEUTRALE (40% - 60%)
            # Nessun vantaggio direzionale: azzeriamo i livelli per pulire il grafico
            # ed evitare ingressi forzati.
            actual_target = 0
            actual_support = 0
            actual_support2 = 0
            actual_target2 = 0
        

    # --- ASSEGNAZIONE RISULTATI (Questo inverte i target in base alla direzione!) ---
    result = {
        "direction": "NEUTRALE",
        "prob": max(prob_percentage, 100 - prob_percentage),
        "color": "#f59e0b",
        "target": actual_target,
        "target2": actual_target2,
        "support": actual_support,
        # Nuovi campi informativi sul delta trades
        "trade_delta_score": trade_delta_score,
        "trade_delta_trend": trade_delta_trend,
        "trade_delta_current": delta_analysis.get("current_delta", 0.0),
        "trade_delta_weight_applied": td_w
    }
    
    if prob_percentage > 60:
        result["direction"] = "LONG"
        result["prob"] = prob_percentage
        result["color"] = "#22c55e"
        result["target"] = actual_target
        result["support"] = actual_support
        result["target2"] = actual_target2
    elif prob_percentage < 40:
        result["direction"] = "SHORT"
        result["prob"] = 100 - prob_percentage
        result["color"] = "#ef4444"
        result["target"] = actual_support
        result["support"] = actual_target
        result["target2"] = actual_support2
    return result


def generate_numerical_analysis(symbol, ob, trades, bot_calc):
    """Prepara i dati e i livelli calcolati per l'IA"""
    
    # Nuovo: includi informazioni sul trade delta
    td_score = bot_calc.get('trade_delta_score', 0.5)
    td_trend = bot_calc.get('trade_delta_trend', 0.0)
    td_current = bot_calc.get('trade_delta_current', 0.0)
    
    td_direction = "Buyer" if td_current > 0 else "Seller" if td_current < 0 else "Neutrale"
    
    return f"""
    Asset: {symbol}
    L'algoritmo ha tracciato sul grafico:
    - TARGET DI PREZZO: ${bot_calc.get('target', 0):.2f}
    - SUPPORTO CHIAVE: ${bot_calc.get('support', 0):.2f}
    Direzione algoritmica attuale: {bot_calc.get('direction', '')} con {bot_calc.get('prob', 0):.1f}% di probabilita.
    
    PRESSIONE AGGRESSIVA TRADES (Delta 7m):
    - Forza Relativa: {td_current:+.2f} BTC
    - Tendenza: {td_direction} (score: {td_score:.2f})
    - Trend direzionale: {td_trend:+.2f}
    
    Segnala il prezzo corrente e spiega all'utente PERCHE il prezzo potrebbe raggiungere quel Target, 
    usando la logica dell'Order Book, dei Trades, della Pressione Aggressiva e dello storico di heatmap e segnale.
    """


def get_ai_report(analysis_text, update_callback, prefs):
    url = "http://localhost:11434/api/generate"
    
    # Adattamento dinamico del Prompt in base alle preferenze
    stile_istruzione = ""
    if "Operativo" in prefs['style']:
        stile_istruzione = "Sii estremamente sintetico, spietato e drastico. Niente preamboli. Vai dritto alle zone di liquidazione e ai livelli da tradare."
        temp_val = 0.1
    else:
        stile_istruzione = "Sii dettagliato ed educativo. Spiega le dinamiche tra compratori e venditori e perche si stanno formando certe strutture."
        temp_val = 0.3
        
    orizzonte = prefs['horizon']

    system_prompt = f"""Sei un analista microstrutturale di criptovalute.
Il tuo Orizzonte Operativo per questa analisi e: {orizzonte}.
Stile di risposta: {stile_istruzione}

Analizza i dati forniti (grafici con Orderbook, Trades, Heatmap, Delta del book, Delta Trades) e fornisci una valutazione probabilistica chiara.
Usa questo formato tassativo:
- ANALISI FLUSSI: (Spiega il delta e la pressione dei trade. Rispetta l'orizzonte: se e scalping concentrati sugli ultimi scambi, se e swing guarda i grandi muri).
- PRESSIONE AGGRESSIVA: (Commenta la forza buyer/seller del Delta Trades a 7 minuti e come influenza i livelli).
- LIVELLI CHIAVE: (Target e Supporto con commento sui muri dell'Heatmap e aggiustamenti del Delta Trades).
- DELTA POWER: (Commento sulle variazioni di Pressione e AI).
- STRUTTURA: (Siamo contro o a favore del trend per l'orizzonte {orizzonte}?)
- CONCLUSIONE E SENTIMENT: (Azione consigliata e Sentiment)."""

    data = {
        "model": "gemma4:e4b",
        "prompt": f"{system_prompt}\n\nDati:\n{analysis_text}",
        "stream": True,
        "options": {
            "temperature": 0.3,
            "num_predict": 3000
        }
    }

    try:
        response = requests.post(url, json=data, stream=True)
        response.raise_for_status()
        
        for line in response.iter_lines():
            if line:
                chunk = json.loads(line)
                if "response" in chunk:
                    update_callback(chunk["response"])
    except Exception as e:
        update_callback(f"\nErrore di connessione a Ollama: {e}")
