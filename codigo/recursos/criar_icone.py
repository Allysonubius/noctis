"""Desenha o ícone do Noctis (lua crescente sobre a noite) e salva noctis.ico.
Uso: py criar_icone.py"""
import os
import struct

import cv2
import numpy as np

PASTA = os.path.dirname(os.path.abspath(__file__))
TAMANHOS = (16, 24, 32, 48, 64, 128, 256)


def desenhar(t=1024):
    """Desenho em alta resolução (BGRA) para reduzir com qualidade."""
    fundo = np.zeros((t, t), np.uint8)
    m, r = int(t * 0.03), int(t * 0.22)                       # margem e raio dos cantos
    cv2.rectangle(fundo, (m + r, m), (t - m - r, t - m), 255, -1)
    cv2.rectangle(fundo, (m, m + r), (t - m, t - m - r), 255, -1)
    for cx in (m + r, t - m - r):
        for cy in (m + r, t - m - r):
            cv2.circle(fundo, (cx, cy), r, 255, -1, cv2.LINE_AA)
    img = np.zeros((t, t, 4), np.uint8)
    grad = np.linspace(0, 1, t)[:, None]
    for c, (a, b) in enumerate(((78, 32), (48, 20), (36, 15))):   # B, G, R
        img[:, :, c] = (a + (b - a) * grad).astype(np.uint8)
    # lua: círculo claro menos um círculo deslocado
    lua = np.zeros((t, t), np.uint8)
    cv2.circle(lua, (int(t * 0.47), int(t * 0.53)), int(t * 0.33), 255, -1, cv2.LINE_AA)
    cv2.circle(lua, (int(t * 0.62), int(t * 0.40)), int(t * 0.28), 0, -1, cv2.LINE_AA)
    k = (lua / 255.0)[:, :, None]
    img[:, :, :3] = (img[:, :, :3] * (1 - k) + np.array([138, 208, 236]) * k).astype(np.uint8)
    img[:, :, 3] = fundo
    return img


def salvar_ico(caminho, base):
    """ICO com entradas PNG (formato aceito pelo Windows Vista+)."""
    pngs = []
    for s in TAMANHOS:
        im = cv2.resize(base, (s, s), interpolation=cv2.INTER_AREA)
        pngs.append(cv2.imencode(".png", im)[1].tobytes())
    cab = struct.pack("<HHH", 0, 1, len(pngs))
    desloc = 6 + 16 * len(pngs)
    entradas, dados = b"", b""
    for s, png in zip(TAMANHOS, pngs):
        entradas += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(png), desloc + len(dados))
        dados += png
    with open(caminho, "wb") as f:
        f.write(cab + entradas + dados)


if __name__ == "__main__":
    salvar_ico(os.path.join(PASTA, "noctis.ico"), desenhar())
    print("noctis.ico gerado")
