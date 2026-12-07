"""Classificação do valor de cada moeda por regras simples e explicáveis.

1. Bicolor (núcleo prateado + anel dourado)  ->  R$ 1,00
2. Prateada x dourada: limiar de Otsu aplicado ao índice de calor
   (a* + b*) das moedas da própria foto (o balanço de branco do celular muda de uma foto para
   outra, então um limiar fixo não funciona).
3. Prateada                                  ->  50 centavos
   Dourada/cobre: classificador de distância mínima no espaço
   (diâmetro, índice de cobre) -> 10c, 5c ou 25c.
"""

import numpy as np

from . import config

LIMIAR_BICOLOR = 8.0      # diferença mínima b*(anel) - b*(centro)
SEPARACAO_MIN_B = 10.0    # amplitude mínima do índice de calor p/ dois grupos
LIMIAR_B_FIXO = 8.0       # usado só se a foto tiver um único grupo de cor

# Protótipos do grupo dourado/cobre: (diâmetro em mm, índice de cobre).
# O índice de cobre é o a* da moeda menos a mediana de a* das douradas da
# foto: a de 5 centavos (aço revestido de cobre) é mais avermelhada.
PROTOTIPOS_DOURADAS = {"10c": (20.0, 0.0), "5c": (22.0, 4.0), "25c": (25.0, 0.0)}
DESVIO = (0.9, 3.0)       # escala de cada eixo (mm, unidades de a*)


def otsu_1d(valores):
    """Limiar de Otsu exato para uma lista pequena de valores: testa todos os
    pontos de corte e escolhe o que maximiza a variância entre classes."""
    v = np.sort(np.asarray(valores, float))
    melhor_t, melhor_var = v.mean(), -1.0
    for i in range(1, len(v)):
        c0, c1 = v[:i], v[i:]
        w0, w1 = len(c0) / len(v), len(c1) / len(v)
        var_entre = w0 * w1 * (c0.mean() - c1.mean()) ** 2
        if var_entre > melhor_var:
            melhor_var, melhor_t = var_entre, (c0[-1] + c1[0]) / 2
    return melhor_t


def classificar(descritores):
    """Recebe a lista de descritores das moedas de UMA foto e devolve a
    lista de rótulos ('5c', '10c', '25c', '50c', '1R')."""
    n = len(descritores)
    if n == 0:
        return []
    rotulos = [None] * n

    # 1) Bicolor: anel bem mais amarelo que o centro.
    bicolor = [d["delta_b"] >= LIMIAR_BICOLOR for d in descritores]

    # 2) Prateada x dourada por Otsu no índice de calor (a* + b*). O núcleo e
    #    o anel das moedas de R$ 1 entram como amostras extras de "prata" e
    #    "ouro" da própria foto.
    amostras = [d["calor"] for d, bi in zip(descritores, bicolor) if not bi]
    for d, bi in zip(descritores, bicolor):
        if bi:
            amostras += [d["calor_centro"], d["calor_anel"]]
    amostras = [a for a in amostras if not np.isnan(a)]
    if len(amostras) >= 2 and np.ptp(amostras) >= SEPARACAO_MIN_B:
        limiar_b = otsu_1d(amostras)
    else:
        limiar_b = LIMIAR_B_FIXO
    prateada = [(not bi) and d["calor"] < limiar_b for d, bi in zip(descritores, bicolor)]

    # 3) Douradas: distância mínima a protótipos (diâmetro, índice de cobre).
    a_douradas = [d["a"] for d, bi, pr in zip(descritores, bicolor, prateada)
                  if not bi and not pr]
    a_ref = float(np.median(a_douradas)) if a_douradas else 0.0
    for i, d in enumerate(descritores):
        if bicolor[i]:
            rotulos[i] = "1R"
        elif prateada[i]:
            # regra de consistência: prata grande demais é R$ 1 mal medido
            rotulos[i] = "1R" if d["d_mm"] > 25.5 else "50c"
        else:
            x = np.array([d["d_mm"], d["a"] - a_ref])
            dist = {c: np.sum(((x - np.array(p)) / DESVIO) ** 2)
                    for c, p in PROTOTIPOS_DOURADAS.items()}
            rotulos[i] = min(dist, key=dist.get)
        d["grupo"] = "bicolor" if bicolor[i] else ("prateada" if prateada[i] else "dourada")
        d["limiar_b"] = limiar_b
    return rotulos


def valor_total(rotulos):
    return round(sum(config.MOEDAS[c]["valor"] for c in rotulos), 2)
