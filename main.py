# main.py
import tkinter as tk
import config
from chart_widget import BTCChart

if __name__ == "__main__":
    root = tk.Tk()
    root.title(config.WINDOW_TITLE)
    root.geometry(config.WINDOW_SIZE)
    root.configure(bg=config.COLOR_BG)
    
    app = BTCChart(root)
    app.pack(fill=tk.BOTH, expand=True)
    
    root.mainloop()
