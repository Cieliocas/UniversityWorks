"""Pré-processamento, objeto de referência e detecção/segmentação das moedas.

Abordagem A (Otsu + morfologia + transformada de distância + Watershed):
    suavização Gaussiana -> realce de bordas (gradiente de Sobel) ->
    limiarização de Otsu -> fechamento -> preenchimento de buracos ->
    abertura -> transformada de distância -> marcadores -> Watershed.

Abordagem B (Transformada de Hough para círculos).

Sistema combinado (A+B): os centros dos círculos de Hough servem de
marcadores para o Watershed, que delimita a parte visível de cada moeda
(importante quando uma moeda está por cima de outra).
"""

import cv2
import numpy as np
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.segmentation import watershed

from . import config


def disco(raio):
    """Elemento estruturante circular de raio dado (em pixels)."""
    raio = max(1, int(round(raio)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * raio + 1, 2 * raio + 1))


# --------------------------------------------------------------------------
# Pré-processamento
# --------------------------------------------------------------------------
def carregar(caminho, escala=config.ESCALA):
    img = cv2.imread(str(caminho), cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(caminho)
    return cv2.resize(img, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)


def suavizar(img, sigma=2.0):
    """Filtro Gaussiano: atenua o ruído do sensor e a textura fina do fundo
    (trama do tecido, fibras do papelão) antes de medir as bordas."""
    return cv2.GaussianBlur(img, (0, 0), sigma)


def realce_bordas(img_suave):
    """Magnitude do gradiente de Sobel somada nos canais L*, a* e b*.

    No espaço Lab a borda aparece tanto quando a moeda difere do fundo em
    brilho (tecido branco) quanto apenas em cor (moeda dourada sobre o
    papelão pardo)."""
    lab = cv2.cvtColor(img_suave, cv2.COLOR_BGR2LAB).astype(np.float32)
    mag2 = np.zeros(lab.shape[:2], np.float32)
    for c in range(3):
        gx = cv2.Sobel(lab[..., c], cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(lab[..., c], cv2.CV_32F, 0, 1, ksize=3)
        mag2 += gx * gx + gy * gy
    mag = np.sqrt(mag2)
    # normaliza para 8 bits (satura o 0,5% mais forte) para aplicar Otsu
    return np.clip(mag / np.percentile(mag, 99.5) * 255, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------
# Objeto de referência (tampa de caneta) -> escala em px/mm
# --------------------------------------------------------------------------
def detectar_referencia(img_suave):
    """Localiza a tampa de caneta (objeto escuro, estreito e alongado).

    Transformada black-hat (fechamento - imagem) com disco maior que a
    espessura da tampa: realça objetos escuros e estreitos e ignora regiões
    escuras largas (sombras). Em seguida: Otsu, fechamento para unir as partes
    separadas pelo reflexo e escolha do componente mais alongado que não toca
    a borda da foto.

    Retorna (px_por_mm, mascara, retangulo) ou (None, None, None)."""
    cinza = cv2.cvtColor(img_suave, cv2.COLOR_BGR2GRAY)
    h, w = cinza.shape
    bh = cv2.morphologyEx(cinza, cv2.MORPH_BLACKHAT, disco(35))
    _, bw = cv2.threshold(bh, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, disco(2))
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, disco(9))
    n, rot, est, _ = cv2.connectedComponentsWithStats(bw)
    melhor = None
    for i in range(1, n):
        x, y, ww, hh, area = est[i]
        if x <= 1 or y <= 1 or x + ww >= w - 1 or y + hh >= h - 1 or area < 400:
            continue  # toca a borda (sombra, rachadura da madeira) ou é ruído
        cont, _ = cv2.findContours((rot == i).astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_NONE)
        rect = cv2.minAreaRect(cont[0])
        comp, larg = max(rect[1]), max(1.0, min(rect[1]))
        alongamento = comp / larg
        if alongamento < 3.5:
            continue
        pontuacao = area * min(alongamento, 8)
        if melhor is None or pontuacao > melhor[0]:
            melhor = (pontuacao, i, comp, rect)
    if melhor is None:
        return None, None, None
    _, i, comp, rect = melhor
    mascara = (rot == i).astype(np.uint8) * 255
    return comp / config.COMPRIMENTO_TAMPA_MM, mascara, rect


# --------------------------------------------------------------------------
# Abordagem A
# --------------------------------------------------------------------------
def mascara_primeiro_plano(img_suave, px_mm, mascara_ref=None):
    """Bordas -> Otsu -> fechamento -> preenchimento -> abertura.

    Retorna um dicionário com todas as etapas intermediárias (para as
    figuras do relatório); a máscara final está em etapas['fg']."""
    r_min = config.RAIO_MIN_MM * px_mm
    h, w = img_suave.shape[:2]

    bordas = realce_bordas(img_suave)
    _, otsu = cv2.threshold(bordas, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Fechamento: liga trechos interrompidos do contorno da moeda.
    fechada = cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, disco(0.12 * r_min))
    # Preenchimento de buracos: contorno fechado -> disco sólido.
    cheia = ndi.binary_fill_holes(fechada > 0).astype(np.uint8) * 255
    # Abertura com disco de metade do menor raio: remove estruturas finas
    # (estampa do lençol, veios da madeira, dobras do tecido).
    aberta = cv2.morphologyEx(cheia, cv2.MORPH_OPEN, disco(0.5 * r_min))
    if mascara_ref is not None:  # descarta a tampa de caneta
        aberta[cv2.dilate(mascara_ref, disco(5)) > 0] = 0

    # Remove componentes que tocam a borda da foto ou pequenos demais.
    n, rot, est, _ = cv2.connectedComponentsWithStats(aberta)
    fg = np.zeros_like(aberta)
    for i in range(1, n):
        x, y, ww, hh, area = est[i]
        if x == 0 or y == 0 or x + ww >= w or y + hh >= h:
            continue
        if area < 0.6 * np.pi * r_min ** 2:
            continue
        fg[rot == i] = 255
    return {"bordas": bordas, "otsu": otsu, "fechada": fechada, "cheia": cheia,
            "aberta": aberta, "fg": fg}


def watershed_distancia(fg, px_mm):
    """Abordagem A pura: marcadores = máximos locais da transformada de
    distância (centro de cada moeda); Watershed sobre -distância."""
    r_min = config.RAIO_MIN_MM * px_mm
    dist = cv2.distanceTransform(fg, cv2.DIST_L2, 5)
    picos = peak_local_max(dist, min_distance=int(0.75 * r_min),
                           threshold_abs=0.6 * r_min, labels=ndi.label(fg)[0],
                           exclude_border=False)
    marcadores = np.zeros(dist.shape, np.int32)
    for k, (yy, xx) in enumerate(picos, start=1):
        marcadores[yy, xx] = k
    return watershed(-dist, marcadores, mask=fg > 0), dist, picos


# --------------------------------------------------------------------------
# Abordagem B: Transformada de Hough para círculos
# --------------------------------------------------------------------------
def detectar_hough(img_suave, px_mm, mascara_ref=None, param1=80, param2=24):
    """HoughCircles (método do gradiente) na imagem em níveis de cinza
    filtrada pela mediana. A escala obtida pela tampa restringe a faixa de
    raios procurada, o que elimina boa parte dos falsos círculos.

    param1: limiar alto do Canny interno; param2: limiar do acumulador
    (menor -> mais círculos, inclusive falsos). O valor 24 foi escolhido
    por varredura (ver relatório)."""
    cinza = cv2.medianBlur(cv2.cvtColor(img_suave, cv2.COLOR_BGR2GRAY), 5)
    r_min = int(config.RAIO_MIN_MM * px_mm)
    r_max = int(config.RAIO_MAX_MM * px_mm)
    c = cv2.HoughCircles(cinza, cv2.HOUGH_GRADIENT, dp=1, minDist=int(1.2 * r_min),
                         param1=param1, param2=param2, minRadius=r_min, maxRadius=r_max)
    circulos = [] if c is None else [tuple(map(float, v)) for v in c[0]]
    circulos = suprimir_sobrepostos(circulos)
    if mascara_ref is not None:
        hh, ww = mascara_ref.shape
        circulos = [(x, y, r) for x, y, r in circulos
                    if mascara_ref[min(int(y), hh - 1), min(int(x), ww - 1)] == 0]
    return circulos


# --------------------------------------------------------------------------
# Sistema combinado (A + B)
# --------------------------------------------------------------------------
def disco_mascara(forma, x, y, r):
    h, w = forma
    yy, xx = np.ogrid[:h, :w]
    return (xx - x) ** 2 + (yy - y) ** 2 <= r * r


def suprimir_sobrepostos(circulos, fator=0.55):
    """Supressão de não-máximos: o Hough devolve os círculos em ordem
    decrescente de votos; descarta um círculo cujo centro cai muito perto do
    centro de outro mais votado (mesma moeda detectada duas vezes, p.ex. o
    núcleo e a borda externa da moeda de R$ 1)."""
    aceitos = []
    for x, y, r in circulos:
        if all(np.hypot(x - xa, y - ya) >= fator * max(r, ra) for xa, ya, ra in aceitos):
            aceitos.append((x, y, r))
    return aceitos


def watershed_marcadores(img_suave, circulos):
    """Watershed controlado por marcadores sobre a magnitude do gradiente.

    Marcador de cada moeda: o disco de raio 0,8r do círculo de Hough, menos
    os pixels que pertencem a mais de um disco (zonas de sobreposição). A
    inundação fica restrita à união dos discos; assim só as zonas disputadas
    são decididas pelo Watershed, e a fronteira cai sobre a borda (gradiente
    forte) da moeda que está por cima."""
    h, w = img_suave.shape[:2]
    if not circulos:
        return np.zeros((h, w), np.int32)
    yy, xx = np.ogrid[:h, :w]
    nucleos = [(xx - x) ** 2 + (yy - y) ** 2 <= (0.8 * r) ** 2 for x, y, r in circulos]
    contagem = np.sum(nucleos, axis=0)
    marcadores = np.zeros((h, w), np.int32)
    for k, nucleo in enumerate(nucleos, start=1):
        marcadores[nucleo & (contagem == 1)] = k
    mascara = np.any([(xx - x) ** 2 + (yy - y) ** 2 <= r * r for x, y, r in circulos], axis=0)
    relevo = cv2.GaussianBlur(realce_bordas(img_suave), (0, 0), 1.5)
    return watershed(relevo, marcadores, mask=mascara)


# --------------------------------------------------------------------------
# Regiões e descritores geométricos
# --------------------------------------------------------------------------
def regioes(rotulos, px_mm, circulos=None, filtrar=True):
    """Lista de regiões (uma por rótulo) com descritores geométricos:
    área, perímetro, circularidade 4*pi*A/P^2, diâmetro equivalente
    sqrt(4A/pi) e círculo mínimo envolvente.

    Se `circulos` for dado, o rótulo k corresponde ao círculo k-1."""
    r_min = config.RAIO_MIN_MM * px_mm
    r_max = config.RAIO_MAX_MM * px_mm
    saida = []
    for k in range(1, int(rotulos.max()) + 1):
        m = (rotulos == k).astype(np.uint8)
        area = int(m.sum())
        if area == 0:
            continue
        cont, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        c = max(cont, key=cv2.contourArea)
        perim = cv2.arcLength(c, True)
        momentos = cv2.moments(m, binaryImage=True)
        cx, cy = momentos["m10"] / area, momentos["m01"] / area
        g = {"mascara": m.astype(bool), "area": area, "perimetro": perim,
             "circularidade": 4 * np.pi * area / perim ** 2 if perim > 0 else 0.0,
             "d_eq": float(np.sqrt(4 * area / np.pi)), "cx": cx, "cy": cy}
        if circulos is not None:
            g["cx"], g["cy"], g["r"] = circulos[k - 1]
        else:
            g["r"] = g["d_eq"] / 2
        if filtrar:
            # filtro de plausibilidade: tamanho e forma de moeda
            if not (r_min <= g["d_eq"] / 2 <= 1.05 * r_max) or g["circularidade"] < 0.55:
                continue
        saida.append(g)
    return saida
