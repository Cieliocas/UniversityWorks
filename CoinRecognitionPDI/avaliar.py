#!/usr/bin/env python3
"""Avalia o sistema nas fotos do dataset e gera métricas, tabelas e figuras.

    python avaliar.py            # métricas + figuras + varredura do Hough
    python avaliar.py --rapido   # só as métricas

Saídas em resultados/:
    metricas.json        métricas globais de cada método
    por_imagem.csv       contagem, valor e erros de cada foto, por método
    por_condicao.csv     métricas por fundo e por disposição das moedas
    por_classe.csv       precisão e revocação de cada classe (sistema final)
    matriz_confusao.csv  matriz de confusão do sistema final
    varredura_hough.csv  precisão e revocação x limiar do acumulador (param2)
    anotadas/*.jpg       resultado do sistema final em cada foto
    figuras/*.png        figuras do relatório e da apresentação
"""

import argparse
import csv
import json
import time
from pathlib import Path

import cv2
import numpy as np

from moedas import avaliacao as av
from moedas import config, pipeline
from moedas import segmentacao as seg
from moedas import visualizacao as vis

RAIZ = Path(__file__).resolve().parent
IMAGENS = RAIZ / "dataset" / "imagens"
SAIDA = RAIZ / "resultados"
FIGURAS = SAIDA / "figuras"

NOME_METODO = {"watershed": "A: Otsu + Watershed", "hough": "B: Hough",
               "combinado": "A+B: Hough + Watershed"}
NOME_FUNDO = {"lencol": "Lençol estampado", "tecido_branco": "Tecido branco",
              "madeira": "Madeira", "papelao": "Papelão"}
NOME_DISPOSICAO = {"separadas": "Separadas", "encostadas": "Encostadas",
                   "sobrepostas": "Sobrepostas"}
TEXTO, TEXTO2 = "#333333", "#6B6B6B"


# --------------------------------------------------------------------------
# Avaliação
# --------------------------------------------------------------------------
def avaliar_metodo(gabarito, metodo):
    """Roda um método em todas as fotos e compara com o gabarito."""
    linhas, pares, detalhes = [], [], {}
    for foto, info in gabarito.items():
        t0 = time.perf_counter()
        res = pipeline.processar(IMAGENS / foto, metodo)
        tempo = time.perf_counter() - t0
        det, gt = res["moedas"], info["moedas"]
        casados, fp, fn = av.casar(det, gt)
        corretas = sum(det[i]["classe"] == gt[j]["classe"] for i, j in casados)
        pares += [(gt[j]["classe"], det[i]["classe"]) for i, j in casados]
        pares += [("—", det[i]["classe"]) for i in fp]
        pares += [(gt[j]["classe"], "—") for j in fn]
        total_gt = vis.valor_gabarito(gt)
        linhas.append({
            "metodo": metodo, "foto": foto, "fundo": info["fundo"],
            "disposicao": info["disposicao"], "moedas_gt": len(gt),
            "moedas_det": len(det), "vp": len(casados), "fp": len(fp), "fn": len(fn),
            "classe_correta": corretas, "total_gt": total_gt,
            "total_previsto": res["total"], "erro_total": round(res["total"] - total_gt, 2),
            "px_mm_tampa": round(res["px_mm_tampa"], 3), "px_mm_final": round(res["px_mm"], 3),
            "tempo_s": round(tempo, 3)})
        detalhes[foto] = {"moedas": det, "casados": casados, "fp": fp, "fn": fn,
                          "total": res["total"]}
    return linhas, pares, detalhes


def resumir(linhas):
    vp = sum(l["vp"] for l in linhas)
    fp = sum(l["fp"] for l in linhas)
    fn = sum(l["fn"] for l in linhas)
    n_gt = sum(l["moedas_gt"] for l in linhas)
    corretas = sum(l["classe_correta"] for l in linhas)
    erros = np.array([l["erro_total"] for l in linhas])
    p = vp / (vp + fp) if vp + fp else 0.0
    r = vp / (vp + fn) if vp + fn else 0.0
    return {
        "fotos": len(linhas), "moedas": n_gt, "vp": vp, "fp": fp, "fn": fn,
        "precisao": round(p, 4), "revocacao": round(r, 4),
        "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
        "contagem_exata": sum(l["moedas_det"] == l["moedas_gt"] for l in linhas),
        "classe_correta": corretas,
        "acuracia_classificacao": round(corretas / vp, 4) if vp else 0.0,
        "acuracia_fim_a_fim": round(corretas / n_gt, 4),
        "total_exato": int(np.sum(np.abs(erros) < 0.005)),
        "erro_medio_absoluto_reais": round(float(np.mean(np.abs(erros))), 3),
        "erro_relativo_medio": round(float(np.mean(
            [abs(l["erro_total"]) / l["total_gt"] for l in linhas])), 4),
        "tempo_medio_s": round(float(np.mean([l["tempo_s"] for l in linhas])), 3),
    }


def por_classe(matriz, rotulos):
    """Precisão e revocação de cada classe, contando moedas não detectadas
    (coluna '—') e falsos positivos (linha '—') como erros."""
    saida = []
    for k, c in enumerate(config.CLASSES):
        vp = matriz[k, k]
        n_real, n_prev = matriz[k].sum(), matriz[:, k].sum()
        saida.append({"classe": c, "moedas": int(n_real), "previstas": int(n_prev),
                      "corretas": int(vp),
                      "precisao": round(vp / n_prev, 4) if n_prev else 0.0,
                      "revocacao": round(vp / n_real, 4) if n_real else 0.0})
    return saida


def varredura_hough(gabarito, valores=range(14, 42, 2)):
    """Precisão/revocação da detecção por Hough para vários limiares do
    acumulador (param2), com a escala dada pela tampa."""
    cache = {}
    for foto in gabarito:
        suave = seg.suavizar(seg.carregar(IMAGENS / foto))
        px_mm, mascara_ref, _ = seg.detectar_referencia(suave)
        cache[foto] = (suave, px_mm, mascara_ref)
    linhas = []
    for p2 in valores:
        vp = fp = fn = exata = 0
        for foto, info in gabarito.items():
            suave, px_mm, mascara_ref = cache[foto]
            circ = seg.detectar_hough(suave, px_mm, mascara_ref, param2=p2)
            det = [{"cx": x, "cy": y} for x, y, _ in circ]
            c, f, n = av.casar(det, info["moedas"])
            vp, fp, fn = vp + len(c), fp + len(f), fn + len(n)
            exata += len(det) == len(info["moedas"])
        linhas.append({"param2": p2, "vp": vp, "fp": fp, "fn": fn,
                       "precisao": round(vp / (vp + fp), 4) if vp + fp else 1.0,
                       "revocacao": round(vp / (vp + fn), 4), "contagem_exata": exata})
    return linhas


def salvar_csv(caminho, linhas):
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)


# --------------------------------------------------------------------------
# Figuras
# --------------------------------------------------------------------------
def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
        "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8,
        "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "legend.fontsize": 7.5,
        "text.color": TEXTO, "axes.labelcolor": TEXTO, "axes.edgecolor": "#BDBDBD",
        "xtick.color": TEXTO2, "ytick.color": TEXTO2, "axes.titlecolor": TEXTO,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": "#E8E8E8", "grid.linewidth": 0.6,
        "savefig.dpi": 600, "savefig.bbox": "tight", "savefig.pad_inches": 0.03})
    return plt


def _rgb(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB) if img.ndim == 3 else img


def _painel(ax, img, titulo=None, cmap="gray"):
    ax.imshow(_rgb(img), cmap=None if img.ndim == 3 else cmap, interpolation="lanczos")
    ax.set_axis_off()
    if titulo:
        ax.set_title(titulo, pad=3)


def _recorte(img, caixa):
    y0, y1, x0, x1 = caixa
    return img[y0:y1, x0:x1]


def _salvar(plt, fig, nome, foto=False):
    """Gráficos em PNG; figuras com fotos em JPEG (arquivo bem menor)."""
    arq = FIGURAS / (f"{nome}.jpg" if foto else f"{nome}.png")
    fig.savefig(arq, **({"pil_kwargs": {"quality": 90}} if foto else {}))
    plt.close(fig)
    print(f"  figura {arq.name}")


def paineis_dataset(gabarito, fotos=("foto21.jpg", "foto44.jpg", "foto59.jpg", "foto74.jpg")):
    """Um exemplo por fundo, recortado (4:3) em torno das moedas e da tampa."""
    paineis = []
    for foto in fotos:
        info = gabarito[foto]
        img = seg.carregar(IMAGENS / foto)
        _, _, rect = seg.detectar_referencia(seg.suavizar(img))
        pts = cv2.boxPoints(rect)
        xs = [m["x"] - m["r"] for m in info["moedas"]] + [m["x"] + m["r"] for m in info["moedas"]] + list(pts[:, 0])
        ys = [m["y"] - m["r"] for m in info["moedas"]] + [m["y"] + m["r"] for m in info["moedas"]] + list(pts[:, 1])
        x0, x1, y0, y1 = min(xs) - 40, max(xs) + 40, min(ys) - 40, max(ys) + 40
        # completa para a proporção 4:3
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        lw = max(x1 - x0, (y1 - y0) * 4 / 3)
        lh = lw * 3 / 4
        h, w = img.shape[:2]
        x0, y0 = int(np.clip(cx - lw / 2, 0, w - lw)), int(np.clip(cy - lh / 2, 0, h - lh))
        paineis.append((img[y0:y0 + int(lh), x0:x0 + int(lw)],
                        f"{NOME_FUNDO[info['fundo']]}\n{NOME_DISPOSICAO[info['disposicao']].lower()}"))
    return paineis


def fig_dataset(plt, gabarito):
    """Exemplos do conjunto de fotos: um por fundo."""
    fig, axs = plt.subplots(1, 4, figsize=(6.3, 1.7))
    for ax, (im, t) in zip(axs, paineis_dataset(gabarito)):
        _painel(ax, im, t)
    fig.tight_layout(pad=0.3, w_pad=0.4)
    _salvar(plt, fig, "fig_dataset", foto=True)


def paineis_referencia(foto="foto33.jpg"):
    """Detecção da tampa de caneta (objeto de referência de escala)."""
    img = seg.carregar(IMAGENS / foto)
    suave = seg.suavizar(img)
    px_mm, mascara, rect = seg.detectar_referencia(suave)
    cinza = cv2.cvtColor(suave, cv2.COLOR_BGR2GRAY)
    bh = cv2.morphologyEx(cinza, cv2.MORPH_BLACKHAT, seg.disco(35))
    caixa_pts = cv2.boxPoints(rect).astype(np.int32)
    marcada = img.copy()
    cv2.drawContours(marcada, [caixa_pts], 0, (0, 0, 255), 2, cv2.LINE_AA)
    (cx, cy), _, _ = rect
    m = 110
    h, w = img.shape[:2]
    caixa = (max(0, int(cy) - m), min(h, int(cy) + m), max(0, int(cx) - 2 * m), min(w, int(cx) + 2 * m))
    return [(_recorte(img, caixa), "(a) Original"),
            (_recorte(bh, caixa), "(b) Black-hat"),
            (_recorte(marcada, caixa),
             f"(c) Retângulo mínimo: {max(rect[1]):.0f} px → {px_mm:.2f} px/mm".replace(".", ","))]


def fig_referencia(plt, foto="foto33.jpg"):
    fig, axs = plt.subplots(1, 3, figsize=(6.3, 1.25))
    for ax, (im, t) in zip(axs, paineis_referencia(foto)):
        _painel(ax, im, t)
    fig.tight_layout(pad=0.3, w_pad=0.5)
    _salvar(plt, fig, "fig_referencia", foto=True)


def paineis_etapas(gabarito, foto="foto36.jpg"):
    """Etapas intermediárias da Abordagem A: (8 painéis, 6 painéis em linha)."""
    import matplotlib
    res = pipeline.processar(IMAGENS / foto, "watershed")
    e, img = res["etapas"], res["img"]
    caixa = vis.recortar_moedas(img, gabarito[foto]["moedas"], margem=35)
    dist = e["dist"] / max(e["dist"].max(), 1)
    dist_rgb = (matplotlib.colormaps["magma"](dist)[..., :3] * 255).astype(np.uint8)[..., ::-1].copy()
    for yy, xx in e["picos"]:
        cv2.drawMarker(dist_rgb, (int(xx), int(yy)), (255, 255, 255), cv2.MARKER_CROSS, 18, 2)
    rot = vis.colorir_rotulos(img, e["rotulos"])
    completo = [(img, "(a) Original"), (255 - e["bordas"], "(b) Gradiente de Sobel (Lab)"),
                (e["otsu"], "(c) Limiar de Otsu"), (e["cheia"], "(d) Fechamento + preenchimento"),
                (e["fg"], "(e) Abertura + filtro de área"), (dist_rgb, "(f) Distância + máximos"),
                (rot, f"(g) Watershed: {int(e['rotulos'].max())} regiões"),
                (vis.anotar(img, res["moedas"]), f"(h) Classificação ({len(res['moedas'])}/8)")]
    linha = [(255 - e["bordas"], "(a) Gradiente (Lab)"), (e["otsu"], "(b) Otsu"),
             (e["cheia"], "(c) Fech. + preench."), (e["fg"], "(d) Abertura"),
             (dist_rgb, "(e) Distância"), (rot, "(f) Watershed")]
    recorta = lambda ps: [(_recorte(im, caixa), t) for im, t in ps]
    return recorta(completo), recorta(linha)


def fig_etapas_watershed(plt, gabarito, foto="foto36.jpg"):
    completo, linha = paineis_etapas(gabarito, foto)
    fig, axs = plt.subplots(2, 4, figsize=(6.3, 3.1))
    for ax, (im, t) in zip(axs.flat, completo):
        _painel(ax, im, t)
    fig.tight_layout(pad=0.3, h_pad=0.5, w_pad=0.4)
    _salvar(plt, fig, "fig_etapas_watershed", foto=True)

    # versão em uma linha, só com as etapas intermediárias (relatório)
    fig, axs = plt.subplots(1, 6, figsize=(6.3, 1.3))
    for ax, (im, t) in zip(axs, linha):
        _painel(ax, im, t)
    fig.tight_layout(pad=0.2, w_pad=0.3)
    _salvar(plt, fig, "fig_etapas_watershed_linha", foto=True)


def paineis_marcadores(gabarito, foto="foto74.jpg"):
    """Sistema combinado: círculos de Hough -> marcadores -> Watershed."""
    img = seg.carregar(IMAGENS / foto)
    suave = seg.suavizar(img)
    px_mm, mascara_ref, _ = seg.detectar_referencia(suave)
    circ = seg.detectar_hough(suave, px_mm, mascara_ref)
    caixa = vis.recortar_moedas(img, gabarito[foto]["moedas"], margem=30)
    a = img.copy()
    for x, y, r in circ:
        cv2.circle(a, (int(x), int(y)), int(r), (0, 220, 255), 2, cv2.LINE_AA)
        cv2.drawMarker(a, (int(x), int(y)), (0, 220, 255), cv2.MARKER_CROSS, 12, 2)
    h, w = img.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    nucleos = [(xx - x) ** 2 + (yy - y) ** 2 <= (0.8 * r) ** 2 for x, y, r in circ]
    cont = np.sum(nucleos, axis=0)
    marc = np.zeros((h, w), np.int32)
    for k, n in enumerate(nucleos, start=1):
        marc[n & (cont == 1)] = k
    b = vis.colorir_rotulos(img, marc, alfa=0.7)
    relevo = cv2.GaussianBlur(seg.realce_bordas(suave), (0, 0), 1.5)
    rot = seg.watershed_marcadores(suave, circ)
    c = vis.colorir_rotulos(img, rot)
    res = pipeline.processar(IMAGENS / foto, "combinado")
    paineis = [(a, "(a) Círculos de Hough"), (b, "(b) Marcadores (0,8r)"),
               (255 - relevo, "(c) Relevo: gradiente"), (c, "(d) Watershed"),
               (vis.anotar(img, res["moedas"]), "(e) Classificação")]
    return [(_recorte(im, caixa), t) for im, t in paineis]


def fig_marcadores(plt, gabarito, foto="foto74.jpg"):
    fig, axs = plt.subplots(1, 5, figsize=(6.3, 1.45))
    for ax, (im, t) in zip(axs, paineis_marcadores(gabarito, foto)):
        _painel(ax, im, t)
    fig.tight_layout(pad=0.3, w_pad=0.4)
    _salvar(plt, fig, "fig_marcadores", foto=True)


def paineis_comparacao(gabarito, foto):
    """As três abordagens na mesma foto (só bordas das regiões e rótulos)."""
    gt = gabarito[foto]["moedas"]
    total_gt = vis.valor_gabarito(gt)
    paineis = []
    for metodo in pipeline.METODOS:
        res = pipeline.processar(IMAGENS / foto, metodo)
        img = res["img"]
        base = vis.colorir_rotulos(img, res["etapas"]["rotulos"], alfa=0.0) \
            if "rotulos" in res["etapas"] else img
        out = vis.anotar(base, res["moedas"])
        caixa = vis.recortar_moedas(img, gt, margem=30)
        t = (f"{NOME_METODO[metodo]}\n{len(res['moedas'])}/{len(gt)} moedas · "
             f"R$ {res['total']:.2f} (real {total_gt:.2f})")
        paineis.append((_recorte(out, caixa), t.replace(".", ",")))
    return paineis


def fig_comparacao(plt, gabarito, fotos=("foto44.jpg", "foto64.jpg")):
    """As três abordagens lado a lado em fotos difíceis (um arquivo por foto)."""
    for foto in fotos:
        fig, axs = plt.subplots(1, 3, figsize=(6.3, 2.0))
        for ax, (im, t) in zip(axs, paineis_comparacao(gabarito, foto)):
            _painel(ax, im, t)
        fig.tight_layout(pad=0.3, w_pad=0.4)
        _salvar(plt, fig, f"fig_comparacao_{foto[:-4]}", foto=True)


def fig_varredura(plt, linhas, escolhido=24):
    x = [l["param2"] for l in linhas]
    p = [100 * l["precisao"] for l in linhas]
    r = [100 * l["revocacao"] for l in linhas]
    fig, ax = plt.subplots(figsize=(2.7, 1.8))
    ax.axvline(escolhido, color="#BDBDBD", lw=1, ls="--", zorder=1)
    ax.plot(x, p, color="#257DE0", lw=2, marker="o", ms=4, zorder=3, label="Precisão")
    ax.plot(x, r, color="#F47230", lw=2, marker="s", ms=4, zorder=3, label="Revocação")
    ax.text(x[-1] + 0.6, p[-1], "Precisão", va="center", fontsize=7.5, color=TEXTO)
    ax.text(x[-1] + 0.6, r[-1], "Revocação", va="center", fontsize=7.5, color=TEXTO)
    ax.text(escolhido + 0.5, min(min(p), min(r)) + 0.5, f"escolhido: {escolhido}",
            fontsize=7, color=TEXTO2)
    ax.set_xlabel("Limiar do acumulador do Hough (param2)")
    ax.set_ylabel("%")
    ax.set_xlim(x[0] - 1, x[-1] + 7)
    ax.set_xticks(range(15, x[-1] + 1, 5))
    ax.grid(axis="x", visible=False)
    ax.legend(loc="center right", bbox_to_anchor=(1.0, 0.62), frameon=False)
    _salvar(plt, fig, "fig_varredura_hough")


def _strip(ax, valores_por_classe, titulo, ylabel, referencias=None):
    rng = np.random.default_rng(3)
    for k, c in enumerate(config.CLASSES):
        v = np.asarray(valores_por_classe.get(c, []), float)
        jit = rng.uniform(-0.18, 0.18, len(v))
        ax.scatter(k + jit, v, s=11, color=vis.HEX[c], edgecolor="white", linewidth=0.4, zorder=3)
        if referencias is not None:
            ax.hlines(referencias[c], k - 0.32, k + 0.32, color=TEXTO, lw=1.2, zorder=4)
    ax.set_xticks(range(len(config.CLASSES)), [vis.ROTULO_CURTO[c] for c in config.CLASSES],
                  fontsize=6.5)
    ax.tick_params(axis="x", pad=1.5)
    ax.set_title(titulo, pad=3)
    ax.set_ylabel(ylabel)
    ax.grid(axis="x", visible=False)


def fig_descritores(plt, gabarito, detalhes):
    """Descritores das moedas detectadas, agrupados pela classe verdadeira."""
    grupos = {k: {} for k in ("d", "S", "calor", "db")}
    for foto, det in detalhes.items():
        gt = gabarito[foto]["moedas"]
        for i, j in det["casados"]:
            d, c = det["moedas"][i], gt[j]["classe"]
            grupos["d"].setdefault(c, []).append(d["d_mm"])
            grupos["S"].setdefault(c, []).append(d["S"])
            grupos["calor"].setdefault(c, []).append(d["calor"] - d["limiar_b"])
            grupos["db"].setdefault(c, []).append(d["delta_b"])
    fig, axs = plt.subplots(1, 4, figsize=(5.6, 1.8))
    _strip(axs[0], grupos["d"], "(a) Diâmetro", "mm",
           {c: config.MOEDAS[c]["diametro_mm"] for c in config.CLASSES})
    _strip(axs[1], grupos["S"], "(b) Saturação HSV", "S (0–1)")
    _strip(axs[2], grupos["calor"], "(c) Calor − limiar da foto", "a* + b* − T")
    axs[2].axhline(0, color=TEXTO2, lw=0.9, ls="--", zorder=2)
    _strip(axs[3], grupos["db"], "(d) Δb* anel − centro", "Δb*")
    axs[3].axhline(8, color=TEXTO2, lw=0.9, ls="--", zorder=2)
    fig.tight_layout(pad=0.3, w_pad=0.8)
    _salvar(plt, fig, "fig_descritores")


def fig_matriz(plt, matriz, rotulos):
    nomes = [vis.ROTULO_CURTO.get(c, c) for c in rotulos]
    nomes[-1] = "—"  # não detectada (coluna) / falso positivo (linha)
    fig, ax = plt.subplots(figsize=(2.4, 2.15))
    m = matriz.astype(float)
    ax.imshow(m, cmap="Blues", vmin=0, vmax=m.max() * 1.05)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            if i == j == m.shape[0] - 1:
                continue
            v = int(m[i, j])
            cor = "white" if v > 0.55 * m.max() else (TEXTO if v else "#BDBDBD")
            ax.text(j, i, str(v), ha="center", va="center", fontsize=7.5, color=cor)
    ax.set_xticks(range(len(nomes)), nomes)
    ax.set_yticks(range(len(nomes)), nomes)
    ax.set_xlabel("Classe prevista")
    ax.set_ylabel("Classe verdadeira")
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    _salvar(plt, fig, "fig_matriz_confusao")


def fig_totais(plt, linhas_finais, linhas_a):
    """Valor total previsto x verdadeiro em cada foto."""
    ordem = sorted(linhas_finais, key=lambda l: (l["total_gt"], l["foto"]))
    a = {l["foto"]: l for l in linhas_a}
    y = np.arange(len(ordem))
    fig, ax = plt.subplots(figsize=(2.7, 2.6))
    for k, l in enumerate(ordem):
        ax.plot([l["total_gt"], l["total_previsto"]], [k, k], color="#BDBDBD", lw=1.2, zorder=1)
    ax.scatter([a[l["foto"]]["total_previsto"] for l in ordem], y, s=16, marker="s",
               color="#F47230", label=NOME_METODO["watershed"], zorder=2, edgecolor="white", linewidth=0.4)
    ax.scatter([l["total_previsto"] for l in ordem], y, s=22, color="#257DE0",
               label=NOME_METODO["combinado"], zorder=3, edgecolor="white", linewidth=0.4)
    ax.scatter([l["total_gt"] for l in ordem], y, s=30, facecolor="none",
               edgecolor=TEXTO, linewidth=1.1, label="Valor real", zorder=4)
    ax.set_yticks(y, [l["foto"].replace(".jpg", "") for l in ordem], fontsize=6.5)
    ax.set_xlabel("Valor total (R$)")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncol=1, frameon=False,
              fontsize=7, handletextpad=0.3, borderaxespad=0.2)
    _salvar(plt, fig, "fig_totais")


def paineis_falhas(gabarito, detalhes, casos):
    """Recortes quadrados dos erros do sistema final: moedas não detectadas
    (tracejado branco) e classificações erradas."""
    paineis = []
    for foto, titulo in casos:
        img = seg.carregar(IMAGENS / foto)
        det, gt = detalhes[foto], gabarito[foto]["moedas"]
        out = vis.anotar(img, det["moedas"], espessura=2)
        alvo = [gt[j] for j in det["fn"]] + [gt[j] for i, j in det["casados"]
                                             if det["moedas"][i]["classe"] != gt[j]["classe"]]
        for g in [gt[j] for j in det["fn"]]:
            _tracejado(out, g["x"], g["y"], g["r"])
        cx = np.mean([g["x"] for g in alvo]) if alvo else img.shape[1] / 2
        cy = np.mean([g["y"] for g in alvo]) if alvo else img.shape[0] / 2
        meio = 150
        h, w = img.shape[:2]
        x0, y0 = int(np.clip(cx - meio, 0, w - 2 * meio)), int(np.clip(cy - meio, 0, h - 2 * meio))
        paineis.append((out[y0:y0 + 2 * meio, x0:x0 + 2 * meio], titulo))
    return paineis


def fig_falhas(plt, gabarito, detalhes, casos):
    fig, axs = plt.subplots(1, len(casos), figsize=(6.3, 1.75))
    for ax, (im, t) in zip(np.atleast_1d(axs), paineis_falhas(gabarito, detalhes, casos)):
        _painel(ax, im, t)
    fig.tight_layout(pad=0.3, w_pad=0.4)
    _salvar(plt, fig, "fig_falhas", foto=True)


def _tracejado(img, x, y, r, n=24):
    for k in range(n):
        if k % 2:
            continue
        a0, a1 = 360 * k / n, 360 * (k + 1) / n
        cv2.ellipse(img, (int(x), int(y)), (int(r), int(r)), 0, a0, a1, (255, 255, 255), 3, cv2.LINE_AA)


def fig_mosaico(plt, gabarito, detalhes):
    fotos = list(gabarito)
    fig, axs = plt.subplots(3, 6, figsize=(9.0, 3.6))
    for ax, foto in zip(axs.flat, fotos):
        img = cv2.imread(str(SAIDA / "anotadas" / foto))
        ax.imshow(_rgb(img))
        ax.set_axis_off()
        d = detalhes[foto]
        real = vis.valor_gabarito(gabarito[foto]["moedas"])
        t = f"{foto[:-4]}: R$ {d['total']:.2f}" + ("" if abs(d["total"] - real) < 0.005 else f" (real {real:.2f})")
        ax.set_title(t.replace(".", ","), fontsize=6.5, pad=2,
                     color=TEXTO if abs(d["total"] - real) < 0.005 else "#B3261E")
    fig.tight_layout(pad=0.2, h_pad=0.4, w_pad=0.3)
    _salvar(plt, fig, "fig_mosaico_resultados", foto=True)


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rapido", action="store_true", help="só métricas, sem figuras")
    args = ap.parse_args()
    SAIDA.mkdir(exist_ok=True)
    (SAIDA / "anotadas").mkdir(exist_ok=True)
    gabarito = av.carregar_gabarito(RAIZ / "dataset" / "gabarito.json")

    metricas, todas_linhas, todos_pares, todos_detalhes = {}, [], {}, {}
    for metodo in pipeline.METODOS:
        linhas, pares, detalhes = avaliar_metodo(gabarito, metodo)
        metricas[metodo] = {"nome": NOME_METODO[metodo], **resumir(linhas)}
        todas_linhas += linhas
        todos_pares[metodo], todos_detalhes[metodo] = pares, detalhes
        m = metricas[metodo]
        print(f"{NOME_METODO[metodo]:24s} P={m['precisao']:.3f} R={m['revocacao']:.3f} "
              f"contagem exata {m['contagem_exata']}/18  classe {m['classe_correta']}/{m['vp']} "
              f"fim-a-fim {m['acuracia_fim_a_fim']:.3f}  total exato {m['total_exato']}/18  "
              f"EMA R$ {m['erro_medio_absoluto_reais']:.3f}  {m['tempo_medio_s']:.2f} s/foto")

    # por condição de captura
    condicoes = []
    for metodo in ("watershed", "combinado"):
        linhas = [l for l in todas_linhas if l["metodo"] == metodo]
        for chave, nomes in (("fundo", NOME_FUNDO), ("disposicao", NOME_DISPOSICAO)):
            for valor, nome in nomes.items():
                sub = [l for l in linhas if l[chave] == valor]
                if sub:
                    r = resumir(sub)
                    condicoes.append({"metodo": metodo, "criterio": chave, "condicao": nome,
                                      "fotos": r["fotos"], "moedas": r["moedas"],
                                      "revocacao": r["revocacao"], "precisao": r["precisao"],
                                      "acuracia_fim_a_fim": r["acuracia_fim_a_fim"],
                                      "total_exato": r["total_exato"],
                                      "erro_medio_absoluto_reais": r["erro_medio_absoluto_reais"]})

    matriz, rotulos = av.matriz_confusao(todos_pares["combinado"])
    classes = por_classe(matriz, rotulos)
    metricas["combinado"]["por_classe"] = classes

    salvar_csv(SAIDA / "por_imagem.csv", todas_linhas)
    salvar_csv(SAIDA / "por_condicao.csv", condicoes)
    salvar_csv(SAIDA / "por_classe.csv", classes)
    with open(SAIDA / "matriz_confusao.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["verdadeira \\ prevista"] + rotulos)
        for r, linha in zip(rotulos, matriz):
            w.writerow([r] + list(map(int, linha)))

    # imagens anotadas do sistema final
    for foto in gabarito:
        img = seg.carregar(IMAGENS / foto)
        d = todos_detalhes["combinado"][foto]
        cv2.imwrite(str(SAIDA / "anotadas" / foto), vis.anotar(img, d["moedas"], d["total"]),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])

    if not args.rapido:
        print("varredura do limiar do acumulador do Hough...")
        varr = varredura_hough(gabarito)
        salvar_csv(SAIDA / "varredura_hough.csv", varr)
        metricas["varredura_hough"] = varr
        FIGURAS.mkdir(exist_ok=True)
        plt = _plt()
        det_final = todos_detalhes["combinado"]
        fig_dataset(plt, gabarito)
        fig_referencia(plt)
        fig_etapas_watershed(plt, gabarito)
        fig_marcadores(plt, gabarito)
        fig_comparacao(plt, gabarito)
        fig_varredura(plt, varr)
        fig_descritores(plt, gabarito, det_final)
        fig_matriz(plt, matriz, rotulos)
        fig_totais(plt, [l for l in todas_linhas if l["metodo"] == "combinado"],
                   [l for l in todas_linhas if l["metodo"] == "watershed"])
        fig_falhas(plt, gabarito, det_final, CASOS_FALHA)
        fig_mosaico(plt, gabarito, det_final)

    with open(SAIDA / "metricas.json", "w", encoding="utf-8") as f:
        json.dump(metricas, f, ensure_ascii=False, indent=2)
    print(f"resultados salvos em {SAIDA}")


# Fotos usadas na figura de falhas (escolhidas a partir de por_imagem.csv).
CASOS_FALHA = [("foto55.jpg", "(a) Reflexo: 3 não detectadas"),
               ("foto64.jpg", "(b) Brilho: diâmetros errados"),
               ("foto2.jpg", "(c) Moeda quase coberta"),
               ("foto74.jpg", "(d) 25c com raio subestimado")]

if __name__ == "__main__":
    main()
