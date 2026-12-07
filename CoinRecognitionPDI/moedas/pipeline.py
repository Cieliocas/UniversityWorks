"""Encadeia as etapas: carrega a foto, mede a escala, detecta, descreve e
classifica as moedas, e soma o valor total."""

import numpy as np

from . import classificacao, config, descritores, segmentacao as seg

METODOS = ("watershed", "hough", "combinado")


def processar(caminho, metodo="combinado", refinar_escala=True):
    """Processa uma foto.

    metodo:
      'watershed' -> Abordagem A (Otsu + morfologia + distância + Watershed)
      'hough'     -> Abordagem B (Transformada de Hough para círculos)
      'combinado' -> centros do Hough como marcadores do Watershed
                     (sistema final)
    """
    if metodo not in METODOS:
        raise ValueError(f"método deve ser um de {METODOS}")
    img = seg.carregar(caminho)
    suave = seg.suavizar(img)
    px_mm, mascara_ref, retangulo_ref = seg.detectar_referencia(suave)
    if px_mm is None:
        raise RuntimeError("objeto de referência (tampa) não encontrado")

    etapas = seg.mascara_primeiro_plano(suave, px_mm, mascara_ref)
    fg = etapas["fg"]

    if metodo == "watershed":
        rotulos, dist, picos = seg.watershed_distancia(fg, px_mm)
        etapas.update({"dist": dist, "picos": picos, "rotulos": rotulos})
        regs = seg.regioes(rotulos, px_mm)
    elif metodo == "hough":
        circulos = seg.detectar_hough(suave, px_mm, mascara_ref)
        etapas["circulos"] = circulos
        regs = []
        for x, y, r in circulos:  # região = o próprio disco
            m = seg.disco_mascara(img.shape[:2], x, y, r)
            regs.append({"mascara": m, "area": int(m.sum()), "circularidade": 1.0,
                         "d_eq": 2 * r, "cx": x, "cy": y, "r": r})
    else:
        circulos = seg.detectar_hough(suave, px_mm, mascara_ref)
        rotulos = seg.watershed_marcadores(suave, circulos)
        etapas.update({"circulos": circulos, "rotulos": rotulos})
        regs = seg.regioes(rotulos, px_mm, circulos=circulos, filtrar=False)

    descs = [descritores.extrair(img, g, px_mm) for g in regs]
    classes = classificacao.classificar(descs)
    px_mm_tampa = px_mm
    if refinar_escala and len(descs) >= 3:
        # Auto-calibração: cada moeda classificada "sugere" uma escala
        # (diâmetro em px / diâmetro oficial em mm). A mediana dessas
        # sugestões corrige o erro de medida da tampa; reclassifica-se uma vez.
        sugestoes = [2 * d["r"] / config.MOEDAS[c]["diametro_mm"] for d, c in zip(descs, classes)]
        px_mm = float(np.median(sugestoes))
        descs = [descritores.extrair(img, g, px_mm) for g in regs]
        classes = classificacao.classificar(descs)
    for d, c in zip(descs, classes):
        d["classe"] = c
    return {"img": img, "px_mm": px_mm, "px_mm_tampa": px_mm_tampa, "mascara_ref": mascara_ref,
            "retangulo_ref": retangulo_ref, "etapas": etapas, "regioes": regs,
            "moedas": descs, "total": classificacao.valor_total(classes)}
