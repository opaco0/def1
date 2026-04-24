# chart_widget.py
from __future__ import annotations
import threading
from datetime import datetime, timezone
import math
import numpy as np
import matplotlib
matplotlib.use("TkAgg")

matplotlib.rcParams['font.family'] = 'sans-serif'
matplotlib.rcParams['font.sans-serif'] = ['DejaVu Sans', 'Arial', 'Helvetica']
matplotlib.rcParams['axes.unicode_minus'] = False

from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
import matplotlib.patches as mpatches
import matplotlib.ticker as mticker
import tkinter as tk
from tkinter import ttk

import config
import data_fetcher as fetcher
import data_processor as processor

# Scala colori per la Heatmap
CUSTOM_CMAP = LinearSegmentedColormap.from_list("btc_levels", [
    (0.0,  "#000000"),              
    (0.01, config.COLOR_LEVEL_1),   
    (0.06, config.COLOR_LEVEL_2),   
    (0.16, config.COLOR_LEVEL_3),   
    (0.31, config.COLOR_LEVEL_4),   
    (0.51, config.COLOR_LEVEL_5),   
    (0.76, config.COLOR_LEVEL_6),   
    (1.0,  "#FFFFFF")               
])


class OrderBookPanel(tk.Frame):
    def __init__(self, parent: tk.Widget, **kwargs):
        super().__init__(parent, bg=config.COLOR_BG_PANEL, **kwargs)
        self.configure(width=260, highlightbackground=config.COLOR_BORDER, highlightthickness=1)
        self.pack_propagate(False)
        self._build_ui()
        
        self.bids_smooth = {}
        self.asks_smooth = {}
        self.max_v_smooth = 1.0
        self.ema_alpha = 0.4  
        
        self.last_book = {"bids": {}, "asks": {}}
        self.current_price = None 
        
        self.view_min = 0  
        self.view_max = 0  
        self.fig_h = 0      # Altezza totale del grafico in pixel
        self.ax_y0 = 0      # Bordo inferiore delle candele
        self.ax_y1 = 0      # Bordo superiore delle candele
        
        self._animate()

    def _build_ui(self):
        header = tk.Frame(self, bg=config.COLOR_BG_TOOLBAR, height=36)
        header.pack(fill=tk.X)
        tk.Label(header, text="ORDER BOOK", bg=config.COLOR_BG_TOOLBAR, 
                 fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 8, "bold")).pack(side=tk.LEFT, padx=12)

        self.lbl_spread = tk.Label(header, text="Spread: ---", bg=config.COLOR_BG_TOOLBAR, 
                                   fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 8))
        self.lbl_spread.pack(side=tk.RIGHT, padx=12)

        self.canvas = tk.Canvas(self, bg=config.COLOR_BG_PANEL, highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True, padx=4, pady=2)
        
    def update_book(self, book_dict: dict, current_price: float = None, ai_levels: dict = None, d_bull: float = 0, d_bear: float = 0, timeframe: str = "1h"):
        if not book_dict: return
        self.last_book = book_dict
        self.current_price = current_price
        self.ai_levels = ai_levels
        self.current_tf = timeframe
        # Salviamo i target "densi" (storici)
        self.dense_bull = d_bull
        self.dense_bear = d_bear

    def _animate(self):
        self._update_smooth_data()
        self._redraw()
        self.after(33, self._animate)

    def _update_smooth_data(self):
        target_bids = self.last_book.get("bids", {})
        target_asks = self.last_book.get("asks", {})
        
        all_p = set(target_bids.keys()) | set(target_asks.keys()) | set(self.bids_smooth.keys()) | set(self.asks_smooth.keys())
        
        for p in all_p:
            t_b = target_bids.get(p, 0.0)
            s_b = self.bids_smooth.get(p, 0.0)
            self.bids_smooth[p] = s_b + self.ema_alpha * (t_b - s_b)
            
            t_a = target_asks.get(p, 0.0)
            s_a = self.asks_smooth.get(p, 0.0)
            self.asks_smooth[p] = s_a + self.ema_alpha * (t_a - s_a)

        self.bids_smooth = {p: v for p, v in self.bids_smooth.items() if v > 0.01}
        self.asks_smooth = {p: v for p, v in self.asks_smooth.items() if v > 0.01}

    def _redraw(self):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        
        if w < 10: w = 260
        if h < 10: h = 500
        
        self.canvas.delete("all")
        
        if self.view_max <= self.view_min or getattr(self, 'fig_h', 0) < 50:
            self.canvas.create_text(w/2, h/2, text="Allineamento in corso...", fill=config.COLOR_FG_DIM)
            return

        # --- ALLINEAMENTO MILLIMETRICO SULLE CANDELE ---
        fig_y_top = self.fig_h * (1.0 - self.ax_y1)
        fig_y_bottom = self.fig_h * (1.0 - self.ax_y0)
        plot_h = fig_y_bottom - fig_y_top
        canvas_y_offset = self.canvas.winfo_y()
        y_offset = fig_y_top - canvas_y_offset

        # --- STEP ADATTIVO PER I TESTI E FISSO PER L'ISTOGRAMMA ---
        tf = getattr(self, 'current_tf', '1h')
        step_labels = getattr(config, 'ORDERBOOK_STEP_BY_TF', {}).get(tf, 50.0)
        step_visual = 10.0  # Le barre dell'istogramma restano fisse a 10$

        # Aggrega i dati smooth nello step visivo
        agg_bids = {}
        agg_asks = {}
        for p, v in self.bids_smooth.items():
            if v > 0.01:
                bucket = math.floor(p / step_visual) * step_visual
                agg_bids[bucket] = agg_bids.get(bucket, 0) + v
        for p, v in self.asks_smooth.items():
            if v > 0.01:
                bucket = math.floor(p / step_visual) * step_visual
                agg_asks[bucket] = agg_asks.get(bucket, 0) + v

        # Se non c'e alcun dato aggregato, fallback: crea bucket vuoti attorno al prezzo corrente
        current_p = getattr(self, 'current_price', None)
        if not agg_bids and not agg_asks and current_p:
            bucket = round(current_p / step_visual) * step_visual
            # Mostra un range di ±5 step attorno al prezzo
            for b in range(int(bucket - 5*step_visual), int(bucket + 6*step_visual), int(step_visual)):
                agg_bids[float(b)] = 0.0
                agg_asks[float(b)] = 0.0

        agg_all_p = sorted(set(agg_bids.keys()) | set(agg_asks.keys()), reverse=True)
        
        # Espandi il range di un mezzo-step per catturare i bucket il cui centro e vicino al bordo
        margin = step_visual / 2.0
        visible_agg_p = [p for p in agg_all_p 
                         if (self.view_min - margin) <= p <= (self.view_max + margin)]

        # Se ancora vuoto (zoom estremo), prendi i bucket piu vicini al centro del range
        if not visible_agg_p and agg_all_p:
            center = (self.view_min + self.view_max) / 2.0
            # Trova i 3 bucket piu vicini al centro
            sorted_by_dist = sorted(agg_all_p, key=lambda p: abs(p - center))
            visible_agg_p = sorted_by_dist[:3]
            visible_agg_p.sort(reverse=True)

        if not visible_agg_p:
            return

        # Calcolo max_scale sui dati aggregati visibili
        current_max_visible = 1.0
        for p in visible_agg_p:
            v_b = agg_bids.get(p, 0)
            v_a = agg_asks.get(p, 0)
            if v_b > current_max_visible: current_max_visible = v_b
            if v_a > current_max_visible: current_max_visible = v_a

        self.max_v_smooth = self.max_v_smooth + 0.2 * (current_max_visible - self.max_v_smooth)
        max_scale = self.max_v_smooth * 1.1 

        x_start_bar = 65
        available_w = w - x_start_bar - 45
        
        best_bid = max(self.last_book.get("bids", {0:0}).keys(), default=0)
        best_ask = min(self.last_book.get("asks", {0:0}).keys(), default=0)

        p_range = self.view_max - self.view_min
        if p_range <= 0: return

        step_px = plot_h / (p_range / step_visual)
        row_h = max(1.0, step_px)
        
        step_px = plot_h / (p_range / step_visual)
        row_h = max(1.0, step_px)

        # --- DISEGNO DELLA SCALA DEI PREZZI (INDIPENDENTE DAI VOLUMI) ---
        first_multi = math.ceil(self.view_min / step_labels)
        last_multi = math.floor(self.view_max / step_labels)
        
        for multi in range(int(first_multi), int(last_multi) + 1):
            curr_lbl = multi * step_labels
            ratio = (self.view_max - curr_lbl) / p_range
            lbl_y = y_offset + (ratio * plot_h)
            self.canvas.create_text(58, lbl_y, text=f"{curr_lbl:,.0f}", anchor="e", fill=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 8))

        for price in visible_agg_p:
            ratio = (self.view_max - price) / p_range
            y = y_offset + (ratio * plot_h)

            bid_v = agg_bids.get(price, 0)
            ask_v = agg_asks.get(price, 0)
            
            b_w = (math.sqrt(bid_v) / math.sqrt(max_scale) * available_w) if bid_v > 0 else 0
            a_w = (math.sqrt(ask_v) / math.sqrt(max_scale) * available_w) if ask_v > 0 else 0

            
            if ask_v > 0.0:
                self.canvas.create_rectangle(x_start_bar, y - row_h/2, x_start_bar + a_w, y, fill="#ef4444", outline="", width=0)
            if bid_v > 0.0:
                self.canvas.create_rectangle(x_start_bar, y, x_start_bar + b_w, y + row_h/2, fill="#22c55e", outline="", width=0)


            b_w = (math.sqrt(bid_v) / math.sqrt(max_scale) * available_w) if bid_v > 0 else 0
            a_w = (math.sqrt(ask_v) / math.sqrt(max_scale) * available_w) if ask_v > 0 else 0
            
            # --- DISEGNO ISTOGRAMMA ---
            if ask_v > 0.0:
                self.canvas.create_rectangle(x_start_bar, y - row_h/2, x_start_bar + a_w, y, fill="#ef4444", outline="", width=0)
            if bid_v > 0.0:
                self.canvas.create_rectangle(x_start_bar, y, x_start_bar + b_w, y + row_h/2, fill="#22c55e", outline="", width=0)

            # --- FILTRO VOLUMI ---
            total_v = bid_v + ask_v
            soglia_picco = 2000
            sogliapicco2=100
            is_picco = (total_v >= soglia_picco and total_v > 0.1)
            is_picco2 = (total_v >= sogliapicco2 and total_v < 500 and total_v > 0.1)  

            if is_picco:
                x_text = x_start_bar + max(a_w, b_w) + 5
                val_text = f"{total_v:.1f}"
                
                self.canvas.create_text(x_text-1, y, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text+1, y, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text, y-1, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text, y+1, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text, y, text=val_text, anchor="w", fill="#ffffff", font=(config.FONT_FAMILY, 7, "bold"))
            elif is_picco2:
                x_text = x_start_bar + max(a_w, b_w) + 5
                val_text = f"{total_v:.1f}"
                
                self.canvas.create_text(x_text-1, y, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text+1, y, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text, y-1, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text, y+1, text=val_text, anchor="w", fill="black", font=(config.FONT_FAMILY, 7, "bold"))
                self.canvas.create_text(x_text, y, text=val_text, anchor="w", fill="#ffffff", font=(config.FONT_FAMILY, 7, "bold"))

        # --- DISEGNO DEL PREZZO CORRENTE E LIVELLI AI ---
        if getattr(self, 'current_price', None) and self.view_min <= self.current_price <= self.view_max:
            ratio = (self.view_max - self.current_price) / p_range
            line_y = y_offset + (ratio * plot_h)
            
            self.canvas.create_line(0, line_y, w-100, line_y, fill="#d1d5db", width=1.5, dash=(4, 2))
            self.canvas.create_rectangle(2, line_y-8, 52, line_y+8, fill="#1e1e2e", outline="#d1d5db")
            self.canvas.create_text(27, line_y, text=f"{self.current_price:,.0f}", fill="#d1d5db", font=(config.FONT_FAMILY, 7, "bold"))

        if getattr(self, 'ai_levels', None):
            target = self.ai_levels.get('target', 0)
            target2 = self.ai_levels.get('target2', 0)
            support = self.ai_levels.get('support', 0)
            d_bull = getattr(self, 'dense_bull', 0)
            d_bear = getattr(self, 'dense_bear', 0)
            
            def draw_ai_line(price_val, color_hex, lbl_text, is_solid=False):
                if self.view_min <= price_val <= self.view_max:
                    r = (self.view_max - price_val) / p_range
                    ly = y_offset + (r * plot_h)
                    dash_pattern = () if is_solid else (4, 2)
                    l_width = 2.0 if is_solid else 1.2
                    self.canvas.create_line(x_start_bar, ly, w, ly, fill=color_hex, width=l_width, dash=dash_pattern)
                    offset = 10 if is_solid else 7
                    self.canvas.create_rectangle(w-40, ly-offset, w-2, ly+offset, fill=color_hex, outline="")
                    self.canvas.create_text(w-21, ly, text=lbl_text, fill="white", font=(config.FONT_FAMILY, 7, "bold"))

            if target > 0: draw_ai_line(target, "#0dd821", "TGT")
            if support > 0: draw_ai_line(support, "#e01414", "STP")
            if target2 > 0: draw_ai_line(target2, "#3b82f6", "T2", is_solid=False)
            #if d_bull > 0 and abs(d_bull - target) > 20: draw_ai_line(d_bull, "#280dd8", "DENSE", True)
            #if d_bear > 0 and abs(d_bear - support) > 20: draw_ai_line(d_bear, "#e014a3", "DENSE", True)
           
           # --- DISEGNO TARGET 2 (Blu a puntini nel pannello laterale) ---
            if target2 > 0:
                draw_ai_line(target2, "#3b82f6", "T2", is_solid=False)

class BTCChart(tk.Frame):
    def __init__(self, parent: tk.Widget):
        super().__init__(parent, bg=config.COLOR_BG)
        self.trades_history = [] 
        self.candles = []
        self.book = {}
        self.delta_history = [] 
        self.book_history = [] 
        self.trade_delta_history = []  # Delta trades 7m ponderati
        self.absolute_baseline = None
        self.current_tf = config.TIMEFRAME
        self.show_ai_levels = False
        self.is_updating = False
        self.plot_data = {
            "heatmap": None, 
            "buy_trades": ([], [], []), 
            "sell_trades": ([], [], []) 
        }
        self.report_markers = {} 
        self.report_counter = 0
        
        # ============================================================
        # NUOVO: Sistema Heatmap Statica
        # ============================================================
        self.heatmap_static_mode = getattr(config, 'HEATMAP_STATIC_DEFAULT', False)
        self.frozen_heatmap = None  # Snapshot dell'heatmap congelata
        self.frozen_heatmap_bounds = None  # Bounds [t_left, t_right, p_bot, p_top]
        
        # ============================================================
        # NUOVO: Griglia Heatmap Persistente Incrementale
        # La griglia cresce SOLO a destra. Lo storico non cambia mai.
        # ============================================================
        self._hm_persistent_grid = None  # np.array (n_bins_p x n_bins_t)
        self._hm_start_ts = None         # Ancoraggio temporale assoluto
        self._hm_t_interval = config.REFRESH_INTERVAL_SEC
        self._hm_last_snap_count = 0     # Snapshot gia processati
        self._hm_price_expansion_pad = 2000.0  # $ di padding verticale

        # ============================================================
        # NUOVO: Sistema Sincronizzazione Cluster/Legenda
        # ============================================================
        self._current_cluster_scale = 1.0  # Cache della scala per coerenza frame-to-frame
        self._last_zoom_range = 0.0  # Tracciamento del range per rilevare cambi zoom
        self.show_clusters = True
        
        self._build_ui()
        self._refresh_loop()
        
        # Connetti gli eventi di zoom alla legenda e cluster
        self.ax.callbacks.connect('xlim_changed', lambda e: self._on_zoom_changed())
        self.ax.callbacks.connect('ylim_changed', lambda e: self._on_zoom_changed())
        self.view_min = 0
        self.view_max = 0

    # ============================================================
    # NUOVO: Gestione Zoom con sincronizzazione cluster/legenda
    # ============================================================
    def _on_zoom_changed(self):
        """Chiamato quando lo zoom o la visuale cambiano. Aggiorna cluster e legenda in sincrono."""
        if getattr(self, 'plot_data', None) and not self.is_updating:
            # Calcola la nuova scala e aggiorna tutto in un colpo solo
            self._current_cluster_scale = self._get_dynamic_cluster_scale()
            self._last_zoom_range = self._get_current_price_range()
            # Ridisegna SOLO cluster e legenda, non tutto (performance)
            self._draw_trades()
            self._draw_legend()
            self.canvas.draw_idle()

    def _get_current_price_range(self):
        """Restituisce il range di prezzo attuale della visuale."""
        try:
            y_min, y_max = self.ax.get_ylim()
            return y_max - y_min
        except:
            return 0.0

    def _get_dynamic_cluster_scale(self):
        """
        Calcola una scala fluida e coerente per cluster e legenda.
        Piu zoomi (range piccolo), piu le bolle crescono.
        La formula e centralizzata qui per garantire coerenza.
        """
        try:
            price_range = self._get_current_price_range()
            if price_range <= 0:
                return self._current_cluster_scale  # Mantieni valore precedente
            
            ref_range = getattr(config, 'CLUSTER_ZOOM_REFERENCE_RANGE', 1200.0)
            base = ref_range / max(price_range, 50.0)
            
            scale_min = getattr(config, 'CLUSTER_SCALE_MIN', 0.6)
            scale_max = getattr(config, 'CLUSTER_SCALE_MAX', 8.0)
            
            return max(scale_min, min(scale_max, base))
        except:
            return self._current_cluster_scale if self._current_cluster_scale else 1.0

    def _get_cluster_size(self, volume_btc: float) -> float:
        """
        NUOVO: Calcola la dimensione visiva di un cluster in modo centralizzato.
        Cluster e legenda usano QUESTA funzione per garantire coerenza perfetta.
        """
        scale = self._current_cluster_scale
        factor = config.CLUSTER_SIZE_FACTOR * scale
        return max(5, min(20000, volume_btc * factor))

    # ============================================================
    # NUOVO: Toggle Heatmap Statica/Live
    # ============================================================
    def _toggle_heatmap_static(self):
        """Attiva/disattiva la modalita heatmap statica."""
        self.heatmap_static_mode = not self.heatmap_static_mode
        
        if self.heatmap_static_mode:
            # CONGELA: cattura l'heatmap attuale
            self.btn_toggle_heatmap.config(text="Freeze: ON", bg="#f59e0b", fg=config.COLOR_BG)
            self._freeze_heatmap()
        else:
            # SCONGELA: torna alla modalita live
            self.btn_toggle_heatmap.config(text="Freeze: OFF", bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG)
            self.frozen_heatmap = None
            self.frozen_heatmap_bounds = None
        
        self._redraw()

    def _freeze_heatmap(self):
        """Cattura uno snapshot dell'heatmap corrente e lo salva."""
        h_data = self.plot_data.get("heatmap")
        if h_data:
            # Cattura profonda (copia) dell'array numpy per evitare riferimenti condivisi
            t_left, t_right, p_bot, p_top, vol_norm = h_data
            self.frozen_heatmap = np.array(vol_norm, copy=True)
            self.frozen_heatmap_bounds = [t_left, t_right, p_bot, p_top]

    def _redraw(self):
        # --- GESTIONE DELLO ZOOM MIGLIORATA ---
        self.is_zoomed = False
        if hasattr(self, 'toolbar'):
            # Consideriamo "zoomed" SOLO se l'utente ha uno storico effettivo di spostamenti
            if self.toolbar._nav_stack._pos > 0:
                self.is_zoomed = True

        # Se abbiamo cambiato timeframe, forziamo il reset
        if getattr(self, 'force_rescale', False):
            self.is_zoomed = False
            self.force_rescale = False
            if hasattr(self, 'toolbar'):
                self.toolbar._nav_stack.clear()

        # Salva le coordinate vecchie SOLO se siamo in zoom intenzionale
        if self.is_zoomed:
            old_xlim = self.ax.get_xlim()
            old_ylim = self.ax.get_ylim()
            # NOTA: il delta Y NON viene salvato - si autoscala sui dati visibili

        # 1. PULIZIA TOTALE ASSI
        self.ax.clear()
        self.ax_delta.clear()
        if hasattr(self, 'ax_vp'): self.ax_vp.clear() # <- AGGIUNGI QUESTA!
        
        # --- RIPRISTINA L'AUTOSCALING (Fondamentale dopo uno zoom manuale) ---
        if not self.is_zoomed:
            self.ax.autoscale(enable=True, axis='y')
            self.ax_delta.autoscale(enable=True, axis='y')
        
        self.fig.patch.set_facecolor(config.COLOR_BG)
        self.ax.set_facecolor(config.COLOR_BG)
        self.ax_delta.set_facecolor(config.COLOR_BG)
        if hasattr(self, 'ax_vp'): self.ax_vp.set_facecolor(config.COLOR_BG) # Sfondo VP
        self.canvas.get_tk_widget().configure(bg=config.COLOR_BG)
        
        self._style_axes()
        
        if not self.candles: 
            self.ax.text(0.5, 0.5, "In attesa dei dati...", 
                         color=config.COLOR_FG_DIM, ha='center', va='center', transform=self.ax.transAxes)
            self.canvas.draw_idle()
            return
        
        # 2. DISEGNO ELEMENTI PRINCIPALI
        # Aggiorna la scala cluster PRIMA di disegnare
        self._current_cluster_scale = self._get_dynamic_cluster_scale()
        
        self._draw_heatmap()
        self._draw_candles()
        self._draw_moving_average()
        self._draw_trades()
        self._draw_volume_profile()
        self._draw_legend()
        self._draw_delta() 
        
        self._format_axes()

        # --- RIPRISTINA LO ZOOM CON AUTO-SCROLL INTELLIGENTE ---
        if self.is_zoomed and self.candles:
            times = [c['ts'] for c in self.candles]
            dt = (times[1] - times[0]) if len(times) > 1 else 3600.0
            latest_ts = times[-1]
            
            # Se il margine destro della tua visuale e vicino al prezzo attuale (entro 2 candele)
            if old_xlim[1] >= (latest_ts - dt * 2):
                # Mantieni lo zoom, ma sposta la finestra in avanti col tempo
                zoom_width = old_xlim[1] - old_xlim[0]
                spazio_destra = dt * 8
                
                new_right = latest_ts + spazio_destra
                new_left = new_right - zoom_width
                
                self.ax.set_xlim(new_left, new_right)
            else:
                # Se sei andato indietro nel tempo a guardare lo storico, blocca la visuale
                self.ax.set_xlim(old_xlim)

            # L'asse Y (prezzo) resta invariato per non rovinare il tuo zoom
            self.ax.set_ylim(old_ylim)
            # Il delta Y NON viene forzato - _finalize_delta_ylim() lo calcola dai dati visibili

        # --- AGGIUSTA ASSE Y DEL DELTA in base ai dati visibili ---
        self._finalize_delta_ylim()

        # --- ETICHETTA PREZZO CORRENTE (SPOSTATA A sinistra) ---
        if hasattr(self, 'current_price_line') and self.current_price_line:
            self.ax.axhline(self.current_price_line, color='#ffffff', linewidth=1.5, linestyle='--', zorder=10)
            
            # Cambiato x da -0.01 a 1.01 e ha da 'right' a 'left'
            self.ax.text(-0.01, self.current_price_line, f" ${self.current_price_line:,.2f} ", 
                         transform=self.ax.get_yaxis_transform(),
                         color='black', fontweight='bold', fontsize=8, 
                         ha='left', va='center',
                         bbox=dict(facecolor='#ffffff', alpha=1.0, edgecolor='none', pad=2))
            
        # --- 2. LIVELLI DENSE STORICI SUL GRAFICO PRINCIPALE ---
        d_bull = getattr(self, 'dense_bull_val', 0)
        d_bear = getattr(self, 'dense_bear_val', 0)

        if d_bull > 0:
            # Linea Blu per il Bull Target Storico
            self.ax.axhline(d_bull, color="#0d1ad8", linestyle='-', alpha=0.6, linewidth=2, zorder=8)
            self.ax.text(1.01, d_bull, f" DENSE BULL: ${d_bull:,.0f} ", 
                         transform=self.ax.get_yaxis_transform(),
                         color='white', fontweight='bold', fontsize=8, 
                         ha='left', va='center',
                         bbox=dict(facecolor="#100dd8", alpha=0.8, edgecolor='none', pad=2))

        if d_bear > 0:
            # Linea Magenta per il Bear Target Storico
            self.ax.axhline(d_bear, color="#e014a3", linestyle='-', alpha=0.6, linewidth=2, zorder=8)
            self.ax.text(1.01, d_bear, f" DENSE BEAR: ${d_bear:,.0f} ", 
                         transform=self.ax.get_yaxis_transform(),
                         color='white', fontweight='bold', fontsize=8, 
                         ha='left', va='center',
                         bbox=dict(facecolor="#e014a3", alpha=0.8, edgecolor='none', pad=2))

        # --- GESTIONE ETICHETTE AI (MODIFICATA) ---
        self.bot_labels = [] 

        # Aggiungi questo controllo IF che racchiude tutto il disegno dei livelli AI
        if self.show_ai_levels and hasattr(self, 'bot_current_calc'):
            calc = self.bot_current_calc
            target = calc.get('target', 0)
            target2 = calc.get('target2', 0)
            support = calc.get('support', 0)
            color = calc.get('color', '#f59e0b')

            if target > 0 and support > 0:
                # Disegna Linee AI
                self.ax.axhline(target, color="#0d1ad8", linestyle='--', alpha=0.5, linewidth=1.2, zorder=8)
                self.ax.axhline(support, color="#e014a3", linestyle='--', alpha=0.5, linewidth=1.2, zorder=8)

                # Etichetta TARGET
                t_label = self.ax.text(-0.01, target, f" TARGET: ${target:,.2f} ", 
                                        transform=self.ax.get_yaxis_transform(),
                                        color='white', fontweight='bold', fontsize=8, 
                                        ha='right', va='center',
                                        bbox=dict(facecolor="#0d14d8", alpha=0.9, edgecolor='none', pad=2))
                
                # Etichetta STOP
                s_label = self.ax.text(-0.01, support, f" STOP: ${support:,.2f} ", 
                                        transform=self.ax.get_yaxis_transform(),
                                        color='white', fontweight='bold', fontsize=8, 
                                        ha='right', va='center',
                                        bbox=dict(facecolor="#e014a3", alpha=0.9, edgecolor='none', pad=2))
                
                self.bot_labels.extend([t_label, s_label])
            
            # --- LINEA TARGET 2 BLU A PUNTINI ---
            if target2 > 0:
                self.ax.axhline(target2, color="#3b82f6", linestyle=':', alpha=0.8, linewidth=1.5, zorder=8)
                self.ax.text(-0.01, target2, f" TARGET 2: ${target2:,.2f} ", 
                        transform=self.ax.get_yaxis_transform(),
                        color='white', fontweight='bold', fontsize=8, 
                        ha='right', va='center',
                        bbox=dict(facecolor="#3b82f6", alpha=0.9, edgecolor='none', pad=2))
        
        # --- 3. DISEGNO FRECCIA E NUMERO DEL REPORT AI ---
        if hasattr(self, 'report_markers') and self.report_markers:
            for r_id, rm in self.report_markers.items():
                m_time = rm['time']
                m_price = rm['price']
                m_dir = rm['direction']

                if "LONG" in m_dir:
                    self.ax.scatter(m_time, m_price, marker='^', color='#22c55e', s=300, edgecolors='white', linewidths=1.5, zorder=10)
                elif "SHORT" in m_dir:
                    self.ax.scatter(m_time, m_price, marker='v', color='#ef4444', s=300, edgecolors='white', linewidths=1.5, zorder=10)
                else:
                    self.ax.scatter(m_time, m_price, marker='o', color='#f59e0b', s=300, edgecolors='white', linewidths=1.5, zorder=10)

                # Aggiunge il numero all'interno del simbolo
                self.ax.text(m_time, m_price, str(r_id), color='white', fontsize=7, fontweight='bold', ha='center', va='center', zorder=11)

        # --- SINCRONIZZAZIONE ORDER BOOK (CON GEOMETRIA MILLIMETRICA) ---
        y_min, y_max = self.ax.get_ylim()
        self.order_book_panel.view_min = y_min
        self.order_book_panel.view_max = y_max
        
        # Catturiamo l'ingombro reale delle candele su schermo
        pos = self.ax.get_position()
        self.order_book_panel.fig_h = self.canvas.get_tk_widget().winfo_height()
        self.order_book_panel.ax_y0 = pos.y0
        self.order_book_panel.ax_y1 = pos.y1
        
        self.canvas.draw_idle() 

    def _build_ui(self):
        self.header = tk.Frame(self, bg=config.COLOR_BG_TOOLBAR, height=45)
        self.header.pack(fill=tk.X, side=tk.TOP)
        
        self.lbl_title = tk.Label(self.header, text="Multi-Exchange Aggregator", bg=config.COLOR_BG_TOOLBAR, fg=config.COLOR_FG, font=(config.FONT_FAMILY, 12, "bold"))
        self.lbl_title.pack(side=tk.LEFT, padx=16, pady=10)
        
        self.tf_frame = tk.Frame(self.header, bg=config.COLOR_BG_TOOLBAR)
        self.tf_frame.pack(side=tk.RIGHT, padx=16, pady=10)
        
        self.btn_ai = tk.Button(
            self.header, text="Genera Report AI", 
            bg="#4f46e5", fg="white", font=(config.FONT_FAMILY, 9, "bold"),
            relief=tk.FLAT, cursor="hand2", command=self._trigger_ai_report
        )
        self.btn_ai.pack(side=tk.RIGHT, padx=20, pady=10) 

        # Pulsante Toggle AI
        self.btn_toggle_ai = tk.Button(
            self.header, 
            text="AI: OFF",
            command=self._toggle_ai_levels,
            bg="#c5222a", 
            fg="white",
            font=(config.FONT_FAMILY, 9, "bold"),
            relief=tk.FLAT,
            cursor="hand2"
        )
        self.btn_toggle_ai.pack(side=tk.LEFT, padx=10, pady=10)
        
        # --- NUOVO: PULSANTE TOGGLE HEATMAP STATICA ---
        hm_bg = "#f59e0b" if self.heatmap_static_mode else config.COLOR_BG_PANEL
        hm_fg = config.COLOR_BG if self.heatmap_static_mode else config.COLOR_FG
        hm_text = "Freeze: ON" if self.heatmap_static_mode else "Freeze: OFF"
        self.btn_toggle_heatmap = tk.Button(
            self.header, text=hm_text,
            bg=hm_bg, fg=hm_fg, font=(config.FONT_FAMILY, 9, "bold"),
            relief=tk.FLAT, cursor="hand2", command=self._toggle_heatmap_static
        )
        self.btn_toggle_heatmap.pack(side=tk.LEFT, padx=5, pady=10)
        # -----------------------------------------------

        # --- PULSANTE TOGGLE PER I CLUSTER ---
        self.btn_toggle_clusters = tk.Button(
            self.header, text="Clusters: ON", 
            bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG, font=(config.FONT_FAMILY, 9, "bold"),
            relief=tk.FLAT, cursor="hand2", command=self._toggle_clusters
        )
        self.btn_toggle_clusters.pack(side=tk.RIGHT, padx=5, pady=10)

        tk.Label(self.tf_frame, text="TIMEFRAME:", bg=config.COLOR_BG_TOOLBAR, fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9)).pack(side=tk.LEFT, padx=5)
        
        self.tf_buttons = {}
        for tf in ["1m", "5m", "15m", "1h", "4h", "1d"]:
            btn = tk.Button(
                self.tf_frame, text=tf.upper(),
                bg="#f59e0b" if tf == self.current_tf else config.COLOR_BG_PANEL,
                fg=config.COLOR_BG if tf == self.current_tf else config.COLOR_FG,
                font=(config.FONT_FAMILY, 9, "bold"),
                relief=tk.FLAT, cursor="hand2",
                command=lambda v=tf: self.change_timeframe(v)
            )
            btn.pack(side=tk.LEFT, padx=2)
            self.tf_buttons[tf] = btn
        
        # BARRA DELLE PROSPETTIVE (BOT)
        self.bot_panel = tk.Frame(self, bg="#1e1e2e", height=35)
        self.bot_panel.pack(side=tk.TOP, fill=tk.X, padx=5, pady=(0, 5))
        self.bot_panel.pack_propagate(False) 
        
        tk.Label(self.bot_panel, text="Prospettiva Algoritmica Live:", 
                 bg="#1e1e2e", fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9, "bold")).pack(side=tk.LEFT, padx=10)
        
        self.lbl_bot_direction = tk.Label(self.bot_panel, text="Attendere...", 
                                          bg="#1e1e2e", fg=config.COLOR_FG, font=(config.FONT_FAMILY, 10, "bold"))
        self.lbl_bot_direction.pack(side=tk.LEFT, padx=5)
        
        self.lbl_bot_prob = tk.Label(self.bot_panel, text="", 
                                     bg="#1e1e2e", fg=config.COLOR_FG, font=(config.FONT_FAMILY, 10, "bold"))
        self.lbl_bot_prob.pack(side=tk.LEFT, padx=5)
        self.lbl_bot_prob2 = tk.Label(self.bot_panel, text="", 
                                     bg="#1e1e2e", fg=config.COLOR_FG, font=(config.FONT_FAMILY, 10, "bold"))
        self.lbl_bot_prob2.pack(side=tk.LEFT, padx=5)
        
        # --- ETICHETTE DELTA ---
        self.lbl_bot_delta = tk.Label(self.bot_panel, text="Delta AI: --", 
                                      bg="#1e1e2e", fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9, "bold"))
        self.lbl_bot_delta.pack(side=tk.LEFT, padx=5)

        self.lbl_power_delta = tk.Label(self.bot_panel, text="Delta Pwr: --", 
                                        bg="#1e1e2e", fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9, "bold"))
        self.lbl_power_delta.pack(side=tk.LEFT, padx=5)

        # Nuovo: etichetta Trade Delta
        self.lbl_trade_delta = tk.Label(self.bot_panel, text="TD: --", 
                                        bg="#1e1e2e", fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9, "bold"))
        self.lbl_trade_delta.pack(side=tk.LEFT, padx=5)

        # Pulsante Storico Segnale
        self.btn_bot_history = tk.Button(
            self.bot_panel, text="Storico Segnale", 
            bg="#3b82f6", fg="white", font=(config.FONT_FAMILY, 9, "bold"),
            relief=tk.FLAT, cursor="hand2", command=self._show_bot_history
        )
        self.btn_bot_history.pack(side=tk.RIGHT, padx=10)
        
        # PULSANTE DELTA TRADES
        self.btn_trade_delta = tk.Button(
            self.bot_panel, text="Delta Trades (7m)", 
            bg="#8b5cf6", fg="white", font=(config.FONT_FAMILY, 9, "bold"),
            relief=tk.FLAT, cursor="hand2", command=self._show_trade_delta_history
        )
        self.btn_trade_delta.pack(side=tk.RIGHT, padx=5)

        self.main_container = tk.Frame(self, bg=config.COLOR_BG)
        self.main_container.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.main_container.grid_columnconfigure(0, weight=1)
        self.main_container.grid_rowconfigure(0, weight=1)
        
        self.chart_container = tk.Frame(self.main_container, bg=config.COLOR_BG)
        self.chart_container.grid(row=0, column=0, sticky="nsew")
        
        self.fig = Figure(figsize=(10, 6), facecolor=config.COLOR_BG)
        # 6 colonne: le prime 5 per il grafico, l'ultima per il Volume Profile a destra
        gs = self.fig.add_gridspec(4, 6, hspace=0.1, wspace=0.02)
        
        # Il Main Chart ora prende le prime 5 colonne (0-4)
        self.ax = self.fig.add_subplot(gs[0:3, 0:5])
        
        # Il Volume Profile prende l'ultima colonna (5) a destra
        self.ax_vp = self.fig.add_subplot(gs[0:3, 5], sharey=self.ax)
        
        # Il Delta condivide l'asse X con il Main Chart
        self.ax_delta = self.fig.add_subplot(gs[3, 0:5], sharex=self.ax)

        self.fig.subplots_adjust(left=0.045, right=0.98, top=0.95, bottom=0.08)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.chart_container)
        
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        
        # TOOLBAR SPOSTATA SOTTO TUTTO PER ALLINEAMENTO PERFETTO
        self.main_container.grid_rowconfigure(1, weight=0)

        self.toolbar_frame = tk.Frame(self.main_container, bg=config.COLOR_BG_TOOLBAR)
        self.toolbar_frame.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.toolbar = NavigationToolbar2Tk(self.canvas, self.toolbar_frame)
        self.toolbar.update()
        
        # Adattamento colori per il tema scuro
        self.toolbar.config(background=config.COLOR_BG_TOOLBAR)
        for button in self.toolbar.winfo_children():
            button.config(background=config.COLOR_BG_TOOLBAR)
        
        self.order_book_panel = OrderBookPanel(self.main_container)
        self.order_book_panel.grid(row=0, column=1, sticky="ns", padx=(30, 0))

    def change_timeframe(self, new_tf):
        if self.current_tf == new_tf: return
        
        # 1. Aggiornamento estetico dei pulsanti
        self.tf_buttons[self.current_tf].config(bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG)
        self.tf_buttons[new_tf].config(bg="#f59e0b", fg=config.COLOR_BG)
        
        # 2. Aggiornamento variabili
        self.current_tf = new_tf
        config.TIMEFRAME = new_tf

        # 3. Reset scala e flag per il ridisegno
        self.ax.set_xlim(auto=True) 
        self.force_rescale = True
        self._hm_p_min = None
        self._hm_p_max = None

        # --- RESET DELLA GRIGLIA HEATMAP (Senza cancellare la memoria!) ---
        self._hm_persistent_grid = None
        self._hm_start_ts = None
        self._hm_last_processed_ts = 0.0 # Forza il ricaricamento di tutto lo storico

        # Se heatmap statica e attiva, sblocca per il nuovo timeframe
        if self.heatmap_static_mode:
            self._toggle_heatmap_static()

        # --- RESET TOOLBAR ---
        if hasattr(self, 'toolbar'):
            if self.toolbar.mode == "zoom rect":
                self.toolbar.zoom() 
            elif self.toolbar.mode == "pan/zoom":
                self.toolbar.pan()
            
            self.toolbar._nav_stack.clear()
            self.toolbar.update()
        
        # 4. Forza il ridisegno immediato per adattare gli assi
        self._redraw()
        
        # 5. Avvia il thread di ricalcolo SOLO DOPO aver azzerato i parametri
        if not self.is_updating:
            threading.Thread(target=self.update_data, daemon=True).start()

    def _toggle_clusters(self):
        """Accende e spegne la visualizzazione dei trade sul grafico"""
        self.show_clusters = not self.show_clusters
        
        if self.show_clusters:
            self.btn_toggle_clusters.config(text="Clusters: ON", fg=config.COLOR_FG)
        else:
            self.btn_toggle_clusters.config(text="Clusters: OFF", fg=config.COLOR_FG_DIM)
            
        # Forza un aggiornamento immediato del grafico
        if not self.is_updating:
            self._redraw()

    def _refresh_loop(self):
        if not self.is_updating:
            threading.Thread(target=self.update_data, daemon=True).start()
        self.after(int(config.REFRESH_INTERVAL_SEC * 1000), self._refresh_loop)

    def update_data(self):
        if self.is_updating: return
        self.is_updating = True
        try:
            raw = fetcher.fetch_all()
            new_candles = processor.process_candles(raw["candles"])
            new_trades = processor.process_trades(raw["aggregated"])
            
            existing_ids = { (t['ts'], t['p'], t['q']) for t in self.trades_history[-15000:] }
            for nt in new_trades:
                trade_sig = (nt['ts'], nt['p'], nt['q'])
                if trade_sig not in existing_ids:
                    self.trades_history.append(nt)
                    existing_ids.add(trade_sig) 
            
            if len(self.trades_history) > config.MAX_TRADES_HISTORY:
                self.trades_history = self.trades_history[-config.MAX_TRADES_HISTORY:]

            # --- CALCOLO DELTA TRADES PONDERATO (7 MINUTI) ---
            current_ts = datetime.now(timezone.utc).timestamp()
            lookback_sec = 420.0  # 7 minuti esatti
            
            recent_trades_7m = [t for t in self.trades_history if (current_ts - t['ts']) <= lookback_sec]
            
            weighted_delta = 0.0
            for t in recent_trades_7m:
                age = max(0.0, current_ts - t['ts'])
                weight = ((lookback_sec - age) / lookback_sec) ** 2
                val = t['q'] * weight
                if t['buy']:
                    weighted_delta += val
                else:
                    weighted_delta -= val
                    
            if not hasattr(self, 'trade_delta_history'):
                self.trade_delta_history = []
            
            self.trade_delta_history.append((current_ts, weighted_delta))
            if len(self.trade_delta_history) > 5000:
                self.trade_delta_history = self.trade_delta_history[-5000:]

            # Manteniamo le candele in una variabile locale
            temp_candles = new_candles
            self.book = processor.process_book(raw["aggregated"])

            self.current_price_line = None
            for entry in raw["aggregated"]:
                if entry["source"] == "bybit_futures" and entry.get("trades"):
                    try:
                        bybit_trades = entry["trades"].get("result", {}).get("list", [])
                        if bybit_trades:
                            self.current_price_line = float(bybit_trades[0]["price"])
                            break
                    except: continue
            
            if not self.current_price_line and temp_candles:
                self.current_price_line = temp_candles[-1]['c']
            
            if self.book:
                current_ts = datetime.now(timezone.utc).timestamp()
                self.book_history.append({
                    "ts": current_ts,
                    "bids": self.book.get("bids", {}),
                    "asks": self.book.get("asks", {})
                })
                if len(self.book_history) > 15000:
                    self.book_history = self.book_history[-15000:]

            if self.book:
                bids_dict = self.book.get("bids", {})
                asks_dict = self.book.get("asks", {})
                
                ref_price = getattr(self, 'current_price_line', None)
                if not ref_price:
                    best_bid = max(bids_dict.keys(), default=0)
                    best_ask = min(asks_dict.keys(), default=0)
                    ref_price = (best_bid + best_ask) / 2.0 if (best_bid and best_ask) else 0
                
                # Filtriamo gli ordini oltre il +/- 5%
                if ref_price > 0:
                    limit_down = ref_price * 0.95
                    limit_up = ref_price * 1.05
                    
                    tot_bids = sum(v for p, v in bids_dict.items() if limit_down <= p <= ref_price)
                    tot_asks = sum(v for p, v in asks_dict.items() if ref_price <= p <= limit_up)
                else:
                    tot_bids = sum(bids_dict.values())
                    tot_asks = sum(asks_dict.values())
                    
                current_delta = tot_bids - tot_asks
                
                if self.absolute_baseline is None:
                    self.absolute_baseline = current_delta
                
                current_ts = datetime.now(timezone.utc).timestamp()
                self.delta_history.append((current_ts, current_delta))
                
                if len(self.delta_history) > 50000:
                    self.delta_history = self.delta_history[-50000:]
            
            # ============================================================
            # HEATMAP: Calcola SOLO se non in modalita statica
            # ============================================================
            heatmap_info = None

            if self.heatmap_static_mode and self.frozen_heatmap is not None:
                # Modalita STATICA: usa l'heatmap congelata
                t_l, t_r, p_b, p_t = self.frozen_heatmap_bounds
                heatmap_info = (t_l, t_r, p_b, p_t, self.frozen_heatmap)
            else:
                # Modalita LIVE: Griglia Incrementale Persistent
                if self.book_history and temp_candles:
                    interval = getattr(config, 'HEATMAP_ZONE_INTERVAL', 10.0)
                    current_p = getattr(self, 'current_price_line', temp_candles[-1]['c'])
                    t_interval = self._hm_t_interval

                    # === INIZIALIZZAZIONE (prima volta o dopo reset TF) ===
                    if self._hm_persistent_grid is None:
                        p_min = math.floor((current_p - self._hm_price_expansion_pad) / 1000.0) * 1000.0
                        p_max = math.ceil((current_p + self._hm_price_expansion_pad) / 1000.0) * 1000.0
                        self._hm_p_min = p_min
                        self._hm_p_max = p_max

                        # Usiamo l'ULTIMO snapshot disponibile, non il primo, per evitare sfasamenti giganti
                        self._hm_start_ts = round(self.book_history[0]["ts"] / t_interval) * t_interval

                        n_bins_p = max(1, int((p_max - p_min) / interval))
                        self._hm_persistent_grid = np.zeros((n_bins_p, 1), dtype=float)
                        
                        # NUOVO: Tracciamento basato su Timestamp, immune ai tagli della memoria!
                        self._hm_last_processed_ts = 0.0

                    # === ESPANSIONE VERTICALE (se il prezzo esce dai bounds) ===
                    if current_p < self._hm_p_min + 500.0:
                        new_p_min = self._hm_p_min - 1000.0
                        rows_to_add = int((self._hm_p_min - new_p_min) / interval)
                        if rows_to_add > 0:
                            pad = np.zeros((rows_to_add, self._hm_persistent_grid.shape[1]), dtype=float)
                            self._hm_persistent_grid = np.vstack([pad, self._hm_persistent_grid])
                            self._hm_p_min = new_p_min

                    if current_p > self._hm_p_max - 500.0:
                        new_p_max = self._hm_p_max + 1000.0
                        rows_to_add = int((new_p_max - self._hm_p_max) / interval)
                        if rows_to_add > 0:
                            pad = np.zeros((rows_to_add, self._hm_persistent_grid.shape[1]), dtype=float)
                            self._hm_persistent_grid = np.vstack([self._hm_persistent_grid, pad])
                            self._hm_p_max = new_p_max

                    p_min_zone = self._hm_p_min
                    p_max_zone = self._hm_p_max
                    n_bins_p = max(1, int((p_max_zone - p_min_zone) / interval))

                    max_rows = 4000 
                    if self._hm_persistent_grid.shape[0] > max_rows:
                        # Trova l'indice del prezzo corrente e prendi max_rows/2 sopra e sotto
                         current_p_idx = int((current_p - self._hm_p_min) / interval)
                         start_row = max(0, current_p_idx - max_rows // 2)
                         end_row = min(self._hm_persistent_grid.shape[0], start_row + max_rows)
    
                         self._hm_persistent_grid = self._hm_persistent_grid[start_row:end_row, :]
                         self._hm_p_min = self._hm_p_min + (start_row * interval)
                         self._hm_p_max = self._hm_p_min + (self._hm_persistent_grid.shape[0] * interval)
                   
                    # === AGGIUNTA COLONNE INCREMENTALE ===
                    p_min_zone = self._hm_p_min
                    p_max_zone = self._hm_p_max
                    n_bins_p = max(1, int((p_max_zone - p_min_zone) / interval))

                    # Seleziona i nuovi snapshot usando il tempo, non l'indice della lista
                    new_snapshots = [snap for snap in self.book_history if snap["ts"] > getattr(self, '_hm_last_processed_ts', 0)]

                    if new_snapshots:
                        last_col_idx = self._hm_persistent_grid.shape[1] - 1 if self._hm_persistent_grid.shape[1] > 0 else -1

                        for snap in new_snapshots:
                            t_idx = int(round((snap["ts"] - self._hm_start_ts) / t_interval))

                            # Se lo snapshot è più vecchio dell'inizio della griglia attuale, saltalo
                            if t_idx < 0:
                                self._hm_last_processed_ts = snap["ts"]
                                continue

                            # --- GESTIONE new_cols (Espansione orizzontale) ---
                            if t_idx > last_col_idx:
                                n_new_cols = t_idx - last_col_idx
                                if last_col_idx >= 0:
                                    last_col_data = self._hm_persistent_grid[:, last_col_idx:last_col_idx+1]
                                    new_cols = np.tile(last_col_data, (1, n_new_cols))
                                else:
                                    new_cols = np.zeros((n_bins_p, n_new_cols), dtype=float)

                                # Se l'espansione verticale ha cambiato n_bins_p, pad verticalmente
                                if new_cols.shape[0] < n_bins_p:
                                    vpad = np.zeros((n_bins_p - new_cols.shape[0], new_cols.shape[1]), dtype=float)
                                    new_cols = np.vstack([new_cols, vpad])
                                elif new_cols.shape[0] > n_bins_p:
                                    new_cols = new_cols[:n_bins_p, :]

                                self._hm_persistent_grid = np.hstack([self._hm_persistent_grid, new_cols])
                                last_col_idx = t_idx
                            # ----------------------------------------------------

                            # Aggiornamento volumi
                            if t_idx < self._hm_persistent_grid.shape[1]:
                                self._hm_persistent_grid[:, t_idx] = 0.0
                                all_levels = {**snap["bids"], **snap["asks"]}
                                for level, qty in all_levels.items():
                                    p_idx = int((level - p_min_zone) / interval)
                                    if 0 <= p_idx < n_bins_p:
                                        self._hm_persistent_grid[p_idx, t_idx] += qty

                            # Segna questo istante come elaborato per non rileggerlo mai più
                            self._hm_last_processed_ts = snap["ts"]

                    # === SLIDING WINDOW: taglia colonne in base al timeframe ===
                    # 1. Calcoliamo i secondi di una singola candela
                    tf_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}.get(self.current_tf, 3600)
                    
                    # 2. Calcoliamo quanti secondi vediamo in totale sul grafico
                    total_view_seconds = config.CANDLE_LIMIT * tf_seconds
                    
                    # 3. Quante colonne servono per riempire tutto lo schermo (1 colonna = t_interval secondi)
                    max_cols = int(total_view_seconds / t_interval)
                    max_cols = max(2000, min(30000, max_cols)) # Limiti di sicurezza RAM

                    current_cols = self._hm_persistent_grid.shape[1]
                    if current_cols > max_cols:
                        # ATTENZIONE: Calcoliamo le colonne rimosse PRIMA di tagliare l'array
                        cols_removed = current_cols - max_cols 
                        
                        self._hm_persistent_grid = self._hm_persistent_grid[:, -max_cols:]
                        # Spostiamo in avanti l'ancoraggio temporale
                        self._hm_start_ts += cols_removed * t_interval

                    # === NORMALIZZAZIONE (su copia per non alterare la griglia persistente) ===
                    vol_grid = self._hm_persistent_grid.copy()
                    
                    # --- NUOVA LOGICA A 3 FASCE ---
                    divisors = np.where(vol_grid > 500, 4000.0, 
                                        np.where(vol_grid > 200, 500.0, 200.0))
                    
                    vol_norm = np.clip(vol_grid / divisors, 0.0, 1.0)

                    n_bins_t = vol_norm.shape[1]
                    start_ts = self._hm_start_ts

                    heatmap_info = (
                        start_ts - t_interval/2, 
                        start_ts + (n_bins_t - 0.5) * t_interval,   
                        p_min_zone,      
                        p_max_zone,      
                        vol_norm
                    )

            # --- CLUSTER TRADES ---
            buy_t_data = ([], [], [])
            sell_t_data = ([], [], [])
            if temp_candles and self.trades_history:
                min_ts = temp_candles[0]['ts']
                visible_trades = [t for t in self.trades_history if t['ts'] >= min_ts]
                if visible_trades:
                    
                    # --- NUOVA LOGICA T_BUCKET ESPLICITA PER TIMEFRAME ---
                    t_buckets_sec = {
                        "1m": 4.0,     # Aggrega trade ogni 4 secondi
                        "5m": 10.0,    # Aggrega trade ogni 10 secondi
                        "15m": 30.0,   # Aggrega trade ogni 30 secondi
                        "1h": 60.0,    # Aggrega trade ogni 1 minuto
                        "4h": 240.0,   # Aggrega trade ogni 4 minuti
                        "1d": 960.0    # Aggrega trade ogni 16 minuti
                    }
                    # Prende il valore dal dizionario, o usa 60s come sicurezza
                    t_bucket = t_buckets_sec.get(self.current_tf, 60.0)
                    
                    p_bucket = 1.0  # Mantiene il raggruppamento di prezzo a $1
                    
                    current_min_delta = config.MIN_DELTA_BTC.get(self.current_tf, 10.0)
                    
                    clusters = {}
                    for t in visible_trades:
                        tb = round(t['ts'] / t_bucket) * t_bucket
                        pb = round(t['p'] / p_bucket) * p_bucket
                        key = (tb, pb)
                        if key not in clusters: clusters[key] = {"b": 0.0, "s": 0.0}
                        if t['buy']: clusters[key]["b"] += t['q']
                        else: clusters[key]["s"] += t['q']
                    
                    buy_ts, buy_p, buy_s = [], [], []
                    sell_ts, sell_p, sell_s = [], [], []
                    
                    for (tb, pb), v in clusters.items():
                        tot = v["b"] + v["s"]
                        delta = abs(v["b"] - v["s"])
                        
                        if tot == 0: continue
                        if delta < current_min_delta: continue
                            
                        if v["b"] >= v["s"]:
                            buy_ts.append(tb); buy_p.append(pb); buy_s.append(tot)
                        else:
                            sell_ts.append(tb); sell_p.append(pb); sell_s.append(tot)
                            
                    buy_t_data = (buy_ts, buy_p, buy_s)
                    sell_t_data = (sell_ts, sell_p, sell_s)

            # Aggiornamento atomico
            self.candles = temp_candles
            self.plot_data = {
                "heatmap": heatmap_info,
                "buy_trades": buy_t_data,
                "sell_trades": sell_t_data
            }
            
            # ============================================================
            # AGGIORNAMENTO BOT ANALYZER (con Trade Delta History)
            # ============================================================
            recent_trades = self.trades_history[-500:] if hasattr(self, 'trades_history') else []
            import bot_analyzer
            
            futures_price = getattr(self, 'current_price_line', None)
            
            # NUOVO: Passa trade_delta_history al bot analyzer
            bot_calc = bot_analyzer.get_live_probability(
                self.book_history, 
                recent_trades, 
                futures_price,
                calculate_levels=self.show_ai_levels,
                mode="LAB",
                trade_delta_history=getattr(self, 'trade_delta_history', None)
            )
            self.bot_current_calc = bot_calc

            # --- SALVATAGGIO STORICO DEL SEGNALE ---
            if not hasattr(self, 'bot_history') or (self.bot_history and len(self.bot_history[0]) < 6):
                self.bot_history = []
                
            direction = bot_calc.get("direction", "")
            prob_val = bot_calc.get("prob", 50.0)
            
            if "SHORT" in direction:
                raw_prob = 100 - prob_val
                bull_target = bot_calc.get("support", 0) 
                bear_target = bot_calc.get("target", 0)
                bull_target2 = bot_calc.get("support2", 0) 
                bear_target2 = bot_calc.get("target2", 0)
            elif "LONG" in direction:
                raw_prob = prob_val
                bull_target = bot_calc.get("target", 0)
                bear_target = bot_calc.get("support", 0)
                bull_target2 = bot_calc.get("target2", 0)
                bear_target2 = bot_calc.get("support2", 0)
            else:
                raw_prob = 50.0 
                bull_target = bot_calc.get("target", 0)
                bear_target = bot_calc.get("support", 0)
                bull_target2 = bot_calc.get("target2", 0)
                bear_target2 = bot_calc.get("support2", 0)

            # Ricerca Dinamica del Cluster per VOLUMI MAX
            pressure_val = 50.0
            current_p = getattr(self, 'current_price_line', 0) or 0
            if current_p > 0 and getattr(self, 'book', None):
                b_dict = self.book.get("bids", {})
                a_dict = self.book.get("asks", {})
                
                search_radius = 150.0
                window_size = 30.0
                
                valid_bids = {p: v for p, v in b_dict.items() if abs(current_p - p) <= search_radius and v > 0.001}
                valid_asks = {p: v for p, v in a_dict.items() if abs(current_p - p) <= search_radius and v > 0.001}
                
                all_levels = sorted(list(valid_bids.keys()) + list(valid_asks.keys()))
                
                best_tot_vol = 0
                best_b_vol = 0
                best_a_vol = 0
                
                for start_p in all_levels:
                    end_p = start_p + window_size
                    
                    b_vol = sum(v for p, v in valid_bids.items() if start_p <= p <= end_p)
                    a_vol = sum(v for p, v in valid_asks.items() if start_p <= p <= end_p)
                    
                    tot_vol = b_vol + a_vol
                    if tot_vol > best_tot_vol:
                        best_tot_vol = tot_vol
                        best_b_vol = b_vol
                        best_a_vol = a_vol
                        
                if best_tot_vol > 0:
                    raw_pressure = (best_b_vol / best_tot_vol) * 100.0  
                    
                    alpha = 0.15 
                    
                    if not hasattr(self, 'smooth_pressure_val'):
                        self.smooth_pressure_val = 50.0 
                    
                    self.smooth_pressure_val = (self.smooth_pressure_val * (1.0 - alpha)) + (raw_pressure * alpha)
                    pressure_val = max(0.0, min(100.0, self.smooth_pressure_val))
        
            current_ts = datetime.now(timezone.utc).timestamp()
            self.bot_history.append((current_ts, raw_prob, direction, bull_target, bear_target, pressure_val))    
            
            if len(self.bot_history) > 5000:
                self.bot_history = self.bot_history[-5000:]

            # --- CALCOLO DELTA EVOLUTIVI ---
            delta_ai_str = "Delta AI: --"
            delta_p_str = "Delta Pwr: --"
            delta_td_str = "TD: --"
            color_ai = config.COLOR_FG_DIM
            color_p = config.COLOR_FG_DIM
            color_td = config.COLOR_FG_DIM

            if hasattr(self, 'bot_history') and len(self.bot_history) > 5:
                now_ts = datetime.now(timezone.utc).timestamp()
                lookback_window = 420.0  # 7 minuti

                recent_data = [x for x in self.bot_history if (now_ts - x[0]) <= lookback_window]

                if len(recent_data) > 2:
                    current_ai = recent_data[-1][1]
                    current_pwr = recent_data[-1][5]

                    reference_window = recent_data[:min(10, len(recent_data))] 
                    start_ai = sum(x[1] for x in reference_window) / len(reference_window)
                    start_pwr = sum(x[5] for x in reference_window) / len(reference_window)

                    d_ai = current_ai - start_ai
                    color_ai = "#22c55e" if d_ai > 1.0 else ("#ef4444" if d_ai < -1.0 else config.COLOR_FG_DIM)
                    delta_ai_str = f"Delta AI: {d_ai:+.1f}%"

                    d_p = current_pwr - start_pwr
                    color_p = "#0dcad8" if d_p > 2.0 else ("#e014a3" if d_p < -2.0 else config.COLOR_FG_DIM)
                    delta_p_str = f"Delta Pwr: {d_p:+.1f}%"
                    
                    # NUOVO: Trade Delta info
                    td_current = bot_calc.get('trade_delta_current', 0.0)
                    color_td = "#22c55e" if td_current > 0 else "#ef4444" if td_current < 0 else config.COLOR_FG_DIM
                    delta_td_str = f"TD: {td_current:+.1f}"

            # Funzione interna per aggiornare la UI
            def update_bot_ui():
                if hasattr(self, 'lbl_bot_direction'):
                    self.lbl_bot_direction.config(text=bot_calc["direction"], fg=bot_calc["color"])
                    self.lbl_bot_prob.config(text=f"{bot_calc['prob']:.1f}%", fg=bot_calc["color"])
                    
                    if hasattr(self, 'lbl_bot_delta'):
                        self.lbl_bot_delta.config(text=delta_ai_str, fg=color_ai)
                    if hasattr(self, 'lbl_power_delta'):
                        self.lbl_power_delta.config(text=delta_p_str, fg=color_p)
                    if hasattr(self, 'lbl_trade_delta'):
                        self.lbl_trade_delta.config(text=delta_td_str, fg=color_td)
            
            self.after(0, update_bot_ui)
                
            # --- CALCOLO TARGET STORICI PONDERATI ---
            dense_bull, dense_bear = 0, 0
            if hasattr(self, 'bot_history') and len(self.bot_history) > 10:
                from collections import defaultdict
                b_size = 10.0
                bull_scores = defaultdict(float)
                bear_scores = defaultdict(float)
                
                now_ts = datetime.now(timezone.utc).timestamp()
                one_hour_sec = 3600.0
                
                recent_history = [x for x in self.bot_history if (now_ts - x[0]) <= one_hour_sec]
                
                total_len = len(recent_history)
                if total_len > 0:
                    for i, x in enumerate(recent_history):
                        weight = (i / total_len) ** 3
                        
                        if len(x) >= 5:
                            # Garantiamo retrocompatibilità con i vecchi dati salvati
                            b_t1 = x[3] if len(x) > 3 else 0
                            br_t1 = x[4] if len(x) > 4 else 0
                            b_t2 = x[6] if len(x) > 6 else 0
                            br_t2 = x[7] if len(x) > 7 else 0

                            # MEDIA PONDERATA BULL (LONG)
                            if b_t1 > 0:
                                # Se esiste T2, applica 70/30, altrimenti usa 100% T1 per non sballare la media con lo zero
                                val = (b_t1 * 0.7 + b_t2 * 0.3) if b_t2 > 0 else b_t1
                                lvl = round(val / b_size) * b_size
                                bull_scores[lvl] += weight
                            
                            # MEDIA PONDERATA BEAR (SHORT)
                            if br_t1 > 0:
                                val = (br_t1 * 0.7 + br_t2 * 0.3) if br_t2 > 0 else br_t1
                                lvl = round(val / b_size) * b_size
                                bear_scores[lvl] += weight

                    if bull_scores: dense_bull = max(bull_scores, key=bull_scores.get)
                    if bear_scores: dense_bear = max(bear_scores, key=bear_scores.get)

                self.dense_bull_val = dense_bull
                self.dense_bear_val = dense_bear

            # --- PASSAGGIO DATI ALL'ORDERBOOK ---
            ai_data = bot_calc if getattr(self, 'show_ai_levels', False) else None
            self.after(0, self.order_book_panel.update_book, 
                       self.book, 
                       getattr(self, 'current_price_line', None), 
                       ai_data,
                       dense_bull, 
                       dense_bear,
                       self.current_tf)
            
            self.after(0, self._redraw)
        except Exception as e:
            print(f"Errore aggiornamento: {e}")
        finally:
            self.is_updating = False
            
    def _toggle_ai_levels(self):
        self.show_ai_levels = not self.show_ai_levels
        
        if self.show_ai_levels:
            self.btn_toggle_ai.config(text="AI: ON", bg="#22c55e")
            if not self.is_updating:
                threading.Thread(target=self.update_data, daemon=True).start()
        else:
            self.btn_toggle_ai.config(text="AI: OFF", bg="#ef4444")
            if hasattr(self, 'bot_current_calc'):
                self.bot_current_calc['target'] = 0
                self.bot_current_calc['support'] = 0
        
        self._redraw()

    def _style_axes(self):
        for axis in (self.ax, self.ax_delta, getattr(self, 'ax_vp', None)):
            if axis is None: continue
            axis.tick_params(colors=config.COLOR_FG_DIM, labelsize=8)
            for spine in axis.spines.values(): spine.set_color(config.COLOR_BORDER)
            axis.grid(True, color=config.COLOR_BORDER, linewidth=0.3, alpha=0.5)

        # --- SPOSTA LA SCALA PREZZI A DESTRA ---
        self.ax.yaxis.tick_left()
        self.ax.yaxis.set_label_position("left")

        # --- STILE VOLUME PROFILE ---
        if hasattr(self, 'ax_vp'):
            # Accendiamo l'asse 'bottom' (X) e spegniamo l'asse 'left' (Y)
            self.ax_vp.tick_params(left=False, labelleft=False, bottom=True, labelbottom=True, colors=config.COLOR_FG_DIM, labelsize=7)
            
            # Accendiamo SOLO la griglia verticale per far capire la scala dei volumi
            self.ax_vp.grid(True, axis='x', color=config.COLOR_BORDER, linewidth=0.3, alpha=0.5)
            self.ax_vp.grid(False, axis='y')

    def _draw_heatmap(self):
        """
        Disegna l'heatmap. Se in modalita statica, usa la snapshot congelata.
        Se in modalita live, usa i dati correnti.
        """
        if self.heatmap_static_mode and self.frozen_heatmap is not None:
            # Modalita STATICA: disegna l'heatmap congelata
            t_left, t_right, p_bot, p_top = self.frozen_heatmap_bounds
            alpha = getattr(config, 'HEATMAP_FADE_ALPHA', 0.85)
            self.ax.imshow(self.frozen_heatmap, 
                           extent=[t_left, t_right, p_bot, p_top], 
                           cmap=CUSTOM_CMAP, 
                           aspect='auto', 
                           origin='lower', 
                           zorder=4.0, 
                           alpha=alpha, 
                           vmin=0.0, 
                           vmax=1.0, 
                           interpolation='nearest',
                           resample=False)
            # Indicatore visivo che l'heatmap e statica
            self.ax.text(0.02, 0.98, "[HEATMAP FROZEN]", 
                         transform=self.ax.transAxes,
                         color='#f59e0b', fontweight='bold', fontsize=7,
                         ha='left', va='top',
                         bbox=dict(facecolor=config.COLOR_BG, alpha=0.7, edgecolor='#f59e0b', linewidth=0.5, pad=2),
                         zorder=15)
        else:
            # Modalita LIVE: disegna normalmente
            h_data = self.plot_data.get("heatmap")
            if h_data:
                t_left, t_right, p_bot, p_top, vol_norm = h_data
                self.ax.imshow(vol_norm, 
                               extent=[t_left, t_right, p_bot, p_top], 
                               cmap=CUSTOM_CMAP, 
                               aspect='auto', 
                               origin='lower', 
                               zorder=3.51, 
                               alpha=0.8, 
                               vmin=0.0, 
                               vmax=1.0, 
                               interpolation='nearest',
                               resample=False)

    def _draw_candles(self):
        times = [c['ts'] for c in self.candles]
        dt = (times[1] - times[0]) if len(times) > 1 else 3600.0
        body_w = dt * 0.7
        
        # 1. Recuperiamo le coordinate esatte (i confini) dell'Heatmap
        has_hm = False
        p_bot, p_top, t_left, t_right = 0, 0, 0, 0
        
        if getattr(self, 'heatmap_static_mode', False) and getattr(self, 'frozen_heatmap_bounds', None):
            t_left, t_right, p_bot, p_top = self.frozen_heatmap_bounds
            has_hm = True
        else:
            h_data = self.plot_data.get("heatmap")
            if h_data:
                t_left, t_right, p_bot, p_top, _ = h_data
                has_hm = True

        for c in self.candles:
            is_bullish = c['c'] >= c['o']
            
            # 2. Controlliamo se la candela sta "galleggiando" sopra l'Heatmap.
            # Usiamo il prezzo di chiusura e il tempo per capire se è dentro i bordi.
            is_inside = False
            if has_hm:
                if p_bot <= c['c'] <= p_top and t_left <= c['ts'] <= t_right:
                    is_inside = True

            # 3. Assegniamo i colori dinamicamente
            if is_inside:
                # DENTRO L'HEATMAP: Usiamo il nero per creare contrasto con i colori accesi
                wick_color = "#000000"
                body_color = config.COLOR_CANDLE_UP if is_bullish else "#000000"
            else:
                # FUORI DALL'HEATMAP: Torniamo ai colori standard luminosi per vederle sul nero
                wick_color = config.COLOR_FG_DIM
                body_color = config.COLOR_CANDLE_UP if is_bullish else config.COLOR_CANDLE_DOWN
            
            # Disegno Wicks (Ombre)
            self.ax.plot([c['ts'], c['ts']], [c['l'], c['h']], color=wick_color, linewidth=1.5, zorder=12)
            
            # Disegno Corpi
            lo, hi = min(c['o'], c['c']), max(c['o'], c['c'])
            body_h = max(hi - lo, c['c'] * 0.0001)
            
            rect = mpatches.Rectangle((c['ts'] - body_w / 2, lo), body_w, body_h, 
                                      fill=True, color=body_color, zorder=13)
            self.ax.add_patch(rect)
    
    def _draw_moving_average(self):
        """
        Disegna una Media Mobile Semplice (SMA) dinamica.
        Il numero di periodi cambia automaticamente in base al timeframe.
        """
        if not self.candles:
            return

        # 1. Configurazione dinamica dei periodi richiesti
        ma_periods = {
            "1m": 60,
            "5m": 12,
            "15m": 96,
            "1h": 24,
            "4h": 42,
            "1d": 30
        }

        # 2. Ottieni il periodo per il timeframe attuale
        period = ma_periods.get(self.current_tf)
        
        # Se non c'è un periodo definito o non abbiamo abbastanza candele, esci
        if not period or len(self.candles) < period:
            return

        # 3. Estrai i prezzi di chiusura e i timestamp
        times = [c['ts'] for c in self.candles]
        closes = [c['c'] for c in self.candles]
        
        # 4. Calcolo veloce della media mobile usando numpy
        weights = np.ones(period) / period
        sma = np.convolve(closes, weights, mode='valid')
        
        # 5. Allinea i timestamp (la media inizia dopo 'period' candele)
        sma_times = times[period - 1:]
        
        # 6. Disegna la linea (Z-order 9 per stare sopra le candele ma sotto i cluster)
        self.ax.plot(sma_times, sma, color="#facc15", linewidth=1.8, zorder=9, label=f"MA {period}")

    def _draw_trades(self):
        """
        Disegna i cluster di trades con dimensioni coerenti alla legenda.
        Utilizza _get_cluster_size per garantire coerenza perfetta.
        """
        if not getattr(self, 'show_clusters', True): return
        
        # Usa la scala cache per coerenza frame-to-frame
        scale = self._current_cluster_scale
        factor = config.CLUSTER_SIZE_FACTOR * scale

        buy_ts, buy_p, buy_vols = self.plot_data["buy_trades"]
        sell_ts, sell_p, sell_vols = self.plot_data["sell_trades"]
        
        # Calcola dimensioni usando la funzione centralizzata
        buy_sizes = [self._get_cluster_size(v) for v in buy_vols]
        sell_sizes = [self._get_cluster_size(v) for v in sell_vols]
        
        if buy_ts:
            self.ax.scatter(buy_ts, buy_p, s=buy_sizes, c=config.COLOR_TRADE_BUY, 
                            alpha=0.6, edgecolors="#ffffff", linewidths=0.6, zorder=3.6)
        if sell_ts:
            self.ax.scatter(sell_ts, sell_p, s=sell_sizes, c=config.COLOR_TRADE_SELL, 
                            alpha=0.6, edgecolors="#ffffff", linewidths=0.6, zorder=3.6)
    
    def _draw_volume_profile(self):
        """
        Disegna il Volume Profile a sinistra. Usa solo i trade dell'area 
        attualmente visibile (VRVP). I bucket sono di 10$ in 10$.
        """
        if not self.trades_history or not self.candles:
            return

        # 1. Determina l'area temporale visibile (VRVP dinamico)
        if self.is_zoomed:
            t_min, t_max = self.ax.get_xlim()
        else:
            times = [c['ts'] for c in self.candles]
            t_min = times[0]
            t_max = times[-1] + ((times[1]-times[0]) * 8 if len(times)>1 else 3600)

        # 2. Filtra solo i trades nel range visibile
        visible_trades = [t for t in self.trades_history if t_min <= t['ts'] <= t_max]
        if not visible_trades:
            return

        bucket_size = 10.0
        vp_buy = {}
        vp_sell = {}

        # 3. Aggrega i volumi di trade per bucket (fasce da 10$)
        for t in visible_trades:
            p_bucket = round(t['p'] / bucket_size) * bucket_size
            if t['buy']:
                vp_buy[p_bucket] = vp_buy.get(p_bucket, 0) + t['q']
            else:
                vp_sell[p_bucket] = vp_sell.get(p_bucket, 0) + t['q']

        all_prices = sorted(set(vp_buy.keys()) | set(vp_sell.keys()))
        if not all_prices: return

        prices = np.array(all_prices)
        buys = np.array([vp_buy.get(p, 0) for p in prices])
        sells = np.array([vp_sell.get(p, 0) for p in prices])

        # 4. Disegna gli istogrammi impilati (Buy = Colore Buy, Sell = Colore Sell)
        c_buy = getattr(config, 'COLOR_TRADE_BUY', "#22c55e")
        c_sell = getattr(config, 'COLOR_TRADE_SELL', "#ef4444")
        
        # Disegno delle barre
        self.ax_vp.barh(prices, buys, height=bucket_size*0.8, color=c_buy, alpha=0.5, align='center', edgecolor='none')
        self.ax_vp.barh(prices, sells, height=bucket_size*0.8, left=buys, color=c_sell, alpha=0.5, align='center', edgecolor='none')

        # 5. LIMITI DELL'ASSE X
        max_vol = (buys + sells).max() if len(prices) > 0 else 1
        # Margine generoso (1.3) per fare spazio al testo dei volumi
        self.ax_vp.set_xlim(0, max_vol * 1.3) 

        
    def _draw_legend(self):
        """
        Disegna la legenda con dimensioni coerenti ai cluster reali.
        Utilizza ESATTAMENTE la stessa formula di _draw_trades.
        """
        # Usa la stessa identica scala dei cluster
        scale = self._current_cluster_scale
        
        # --- NUOVA LOGICA LEGENDA DINAMICA PER TIMEFRAME ---
        # Definiamo i valori di riferimento in base alla durata della candela
        if self.current_tf in ["1m", "5m", "15m"]:
            reference_vols = [100, 1000]
        else:
            reference_vols = [1000, 10000]
        
        handles, labels = [], []
        
        for v in reference_vols:
            # Utilizza la funzione centralizzata per garantire coerenza millimetrica
            sz = self._get_cluster_size(v)
            
            h = self.ax.scatter([], [], s=sz, c=config.COLOR_FG_MUTED, 
                                alpha=0.6, edgecolors="#ffffff", linewidths=0.6)
            handles.append(h)
            labels.append(f"{v} BTC")
            
        leg = self.ax.legend(handles, labels, title="Cluster Scale (BTC)",
                             loc="upper left", frameon=True, fontsize=7,
                             labelspacing=1.5, borderpad=1.5, labelcolor="#a411ae",
                             facecolor=config.COLOR_BG_PANEL, edgecolor=config.COLOR_BORDER)
        
        leg.get_title().set_color(config.COLOR_FG_DIM)
        leg.get_title().set_fontweight("bold")

    def _draw_delta(self):
        if not self.delta_history: return
        
        times = [c['ts'] for c in self.candles]
        if not times: return
        start_ts = times[0]
        
        valid_delta = [d for d in self.delta_history if d[0] >= start_ts]
        if not valid_delta: return
        
        d_ts = np.array([d[0] for d in valid_delta])
        raw_vals = np.array([d[1] for d in valid_delta])
        
        d_vals = raw_vals - self.absolute_baseline

        self.ax_delta.axhline(0, color=config.COLOR_FG_DIM, linewidth=1.2, linestyle="--")
        
        self.ax_delta.fill_between(d_ts, 0, d_vals, where=(d_vals >= 0), 
                                   facecolor= "#0db30d", alpha=0.8, interpolate=True)
        self.ax_delta.fill_between(d_ts, 0, d_vals, where=(d_vals < 0), 
                                   facecolor="#c11717", alpha=0.8, interpolate=True)

    def _finalize_delta_ylim(self):
        """
        Aggiusta i limiti Y del pannello delta in base SOLO ai dati visibili
        nel range X attuale. Impedisce la deformazione quando si zoomma.
        """
        if not self.delta_history or self.absolute_baseline is None:
            return
        
        # Leggi il range X attuale (dopo eventuali zoom/pan)
        x_min, x_max = self.ax.get_xlim()
        
        # Filtra i dati delta nel range X visibile + un piccolo margine
        margin = (x_max - x_min) * 0.05
        visible = [d for d in self.delta_history 
                   if (x_min - margin) <= d[0] <= (x_max + margin)]
        
        if len(visible) < 2:
            return
        
        # Calcola i valori delta (con baseline sottratta) per i punti visibili
        d_vals = np.array([d[1] - self.absolute_baseline for d in visible])
        
        # Trova il massimo assoluto con 15% di padding
        y_abs_max = max(abs(d_vals.min()), abs(d_vals.max()))
        
        if y_abs_max > 0:
            y_abs_max *= 1.15
        else:
            y_abs_max = 1.0  # Default per evitare range nullo
        
        # Imposta i limiti Y del delta in modo simmetrico attorno allo zero
        self.ax_delta.set_ylim(-y_abs_max, y_abs_max)

    def _format_axes(self):
        times = [c['ts'] for c in self.candles]
        if not times: return
        dt = (times[1] - times[0]) if len(times) > 1 else 3600.0
        spazio_destra = dt * 8 
        
        self.ax.set_xlim(times[0] - dt * 0.5, times[-1] + spazio_destra)
        
        # --- NUOVA LOGICA STEP DINAMICO PER LE ASCISSE ---
        # Definiamo quante candele saltare per ottenere l'intervallo richiesto
        mapping_step = {
            "1m": 5,    # 1m * 5 = 5 minuti
            "5m": 6,    # 5m * 6 = 30 minuti
            "15m": 4,   # 15m * 4 = 60 minuti
            "1h": 12,    # 1h * 12 = 12 ore
            "4h": 12,    # 4h * 12 = 48 ore
            "1d": 7     # 1d * 7 = 1 settimana
        }
        
        # Ottiene lo step per il timeframe attuale (default 8 se non trovato)
        step = mapping_step.get(self.current_tf, 8)
        
        # Genera i timestamp dei tick usando lo step calcolato
        tick_ts = times[::step]

        # Formato data dinamico (già presente nel tuo codice)
        if self.current_tf == "1d":
            fmt = "|%d/%m|"
        elif self.current_tf == "4h":
            fmt = "|%d/%m|"
        elif self.current_tf == "1h":
            fmt = "|%d/%m %H|"
        else:
            fmt = "|%H:%M|"
            
        
        tick_lbl = [datetime.fromtimestamp(t).strftime(fmt) for t in tick_ts]
        
        self.ax.tick_params(labelbottom=False) 
        
        self.ax_delta.set_xticks(tick_ts)
        self.ax_delta.set_xticklabels(tick_lbl, color=config.COLOR_FG_DIM)
        
        self.ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
        self.ax_delta.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{'+' if v > 0 else ''}{v:,.0f}"))

        # --- NUOVO: Formattazione scala Volume Profile ---
        if hasattr(self, 'ax_vp'):
            # Trasforma 1500 in 1.5K, 500 resta 500
            self.ax_vp.xaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v/1000:.1f}K" if v >= 1000 else f"{v:.0f}"))

    def _trigger_ai_report(self):
        """Apre il pannello delle preferenze prima di lanciare l'AI"""
        if not hasattr(self, 'book') or not self.book: return

        pref_win = tk.Toplevel(self)
        pref_win.title("Preferenze Report AI")
        pref_win.geometry("380x530")  # Finestra più alta per far spazio ai nuovi tasti
        pref_win.configure(bg=config.COLOR_BG_PANEL)
        pref_win.transient(self.winfo_toplevel())
        pref_win.grab_set()

        tk.Label(pref_win, text="Configura Analisi AI", bg=config.COLOR_BG_PANEL, 
                 fg=config.COLOR_FG, font=(config.FONT_FAMILY, 12, "bold")).pack(pady=15)

        horizon_var = tk.StringVar(value="Scalping (1m - 15m)")
        style_var = tk.StringVar(value="Operativo (Diretto e Veloce)")
        signal_var = tk.StringVar(value="Live (Algoritmo Attuale)") # Variabile per il segnale
        
        tk.Label(pref_win, text="Orizzonte Operativo:", bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9)).pack(anchor="w", padx=20)
        for opt in ["Scalping (1m - 15m)", "Intraday (1h - 4h)", "Swing (1D+)"]:
            tk.Radiobutton(pref_win, text=opt, variable=horizon_var, value=opt, 
                           bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG, selectcolor=config.COLOR_BG, 
                           activebackground=config.COLOR_BG_PANEL, activeforeground="white").pack(anchor="w", padx=30, pady=2)

        tk.Label(pref_win, text="\nStile del Report:", bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9)).pack(anchor="w", padx=20)
        for opt in ["Operativo (Diretto e Veloce)", "Analitico (Spiegazione Estesa)"]:
            tk.Radiobutton(pref_win, text=opt, variable=style_var, value=opt, 
                           bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG, selectcolor=config.COLOR_BG,
                           activebackground=config.COLOR_BG_PANEL, activeforeground="white").pack(anchor="w", padx=30, pady=2)

        # --- NUOVA SEZIONE: DIREZIONE DEL SEGNALE ---
        tk.Label(pref_win, text="\nSegnale da Analizzare:", bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG_DIM, font=(config.FONT_FAMILY, 9)).pack(anchor="w", padx=20)
        for opt in ["Live (Algoritmo Attuale)", "Ultimo LONG", "Ultimo SHORT", "Ultimo NEUTRALE"]:
            tk.Radiobutton(pref_win, text=opt, variable=signal_var, value=opt, 
                           bg=config.COLOR_BG_PANEL, fg=config.COLOR_FG, selectcolor=config.COLOR_BG,
                           activebackground=config.COLOR_BG_PANEL, activeforeground="white").pack(anchor="w", padx=30, pady=2)

        def start_report():
            prefs = {
                "horizon": horizon_var.get(),
                "style": style_var.get(),
                "signal_focus": signal_var.get() # Salviamo la scelta
            }
            pref_win.destroy()
            self._run_ai_report(prefs)

        tk.Button(pref_win, text="Genera Report", bg="#4f46e5", fg="white", 
                  font=(config.FONT_FAMILY, 10, "bold"), relief=tk.FLAT, cursor="hand2", 
                  command=start_report).pack(pady=25, fill=tk.X, padx=40)

    def _run_ai_report(self, prefs):
        """Esegue il report effettivo"""
        self.btn_ai.config(text="Generazione in corso...", state=tk.DISABLED, bg=config.COLOR_FG_DIM)
        
        current_book = {"bids": self.book.get("bids", {}).copy(), "asks": self.book.get("asks", {}).copy()}
        current_trades = self.trades_history[-1000:].copy() if hasattr(self, 'trades_history') else []
        
        # Facciamo una COPIA profonda dei dati live per non alterare la UI
        bot_calc = getattr(self, 'bot_current_calc', {}).copy()
        
        # --- NUOVO: LOGICA DI RICERCA STORICO ---
        signal_focus = prefs.get("signal_focus", "Live (Algoritmo Attuale)")
        
        if signal_focus != "Live (Algoritmo Attuale)" and hasattr(self, 'bot_history'):
            search_term = signal_focus.replace("Ultimo ", "").strip() # Diventa "LONG", "SHORT" o "NEUTRALE"
            found = False
            
            # Cicliamo al contrario (dal più recente al più vecchio)
            for h in reversed(self.bot_history):
                # Formato storico: (ts, prob, direction, bull_target, bear_target, pressure_val)
                if h[2] == search_term:
                    bot_calc["direction"] = h[2]
                    bot_calc["prob"] = h[1]
                    
                    # Riassegniamo i target rispettando l'inversione LONG/SHORT
                    if search_term == "LONG" or search_term == "NEUTRALE":
                        bot_calc["target"] = h[3]  # Upside target
                        bot_calc["support"] = h[4] # Downside stop
                    elif search_term == "SHORT":
                        bot_calc["target"] = h[4]  # Downside target (Per lo short il target è giù)
                        bot_calc["support"] = h[3] # Upside stop
                        
                    found = True
                    break
            
            if not found:
                bot_calc["direction"] = f"{search_term} (Non trovato, uso Live)"

        current_p = getattr(self, 'current_price_line', 0) or 0
        report_id = None
        
        if current_p > 0:
            self.report_counter += 1
            report_id = self.report_counter
            self.report_markers[report_id] = {
                'time': datetime.now(timezone.utc).timestamp(),
                'price': current_p,
                'direction': bot_calc.get("direction", "")
            }
            self._redraw()

        top = tk.Toplevel(self)
        titolo_finestra = f"Analisi AI #{report_id} - {prefs['horizon']}" if report_id else f"Analisi AI - {prefs['horizon']}"
        top.title(titolo_finestra)
        top.geometry("700x800")
        top.configure(bg=config.COLOR_BG_PANEL)
        
        txt = tk.Text(top, bg=config.COLOR_BG, fg=config.COLOR_FG, font=("Consolas", 10), wrap=tk.WORD, padx=10, pady=10)
        txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        is_active = [True]

        def on_report_close():
            is_active[0] = False 
            if report_id is not None and report_id in self.report_markers:
                del self.report_markers[report_id] 
                
            if self.winfo_exists():
                self.btn_ai.config(text="Genera Report AI", state=tk.NORMAL, bg="#4f46e5")
            self._redraw()
            top.destroy()

        top.protocol("WM_DELETE_WINDOW", on_report_close)
        
        def append_text(word):
            if not is_active[0]:
                raise InterruptedError("Processo interrotto dall'utente")
            if top.winfo_exists() and txt.winfo_exists():
                try:
                    self.after(0, lambda: txt.insert(tk.END, word) if txt.winfo_exists() else None)
                    self.after(0, lambda: txt.see(tk.END) if txt.winfo_exists() else None)
                except: pass
            
        import bot_analyzer

        def run_bot():
            try:
                analysis_data = bot_analyzer.generate_numerical_analysis(
                    "BTC/USDT", current_book, current_trades, bot_calc
                )
                bot_analyzer.get_ai_report(analysis_data, append_text, prefs)
            except InterruptedError:
                pass
            finally:
                if self.winfo_exists() and is_active[0]:
                    self.after(0, lambda: self.btn_ai.config(
                        text="Genera Report AI", state=tk.NORMAL, bg="#4f46e5"
                    ))

        threading.Thread(target=run_bot, daemon=True).start()

    def _show_bot_history(self):
        """Mostra un grafico a comparsa che si aggiorna in tempo reale"""
        if not hasattr(self, 'bot_history') or len(self.bot_history) < 2:
            return
            
        top = tk.Toplevel(self)
        top.title("Evoluzione Segnale AI (Live)")
        top.geometry("700x500")
        top.configure(bg=config.COLOR_BG)
        
        stats_frame = tk.Frame(top, bg=config.COLOR_BG_TOOLBAR, height=40)
        stats_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(10, 0))
        
        lbl_long_target = tk.Label(stats_frame, text="Bull Target piu denso: ---", 
                                   bg=config.COLOR_BG_TOOLBAR, fg="#22c55e", font=(config.FONT_FAMILY, 10, "bold"))
        lbl_long_target.pack(side=tk.LEFT, padx=15, pady=10)
        
        lbl_short_target = tk.Label(stats_frame, text="Bear Target piu denso: ---", 
                                    bg=config.COLOR_BG_TOOLBAR, fg="#ef4444", font=(config.FONT_FAMILY, 10, "bold"))
        lbl_short_target.pack(side=tk.RIGHT, padx=15, pady=10)

        fig = Figure(figsize=(8, 4), facecolor=config.COLOR_BG)
        ax = fig.add_subplot(111)
        
        from matplotlib.backends.backend_tkagg import NavigationToolbar2Tk
        canvas = FigureCanvasTkAgg(fig, master=top)
        
        toolbar_frame = tk.Frame(top, bg=config.COLOR_BG_TOOLBAR)
        toolbar_frame.pack(side=tk.BOTTOM, fill=tk.X)
        toolbar = NavigationToolbar2Tk(canvas, toolbar_frame)
        toolbar.update()
        toolbar.config(background=config.COLOR_BG_TOOLBAR)
        for button in toolbar.winfo_children():
            button.config(background=config.COLOR_BG_TOOLBAR)
            
        canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=10)

        def update_plot():
            if not top.winfo_exists(): return
            
            is_zoomed = toolbar.mode != "" or toolbar._nav_stack._pos > 0
            if is_zoomed:
                old_xlim = ax.get_xlim()
                old_ylim = ax.get_ylim()

            ax.clear()
            ax.set_facecolor(config.COLOR_BG)
            data = list(self.bot_history)
            
            from collections import defaultdict
            bucket_size = 10.0 
            current_p = getattr(self, 'current_price_line', 0) or 0
            
            now_ts = datetime.now(timezone.utc).timestamp()
            one_hour_sec = 3600.0
            
            recent_data = [x for x in data if (now_ts - x[0]) <= one_hour_sec]
            
            bull_scores = defaultdict(float)
            bear_scores = defaultdict(float)
            total_len = len(recent_data)
            
            if total_len > 0:
                for i, x in enumerate(recent_data):
                    weight = (i / total_len) ** 3
                    if len(x) >= 5:
                        if x[3] > 0: 
                            bull_scores[round(x[3]/bucket_size)*bucket_size] += weight
                        if x[4] > 0: 
                            bear_scores[round(x[4]/bucket_size)*bucket_size] += weight

            if current_p > 0:
                valid_bull = {k: v for k, v in bull_scores.items() if k > current_p}
                valid_bear = {k: v for k, v in bear_scores.items() if k < current_p}
            else:
                valid_bull = bull_scores
                valid_bear = bear_scores

            if valid_bull:
                best_bull = max(valid_bull, key=valid_bull.get)
                lbl_long_target.config(text=f"Bull Target piu denso: ${best_bull:,.0f}")
            else:
                lbl_long_target.config(text="Bull Target piu denso: ---")
                
            if valid_bear:
                best_bear = max(valid_bear, key=valid_bear.get)
                lbl_short_target.config(text=f"Bear Target piu denso: ${best_bear:,.0f}")
            else:
                lbl_short_target.config(text="Bear Target piu denso: ---")
            
            times = [datetime.fromtimestamp(x[0]) for x in data]
            probs = [x[1] for x in data]
            probs_array = np.array(probs)
            
            pressures = [x[5] if len(x) > 5 else 50.0 for x in data]
            
            ax.plot(times, probs, color="#e8e8ed", linewidth=1.5, zorder=5, label="Probabilita AI")
            ax.plot(times, pressures, color="#fcd34d", linewidth=1.2, linestyle=":", zorder=4, label="Pressione Book")
            
            ax.legend(loc="upper left", facecolor=config.COLOR_BG_PANEL, edgecolor=config.COLOR_BORDER, labelcolor=config.COLOR_FG, fontsize=8, framealpha=0.8)
            
            ax.axhline(60, color="#22c55e", linestyle="--", alpha=0.4, zorder=2)
            ax.axhline(40, color="#ef4444", linestyle="--", alpha=0.4, zorder=2)
            ax.axhline(50, color="#f59e0b", linestyle="-", alpha=0.2, zorder=1)
            
            ax.fill_between(times, 60, probs_array, where=(probs_array >= 60), facecolor="#22c55e", alpha=0.2, interpolate=True)
            ax.fill_between(times, probs_array, 40, where=(probs_array <= 40), facecolor="#ef4444", alpha=0.2, interpolate=True)
            
            if is_zoomed:
                ax.set_xlim(old_xlim)
                ax.set_ylim(old_ylim)
            else:
                ax.set_ylim(0, 100)
                if len(times) > 0:
                    import datetime as dt_module
                    t_first = times[0]
                    t_last = times[-1]
                    window_td = dt_module.timedelta(seconds=300)
                    if (t_last - t_first) < window_td:
                        ax.set_xlim(t_first, t_first + window_td)
                    else:
                        ax.set_xlim(t_last - window_td, t_last)
                
            ax.set_yticks([10, 30, 50, 70, 90])
            ax.set_yticklabels(["Forte Short", "Short", "Neutrale", "Long", "Forte Long"], color=config.COLOR_FG_DIM, fontsize=8)
            
            import matplotlib.dates as mdates
            ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
            
            ax.tick_params(colors=config.COLOR_FG_DIM, labelsize=8)
            for spine in ax.spines.values(): spine.set_color(config.COLOR_BORDER)
            ax.grid(True, color=config.COLOR_BORDER, linewidth=0.3, alpha=0.3)
            
            fig.tight_layout()
            canvas.draw()
            top.after(3000, update_plot)

        update_plot()

    def _show_trade_delta_history(self):
        """Mostra il grafico a comparsa della Pressione Trade (Ultimi 7m Ponderati)"""
        if not hasattr(self, 'trade_delta_history') or len(self.trade_delta_history) < 2:
            return
            
        top = tk.Toplevel(self)
        top.title("Pressione Aggressiva Trades (7m Ponderati)")
        top.geometry("700x400")
        top.configure(bg=config.COLOR_BG)
        
        header_frame = tk.Frame(top, bg=config.COLOR_BG_TOOLBAR, height=40)
        header_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(10, 0))
        
        lbl_info = tk.Label(header_frame, text="Delta Volumi Reali (Pesato per vicinanza temporale)", 
                            bg=config.COLOR_BG_TOOLBAR, fg=config.COLOR_FG, font=(config.FONT_FAMILY, 10, "bold"))
        lbl_info.pack(side=tk.LEFT, padx=15, pady=10)
        
        lbl_current_val = tk.Label(header_frame, text="Delta: ---", 
                                   bg=config.COLOR_BG_TOOLBAR, fg=config.COLOR_FG, font=(config.FONT_FAMILY, 10, "bold"))
        lbl_current_val.pack(side=tk.RIGHT, padx=15, pady=10)

        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        import matplotlib.dates as mdates
        
        fig = Figure(figsize=(8, 4), facecolor=config.COLOR_BG)
        ax = fig.add_subplot(111)
        
        canvas = FigureCanvasTkAgg(fig, master=top)
        
        toolbar_frame = tk.Frame(top, bg=config.COLOR_BG_TOOLBAR)
        toolbar_frame.pack(side=tk.BOTTOM, fill=tk.X)
        toolbar = NavigationToolbar2Tk(canvas, toolbar_frame)
        toolbar.update()
        toolbar.config(background=config.COLOR_BG_TOOLBAR)
        for button in toolbar.winfo_children():
            button.config(background=config.COLOR_BG_TOOLBAR)
            
        canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=10)

        def update_plot():
            if not top.winfo_exists(): return
            
            is_zoomed = toolbar.mode != "" or toolbar._nav_stack._pos > 0
            if is_zoomed:
                old_xlim = ax.get_xlim()
                old_ylim = ax.get_ylim()

            ax.clear()
            ax.set_facecolor(config.COLOR_BG)
            
            data = list(self.trade_delta_history)
            if not data:
                top.after(1000, update_plot)
                return
                
            from datetime import timezone
            times = [datetime.fromtimestamp(x[0]) for x in data]
            deltas = [x[1] for x in data]
            
            current_delta = deltas[-1]
            color_lbl = "#22c55e" if current_delta > 0 else "#ef4444"
            lbl_current_val.config(text=f"Forza Relativa: {current_delta:+.2f} BTC", fg=color_lbl)
            
            ax.plot(times, deltas, color=config.COLOR_FG, linewidth=1.2, zorder=5)
            ax.axhline(0, color=config.COLOR_FG_DIM, linestyle="--", linewidth=1.0, zorder=2)
            
            deltas_array = np.array(deltas)
            ax.fill_between(times, 0, deltas_array, where=(deltas_array >= 0), facecolor="#22c55e", alpha=0.3, interpolate=True, zorder=3)
            ax.fill_between(times, 0, deltas_array, where=(deltas_array < 0), facecolor="#ef4444", alpha=0.3, interpolate=True, zorder=3)
            
            if is_zoomed:
                ax.set_xlim(old_xlim)
                ax.set_ylim(old_ylim)
            else:
                if len(times) > 0:
                    import datetime as dt_module
                    t_first = times[0]
                    t_last = times[-1]
                    window_td = dt_module.timedelta(minutes=15)
                    if (t_last - t_first) < window_td:
                        ax.set_xlim(t_first, t_first + window_td)
                    else:
                        ax.set_xlim(t_last - window_td, t_last)
                        
                    visible_deltas = [d for t, d in zip(times, deltas) if t >= (t_last - window_td)]
                    if visible_deltas:
                        y_max = max(abs(min(visible_deltas)), abs(max(visible_deltas))) * 1.2
                        if y_max < 1: y_max = 1.0
                        ax.set_ylim(-y_max, y_max)
                
            ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
            ax.tick_params(colors=config.COLOR_FG_DIM, labelsize=8)
            for spine in ax.spines.values(): spine.set_color(config.COLOR_BORDER)
            ax.grid(True, color=config.COLOR_BORDER, linewidth=0.3, alpha=0.3)
            
            fig.tight_layout()
            canvas.draw()
            top.after(3000, update_plot)

        update_plot()
