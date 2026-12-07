"""Comparação das detecções com o gabarito (ground truth) anotado à mão."""

import json

import numpy as np
from scipy.optimize import linear_sum_assignment

from . import config


def carregar_gabarito(caminho):
    """Lê o gabarito; coordenadas são convertidas para a escala de trabalho."""
    with open(caminho, encoding="utf-8") as f:
        dados = json.load(f)
    for info in dados.values():
        for m in info["moedas"]:
            for k in ("x", "y", "r"):
                m[k] = m[k] * config.ESCALA
    return dados


def casar(detectadas, gabarito, tolerancia=0.5):
    """Casamento um-para-um (algoritmo húngaro) entre moedas detectadas e
    moedas do gabarito. Um par só vale se a distância entre os centros for
    menor que `tolerancia` x raio verdadeiro.

    Retorna (pares, indices_falsos_positivos, indices_nao_detectadas)."""
    nd, ng = len(detectadas), len(gabarito)
    if nd == 0 or ng == 0:
        return [], list(range(nd)), list(range(ng))
    custo = np.zeros((nd, ng))
    for i, d in enumerate(detectadas):
        for j, g in enumerate(gabarito):
            custo[i, j] = np.hypot(d["cx"] - g["x"], d["cy"] - g["y"]) / g["r"]
    li, lj = linear_sum_assignment(custo)
    pares = [(i, j) for i, j in zip(li, lj) if custo[i, j] < tolerancia]
    usados_d = {i for i, _ in pares}
    usados_g = {j for _, j in pares}
    fp = [i for i in range(nd) if i not in usados_d]
    fn = [j for j in range(ng) if j not in usados_g]
    return pares, fp, fn


def matriz_confusao(lista_pares):
    """lista_pares: [(classe_verdadeira, classe_prevista), ...]. Inclui uma
    linha/coluna extra '—' para moedas não detectadas / falsos positivos."""
    rotulos = config.CLASSES + ["—"]
    idx = {c: i for i, c in enumerate(rotulos)}
    m = np.zeros((len(rotulos), len(rotulos)), int)
    for v, p in lista_pares:
        m[idx[v], idx[p]] += 1
    return m, rotulos
