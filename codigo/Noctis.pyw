"""Abre o Noctis (sem console). Duplo clique neste arquivo."""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from noctis.app import main
    main()
except Exception:
    erro = traceback.format_exc()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "erro.log"), "w", encoding="utf-8") as f:
        f.write(erro)
    import tkinter.messagebox
    tkinter.messagebox.showerror("Noctis", "Erro ao iniciar:\n\n" + erro[-1500:])
