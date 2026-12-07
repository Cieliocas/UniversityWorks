"""Descritores de região (forma/tamanho) e de cor de cada moeda."""

import cv2
import numpy as np


def _mediana(canal, mascara):
    return float(np.median(canal[mascara])) if mascara.sum() >= 15 else float("nan")


def extrair(img, regiao, px_mm):
    """Calcula os descritores de uma moeda.

    img    : imagem BGR (já reduzida, sem suavização)
    regiao : dicionário vindo de segmentacao.regioes() com 'mascara',
             'area', 'circularidade', 'd_eq', 'cx', 'cy', 'r'
    px_mm  : escala (pixels por milímetro) dada pela tampa de caneta
    """
    h, w = img.shape[:2]
    cx, cy, r = regiao["cx"], regiao["cy"], regiao["r"]
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    m = regiao["mascara"]

    # Interior (evita a borda, onde há sombra e mistura com o fundo),
    # núcleo central e anel externo. Na moeda de R$ 1 o núcleo é de aço
    # (prateado) e o anel de bronze (dourado).
    interior = m & (dist < 0.85 * r)
    centro = m & (dist < 0.45 * r)
    anel = m & (dist > 0.75 * r) & (dist < 0.92 * r)

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)

    d = {
        # --- forma e tamanho (Representação e Descrição) ---
        "area_mm2": regiao["area"] / px_mm ** 2,
        "d_eq_mm": regiao["d_eq"] / px_mm,          # diâmetro equivalente
        "circularidade": regiao["circularidade"],
        "d_mm": 2 * r / px_mm,                      # diâmetro do círculo ajustado
        # --- cor (Processamento Colorido) ---
        "H": _mediana(hsv[..., 0], interior) * 2.0,  # matiz em graus (0-360)
        "S": _mediana(hsv[..., 1], interior) / 255,  # saturação (0-1)
        "V": _mediana(hsv[..., 2], interior) / 255,
        "L": _mediana(lab[..., 0], interior) * 100 / 255,
        "a": _mediana(lab[..., 1], interior) - 128,  # verde(-) / vermelho(+)
        "b": _mediana(lab[..., 2], interior) - 128,  # azul(-) / amarelo(+)
        "b_centro": _mediana(lab[..., 2], centro) - 128,
        "b_anel": _mediana(lab[..., 2], anel) - 128,
    }
    # Índice de "calor": projeção da cor na direção laranja do plano a*b*.
    # Dourado e cobre são quentes (a*>0, b*>0); o aço inox é neutro/azulado.
    d["calor"] = d["a"] + d["b"]
    d["calor_centro"] = _mediana(lab[..., 1] + lab[..., 2], centro) - 256
    d["calor_anel"] = _mediana(lab[..., 1] + lab[..., 2], anel) - 256
    d["delta_b"] = d["b_anel"] - d["b_centro"]       # >> 0 na moeda bicolor
    if np.isnan(d["delta_b"]):
        d["delta_b"] = 0.0
    d.update({"cx": cx, "cy": cy, "r": r})
    return d
