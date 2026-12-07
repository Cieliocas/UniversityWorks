"""Funções de desenho usadas pelos scripts e pelas figuras do relatório."""

import cv2
import numpy as np

from . import config

# Cores por classe (RGB) — as mesmas no relatório e na apresentação.
# Paleta validada para daltonismo (ΔE entre classes vizinhas) e sempre
# acompanhada de rótulo de texto — a cor nunca é a única pista.
CORES = {
    "5c": (184, 90, 42),     # cobre
    "10c": (217, 161, 0),    # dourado claro
    "25c": (134, 105, 15),   # dourado escuro
    "50c": (61, 130, 196),   # azul-aço (prateada)
    "1R": (181, 69, 155),    # magenta (bicolor)
}
HEX = {c: "#%02X%02X%02X" % v for c, v in CORES.items()}
NOMES = {"5c": "5 centavos", "10c": "10 centavos", "25c": "25 centavos",
         "50c": "50 centavos", "1R": "1 real"}
ROTULO_CURTO = {"5c": "5c", "10c": "10c", "25c": "25c", "50c": "50c", "1R": "R$1"}


def bgr(rgb):
    return tuple(int(c) for c in rgb[::-1])


def cor_texto(rgb):
    """Texto escuro sobre fundos claros, branco sobre fundos escuros (BGR)."""
    lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return (51, 51, 51) if lum > 150 else (255, 255, 255)


def anotar(img, moedas, total=None, espessura=3, escala_fonte=0.6, fator=1.0):
    """Desenha o círculo e o valor de cada moeda e, opcionalmente, o total.

    `fator` amplia traços e textos (ex.: 4 para anotar a foto em resolução
    cheia com moedas detectadas na escala de trabalho multiplicadas por 4)."""
    out = img.copy()
    esp, fonte = max(1, round(espessura * fator)), escala_fonte * fator
    traco, px, py = max(1, round(2 * fator)), round(4 * fator), round(5 * fator)
    for d in moedas:
        c = bgr(CORES[d["classe"]])
        x, y, r = int(round(d["cx"])), int(round(d["cy"])), int(round(d["r"]))
        cv2.circle(out, (x, y), r, c, esp, cv2.LINE_AA)
        txt = ROTULO_CURTO[d["classe"]]
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fonte, traco)
        cv2.rectangle(out, (x - tw // 2 - px, y - th // 2 - py), (x + tw // 2 + px, y + th // 2 + py), c, -1)
        cv2.putText(out, txt, (x - tw // 2, y + th // 2), cv2.FONT_HERSHEY_SIMPLEX,
                    fonte, cor_texto(CORES[d["classe"]]), traco, cv2.LINE_AA)
    if total is not None:
        txt = f"{len(moedas)} moedas  |  total R$ {total:.2f}".replace(".", ",")
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.8 * fator, traco)
        m = round(10 * fator)
        cv2.rectangle(out, (m, m), (3 * m + tw, 3 * m + th), (51, 51, 51), -1)
        cv2.putText(out, txt, (2 * m, 2 * m + th), cv2.FONT_HERSHEY_SIMPLEX, 0.8 * fator,
                    (241, 244, 247), traco, cv2.LINE_AA)
    return out


def colorir_rotulos(img, rotulos, alfa=0.55, semente=7):
    """Sobrepõe cores aleatórias às regiões de um mapa de rótulos."""
    rng = np.random.default_rng(semente)
    cores = rng.integers(40, 230, (int(rotulos.max()) + 1, 3)).astype(np.float32)
    out = img.astype(np.float32)
    m = rotulos > 0
    out[m] = (1 - alfa) * out[m] + alfa * cores[rotulos[m]]
    borda = cv2.morphologyEx((rotulos > 0).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    sep = cv2.morphologyEx(rotulos.astype(np.float32), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    out[(borda > 0) | (sep & m)] = (255, 255, 255)
    return out.astype(np.uint8)


def recortar_moedas(img, moedas_ou_gt, margem=70):
    """Recorta a região que contém as moedas (para figuras mais legíveis)."""
    xs = [m.get("cx", m.get("x")) for m in moedas_ou_gt]
    ys = [m.get("cy", m.get("y")) for m in moedas_ou_gt]
    rs = [m["r"] for m in moedas_ou_gt]
    h, w = img.shape[:2]
    x0 = int(max(0, min(x - r for x, r in zip(xs, rs)) - margem))
    x1 = int(min(w, max(x + r for x, r in zip(xs, rs)) + margem))
    y0 = int(max(0, min(y - r for y, r in zip(ys, rs)) - margem))
    y1 = int(min(h, max(y + r for y, r in zip(ys, rs)) + margem))
    return (y0, y1, x0, x1)


def valor_gabarito(moedas_gt):
    return round(sum(config.MOEDAS[m["classe"]]["valor"] for m in moedas_gt), 2)
