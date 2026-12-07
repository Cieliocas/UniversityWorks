#!/usr/bin/env python3
"""Gera a apresentação do trabalho (PPTX) e, no macOS, o PDF.

    python apresentacao/gerar_apresentacao.py          # figuras dos slides + PPTX
    python apresentacao/gerar_apresentacao.py --pdf    # + PDF (impresso pelo Chrome/Chromium)

Além do requirements.txt, requer: pip install python-pptx

Estética do modelo de referência da disciplina: fundo #F7F4F1, texto #333333,
títulos em Playfair Display em caixa alta com uma palavra em itálico, corpo em
DM Sans e duas linhas finas no canto superior direito. As fontes são gratuitas
(Google Fonts); sem elas instaladas, o PDF usa Didot e Avenir Next (macOS).
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_COLOR_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(RAIZ))

import avaliar  # noqa: E402
from moedas import avaliacao as av  # noqa: E402
from moedas import config, pipeline  # noqa: E402
from moedas import segmentacao as seg  # noqa: E402
from moedas import visualizacao as vis  # noqa: E402

IMAGENS = RAIZ / "dataset" / "imagens"
FIG = AQUI / "figuras"
LOGO = AQUI / "ufpi.png"
SAIDA_PPTX = AQUI / "apresentacao.pptx"
SAIDA_PDF = AQUI / "apresentacao.pdf"

FUNDO, TEXTO, CINZA = "F7F4F1", "333333", "666666"
TITULO, CORPO = "Playfair Display Medium", "DM Sans"
PROP_RETRATO = 2.87 / 4.19  # moldura de foto da capa e do encerramento


# ==========================================================================
# Figuras dos slides (painéis sem título: as legendas ficam no slide)
# ==========================================================================
def _salvar(nome, img, qualidade=90):
    cv2.imwrite(str(FIG / nome), img, [cv2.IMWRITE_JPEG_QUALITY, qualidade])


def _reduzir(img, lado_max):
    f = lado_max / max(img.shape[:2])
    return cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else img


def _recorte_proporcao(img, moedas, prop, margem):
    """Recorte com proporção largura/altura `prop` em torno das moedas."""
    x0 = min(d["cx"] - d["r"] for d in moedas) - margem
    x1 = max(d["cx"] + d["r"] for d in moedas) + margem
    y0 = min(d["cy"] - d["r"] for d in moedas) - margem
    y1 = max(d["cy"] + d["r"] for d in moedas) + margem
    w, h = x1 - x0, y1 - y0
    w, h = (h * prop, h) if w / h < prop else (w, w / prop)
    H, W = img.shape[:2]
    w, h = min(w, W, H * prop), min(h, H, W / prop)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    xa, ya = int(np.clip(cx - w / 2, 0, W - w)), int(np.clip(cy - h / 2, 0, H - h))
    return img[ya:ya + int(h), xa:xa + int(w)]


def foto_resultado(foto, nome):
    """Resultado do sistema final desenhado na foto em resolução cheia."""
    res = pipeline.processar(IMAGENS / foto, "combinado")
    f = 1 / config.ESCALA
    cheia = seg.carregar(IMAGENS / foto, escala=1.0)
    moedas = [{**d, "cx": d["cx"] * f, "cy": d["cy"] * f, "r": d["r"] * f} for d in res["moedas"]]
    out = vis.anotar(cheia, moedas, fator=f)
    rec = _recorte_proporcao(out, moedas, PROP_RETRATO, margem=0.5 * max(d["r"] for d in moedas))
    _salvar(nome, _reduzir(rec, 1500), 88)


def moedas_exemplo(foto="foto21.jpg"):
    """Uma moeda de cada valor, recortada em círculo (mesma foto e luz)."""
    with open(RAIZ / "dataset" / "gabarito.json", encoding="utf-8") as f:
        gt = json.load(f)[foto]["moedas"]  # coordenadas em resolução cheia
    img = seg.carregar(IMAGENS / foto, escala=1.0)
    for classe in config.CLASSES:
        cand = [m for m in gt if m["classe"] == classe]

        def isolamento(m):
            outras = [o for o in gt if o is not m]
            return min(np.hypot(m["x"] - o["x"], m["y"] - o["y"]) - o["r"] for o in outras) - m["r"]

        m = max(cand, key=isolamento)
        r = int(round(m["r"] * 0.97))
        x, y = int(round(m["x"])), int(round(m["y"]))
        rec = img[y - r:y + r, x - r:x + r]
        n = 460
        rec = cv2.resize(rec, (n, n), interpolation=cv2.INTER_AREA)
        mascara = np.zeros((4 * n, 4 * n), np.uint8)
        cv2.circle(mascara, (2 * n, 2 * n), 2 * n - 4, 255, -1, cv2.LINE_AA)
        mascara = cv2.resize(mascara, (n, n), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(FIG / f"moeda_{classe}.png"), np.dstack([rec, mascara]))


def graficos_regras(gabarito, detalhes):
    """Um gráfico por regra de classificação (descritor x classe verdadeira)."""
    plt = avaliar._plt()
    plt.rcParams.update({
        "figure.facecolor": "#" + FUNDO, "axes.facecolor": "#" + FUNDO,
        "savefig.facecolor": "#" + FUNDO, "savefig.dpi": 300,
        "font.size": 9.5, "axes.labelsize": 9.5, "ytick.labelsize": 9, "xtick.labelsize": 9.5,
        "grid.color": "#E2DDD7"})
    g = {k: {} for k in ("d", "calor", "db")}
    for foto, det in detalhes.items():
        verdade = gabarito[foto]["moedas"]
        for i, j in det["casados"]:
            d, c = det["moedas"][i], verdade[j]["classe"]
            g["d"].setdefault(c, []).append(d["d_mm"])
            g["calor"].setdefault(c, []).append(d["calor"] - d["limiar_b"])
            g["db"].setdefault(c, []).append(d["delta_b"])
    regras = [("regra_1.png", g["db"], "Δb* (anel − centro)", 8, None),
              ("regra_2.png", g["calor"], "a* + b* − limiar da foto", 0, None),
              ("regra_3.png", g["d"], "diâmetro medido (mm)", None,
               {c: config.MOEDAS[c]["diametro_mm"] for c in config.CLASSES})]
    for nome, valores, rotulo, limiar, refs in regras:
        fig, ax = plt.subplots(figsize=(2.75, 1.95))
        if limiar is not None:
            ax.axhline(limiar, color=avaliar.TEXTO2, lw=1, ls="--", zorder=2)
        avaliar._strip(ax, valores, "", rotulo, refs)
        for col in ax.collections:
            if hasattr(col, "set_sizes"):
                col.set_sizes([16])
        ax.tick_params(axis="x", labelsize=9.5)
        fig.tight_layout(pad=0.25)
        fig.savefig(FIG / nome)
        plt.close(fig)


def gerar_figuras():
    FIG.mkdir(exist_ok=True)
    gab = av.carregar_gabarito(RAIZ / "dataset" / "gabarito.json")
    print("figuras dos slides...")
    foto_resultado("foto44.jpg", "capa.jpg")
    foto_resultado("foto21.jpg", "encerramento.jpg")
    moedas_exemplo()
    for k, (im, _) in enumerate(avaliar.paineis_dataset(gab), start=1):
        _salvar(f"dados_{k}.jpg", im)
    for k, (im, _) in enumerate(avaliar.paineis_referencia(), start=1):
        _salvar(f"escala_{k}.jpg", im)
    _, linha = avaliar.paineis_etapas(gab)
    for k, (im, _) in enumerate(linha, start=1):
        _salvar(f"etapa_a_{k}.jpg", im)
    comp = avaliar.paineis_comparacao(gab, "foto44.jpg")
    _salvar("comparacao_a.jpg", comp[0][0])
    _salvar("comparacao_b.jpg", comp[1][0])
    for k, (im, _) in enumerate(avaliar.paineis_marcadores(gab), start=1):
        _salvar(f"marcadores_{k}.jpg", im)
    _, _, detalhes = avaliar.avaliar_metodo(gab, "combinado")
    for k, (im, _) in enumerate(avaliar.paineis_falhas(gab, detalhes, avaliar.CASOS_FALHA), start=1):
        _salvar(f"falha_{k}.jpg", im)
    graficos_regras(gab, detalhes)


# ==========================================================================
# Tema e layouts
# ==========================================================================
def _rgb(hexa):
    return RGBColor.from_string(hexa)


def _linha_xml(id_, x, y, cx, cy, nome):
    """Linha fina na cor do texto (motivo visual do modelo)."""
    return etree.fromstring(
        f'<p:cxnSp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f'<p:nvCxnSpPr><p:cNvPr id="{id_}" name="{nome}"/><p:cNvCxnSpPr/><p:nvPr userDrawn="1"/></p:nvCxnSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{Inches(x)}" y="{Inches(y)}"/><a:ext cx="{Inches(cx)}" cy="{Inches(cy)}"/></a:xfrm>'
        f'<a:prstGeom prst="line"><a:avLst/></a:prstGeom>'
        f'<a:ln w="9525"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:ln></p:spPr></p:cxnSp>')


def _estilo_placeholder(ph, tamanho, ancora, alinhamento="l"):
    corpo = ph._element.txBody
    corpo.bodyPr.set("anchor", ancora)
    lst = corpo.find(qn("a:lstStyle"))
    for filho in list(lst):
        lst.remove(filho)
    nivel = etree.SubElement(lst, qn("a:lvl1pPr"), algn=alinhamento, marL="0", indent="0")
    etree.SubElement(nivel, qn("a:buNone"))
    rpr = etree.SubElement(nivel, qn("a:defRPr"), sz=str(int(tamanho * 100)))
    cor = etree.SubElement(rpr, qn("a:solidFill"))
    etree.SubElement(cor, qn("a:schemeClr"), val="tx1")


def preparar_modelo():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(10), Inches(5.625)

    # tema: cores (fundo, texto e as cores das moedas) e fontes
    tema = prs.slide_master.part.part_related_by(RT.THEME)
    xml = tema.blob.decode("utf-8")
    cores = {"dk1": TEXTO, "lt1": FUNDO, "dk2": "444444", "lt2": "E9E4DE",
             "accent1": vis.HEX["5c"][1:], "accent2": vis.HEX["10c"][1:], "accent3": vis.HEX["25c"][1:],
             "accent4": vis.HEX["50c"][1:], "accent5": vis.HEX["1R"][1:], "accent6": CINZA,
             "hlink": vis.HEX["50c"][1:], "folHlink": vis.HEX["25c"][1:]}
    for nome, valor in cores.items():
        xml = re.sub(rf"<a:{nome}>.*?</a:{nome}>", f'<a:{nome}><a:srgbClr val="{valor}"/></a:{nome}>',
                     xml, count=1, flags=re.S)
    xml = re.sub(r'(<a:majorFont>\s*<a:latin typeface=")[^"]*', rf"\g<1>{TITULO}", xml, count=1)
    xml = re.sub(r'(<a:minorFont>\s*<a:latin typeface=")[^"]*', rf"\g<1>{CORPO}", xml, count=1)
    xml = re.sub(r'<a:theme ([^>]*)name="[^"]*"', r'<a:theme \1name="Moedas PDI"', xml, count=1)
    tema._blob = xml.encode("utf-8")

    mestre = prs.slide_master
    mestre.background.fill.solid()
    mestre.background.fill.fore_color.rgb = _rgb(FUNDO)
    nivel = mestre._element.find(".//" + qn("p:titleStyle")).find(qn("a:lvl1pPr"))
    nivel.set("algn", "l")
    nivel.find(qn("a:defRPr")).set("sz", "2800")

    # só dois layouts: capa (também usado no encerramento) e conteúdo
    layouts = list(prs.slide_layouts)
    capa, conteudo = layouts[0], layouts[5]
    for lay in layouts:
        if lay not in (capa, conteudo):
            prs.slide_layouts.remove(lay)
    for lay, nome in ((capa, "Capa"), (conteudo, "Título e conteúdo livre")):
        lay._element.cSld.set("name", nome)
        for ph in list(lay.placeholders):
            if ph.placeholder_format.type in (PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER,
                                              PP_PLACEHOLDER.SLIDE_NUMBER):
                ph._element.getparent().remove(ph._element)

    tit, sub = capa.placeholders[0], capa.placeholders[1]
    tit.left, tit.top, tit.width, tit.height = Inches(0.78), Inches(2.15), Inches(5.1), Inches(2.05)
    sub.left, sub.top, sub.width, sub.height = Inches(0.78), Inches(1.08), Inches(4.4), Inches(0.8)
    _estilo_placeholder(tit, 34, "b")
    _estilo_placeholder(sub, 14, "t")
    tit = conteudo.placeholders[0]
    tit.left, tit.top, tit.width, tit.height = Inches(0.79), Inches(0.40), Inches(8.43), Inches(0.72)
    _estilo_placeholder(tit, 28, "b")

    # linhas finas: na capa cruzam em (9,22; 0,59); no conteúdo em (9,59; 0,33)
    for lay, (hx, hy, vx) in ((capa, (3.46, 0.59, 9.22)), (conteudo, (7.83, 0.33, 9.59))):
        arvore = lay.shapes._spTree
        prox = max(int(e.get("id")) for e in arvore.iter(qn("p:cNvPr"))) + 1
        arvore.append(_linha_xml(prox, hx, hy, 10.0 - hx, 0, "Linha horizontal"))
        arvore.append(_linha_xml(prox + 1, vx, 0, 0, 5.04, "Linha vertical"))

    prs.core_properties.title = "Contagem e Reconhecimento Automático de Moedas"
    prs.core_properties.author = "Franciélio Evangelista dos Santos Castro; José Felipe Lopes da Paz"
    prs.core_properties.subject = "Processamento Digital de Imagens — UFPI, 2026.2"
    return prs, capa, conteudo


# ==========================================================================
# Ajudantes de slide
# ==========================================================================
def _partes(texto):
    """'{b:negrito}' e '{i:itálico}' dentro do texto; o resto é normal."""
    pos = 0
    for m in re.finditer(r"\{([bi]):(.+?)\}", texto):
        if m.start() > pos:
            yield texto[pos:m.start()], False, False
        yield m.group(2), m.group(1) == "b", m.group(1) == "i"
        pos = m.end()
    if pos < len(texto):
        yield texto[pos:], False, False


def _runs(paragrafo, texto, fonte, tamanho, cor, negrito=False):
    for trecho, neg, ita in _partes(texto):
        r = paragrafo.add_run()
        r.text = trecho
        f = r.font
        f.name, f.size, f.bold, f.italic = fonte, Pt(tamanho), neg or negrito, ita
        f.color.rgb = _rgb(cor)


ALINHA = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}
ANCORA = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}


def caixa(slide, x, y, w, h, linhas, tam=12, fonte=CORPO, cor=TEXTO, alinh="l", ancora="t",
          espaco=4, negrito=False, nome=None, margem=None):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap, tf.auto_size, tf.vertical_anchor = True, MSO_AUTO_SIZE.NONE, ANCORA[ancora]
    if margem is not None:
        tf.margin_left = tf.margin_right = Inches(margem)
    for k, linha in enumerate([linhas] if isinstance(linhas, str) else linhas):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        p.alignment = ALINHA[alinh]
        if k:
            p.space_before = Pt(espaco)
        _runs(p, linha, fonte, tam, cor, negrito)
    if nome:
        tb.name = nome
    return tb


def titulo(slide, texto, tamanho=None):
    """Título no placeholder; cada '|' começa um novo parágrafo."""
    tf = slide.shapes.title.text_frame
    for k, linha in enumerate(texto.split("|")):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        for trecho, _, ita in _partes(linha):
            r = p.add_run()
            r.text = trecho
            r.font.name, r.font.italic = TITULO, ita
            if tamanho:
                r.font.size = Pt(tamanho)


def imagem(slide, nome, x, y, w=None, h=None, alt="", caminho=None):
    pic = slide.shapes.add_picture(str(caminho or FIG / nome), Inches(x), Inches(y),
                                   Inches(w) if w else None, Inches(h) if h else None)
    pic._element.nvPicPr.cNvPr.set("descr", alt)
    pic.name = alt[:60] or nome
    return pic


def proporcao(nome):
    im = cv2.imread(str(FIG / nome), cv2.IMREAD_UNCHANGED)
    return im.shape[1] / im.shape[0]


def linha(slide, x0, y0, x1, y1, largura=0.75):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x0), Inches(y0), Inches(x1), Inches(y1))
    c.line.color.rgb, c.line.width = _rgb(TEXTO), Pt(largura)
    return c


def circulo(slide, cx, cy, d, texto, tam=18):
    s = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(cx - d / 2), Inches(cy - d / 2), Inches(d), Inches(d))
    s.fill.solid()
    s.fill.fore_color.rgb = _rgb(FUNDO)
    s.line.color.rgb, s.line.width = _rgb(TEXTO), Pt(0.75)
    tf = s.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    _runs(p, texto, TITULO, tam, TEXTO)
    return s


def _borda(tag, largura):
    el = etree.Element(qn(tag), w=str(Pt(largura)) if largura else "0")
    if largura:
        cor = etree.SubElement(el, qn("a:solidFill"))
        etree.SubElement(cor, qn("a:srgbClr"), val=TEXTO)
    else:
        etree.SubElement(el, qn("a:noFill"))
    return el


def tabela(slide, x, y, larguras, linhas_tab, alt=0.36, tam=11, destaque=()):
    """Tabela nativa no estilo 'booktabs': sem preenchimento, só três filetes."""
    gf = slide.shapes.add_table(len(linhas_tab), len(larguras), Inches(x), Inches(y),
                                Inches(sum(larguras)), Inches(alt * len(linhas_tab)))
    tbl = gf.table
    tbl_pr = gf._element.graphic.graphicData.tbl.tblPr
    tbl_pr.set("firstRow", "0")
    tbl_pr.set("bandRow", "0")
    estilo = tbl_pr.find(qn("a:tableStyleId"))
    if estilo is None:
        estilo = etree.SubElement(tbl_pr, qn("a:tableStyleId"))
    estilo.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # No Style, No Grid
    for j, w in enumerate(larguras):
        tbl.columns[j].width = Inches(w)
    ultima = len(linhas_tab) - 1
    for i, valores in enumerate(linhas_tab):
        tbl.rows[i].height = Inches(alt)
        for j, valor in enumerate(valores):
            c = tbl.cell(i, j)
            c.margin_left, c.margin_right = Inches(0.08), Inches(0.08)
            c.margin_top = c.margin_bottom = Inches(0.02)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER
            _runs(p, valor, CORPO, tam, TEXTO, negrito=(i == 0 or i in destaque))
            tc_pr = c._tc.get_or_add_tcPr()
            for filho in list(tc_pr):
                tc_pr.remove(filho)
            tc_pr.append(_borda("a:lnL", 0))
            tc_pr.append(_borda("a:lnR", 0))
            tc_pr.append(_borda("a:lnT", 1.0 if i == 0 else 0))
            tc_pr.append(_borda("a:lnB", 0.75 if i == 0 else (1.0 if i == ultima else 0)))
            etree.SubElement(tc_pr, qn("a:noFill"))
    gf.name = "Tabela de resultados"
    return gf


def notas(slide, texto):
    slide.notes_slide.notes_text_frame.text = texto


# ==========================================================================
# Slides
# ==========================================================================
def _cabecalho_ufpi(s):
    imagem(s, None, 0.89, 0.28, h=0.62, alt="Brasão da UFPI", caminho=LOGO)
    caixa(s, 1.5, 0.33, 1.9, 0.55, ["UFPI · CCN", "Período 2026.2"], tam=9, espaco=1, ancora="m")


def slide_capa(prs, lay):
    s = prs.slides.add_slide(lay)
    _cabecalho_ufpi(s)
    sub = s.placeholders[1].text_frame
    for k, t in enumerate(["Processamento Digital de Imagens", "Trabalho final · Opção 01"]):
        p = sub.paragraphs[0] if k == 0 else sub.add_paragraph()
        _runs(p, t, CORPO, 14, TEXTO)
    titulo(s, "CONTAGEM E|RECONHECIMENTO|DE {i:MOEDAS}")
    caixa(s, 0.79, 4.3, 5.0, 0.8, ["{b:Franciélio Evangelista dos Santos Castro}",
                                    "{b:José Felipe Lopes da Paz}",
                                    "Prof. Kelson Romulo Teixeira Aires"], tam=10, espaco=1)
    imagem(s, "capa.jpg", 5.98, 0.90, 2.87, 4.19,
           alt="Moedas sobrepostas sobre tecido branco com o valor reconhecido de cada uma")
    notas(s, "FRANCIÉLIO. Apresentar a dupla e o tema: um sistema que recebe a foto de um "
             "conjunto de moedas e devolve quantas são, o valor de cada uma e o total em reais, "
             "usando só técnicas clássicas vistas na disciplina. A foto ao lado já é a saída do "
             "sistema: cada círculo tem a cor e o rótulo da classe reconhecida.")


def slide_roteiro(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "ROTEIRO")
    caixa(s, 0.79, 1.15, 8.4, 0.4, "Do pixel ao valor em reais, só com técnicas clássicas de PDI.",
          tam=13, cor=CINZA)
    itens = ["O problema e os dados", "Visão geral e escala", "Abordagem A: Otsu + Watershed",
             "Abordagem B e sistema final", "Classificação", "Resultados e conclusão"]
    for k, t in enumerate(itens):
        x, y = (0.79, 5.0)[k // 3], 2.05 + 0.75 * (k % 3)
        caixa(s, x, y, 0.85, 0.62, f"0{k + 1}", fonte=TITULO, tam=30, ancora="b")
        caixa(s, x + 0.8, y, 3.4, 0.62, t, tam=15, ancora="b")
    notas(s, "FRANCIÉLIO. Roteiro: eu apresento o problema, os dados, a visão geral, a escala e a "
             "abordagem A (itens 01 a 03); o José apresenta a abordagem B, o sistema final, a "
             "classificação e os resultados (itens 04 a 06).")


def slide_problema(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "O {i:PROBLEMA}")
    caixa(s, 0.79, 1.18, 8.4, 0.8,
          ["{b:Entrada:} foto de celular com moedas e uma tampa de caneta (referência de escala).",
           "{b:Saída:} quantas moedas há, o valor de cada uma e o total em reais."], tam=13, espaco=3)
    base, escala = 3.45, 1.15 / 27  # moedas em escala real entre si (27 mm -> 1,15")
    for k, c in enumerate(config.CLASSES):
        cx = 1.55 + 1.65 * k
        d = config.MOEDAS[c]["diametro_mm"] * escala
        imagem(s, f"moeda_{c}.png", cx - d / 2, base - d, d, d, alt=f"Moeda de {vis.NOMES[c]}")
        caixa(s, cx - 0.82, base + 0.08, 1.64, 0.4, vis.NOMES[c], fonte=TITULO, tam=15, alinh="c")
        caixa(s, cx - 0.82, base + 0.45, 1.64, 0.32,
              f"{config.MOEDAS[c]['diametro_mm']:.0f} mm · {config.MOEDAS[c]['cor']}",
              tam=11, cor=CINZA, alinh="c")
    caixa(s, 0.79, 4.5, 8.4, 0.7,
          "{b:Desafios:} 5 e 50 centavos diferem só 1 mm; 10 e 25 centavos têm a mesma cor; moedas "
          "encostadas e sobrepostas; fundos e iluminação diferentes.", tam=11.5)
    notas(s, "FRANCIÉLIO. As cinco moedas da segunda família do Real estão em escala real entre si. "
             "O tamanho separa a maioria, mas 5 e 50 centavos diferem só 1 mm: aí quem decide é a "
             "cor (cobre contra prateada). Já 10 e 25 centavos têm a mesma cor e são separadas pelo "
             "tamanho. A moeda de 1 centavo não é mais produzida desde 2004 e ficou de fora.")


def slide_dados(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "OS {i:DADOS}")
    legendas = [("Lençol estampado", "moedas separadas"), ("Tecido branco", "moedas sobrepostas"),
                ("Madeira", "moedas separadas"), ("Papelão", "moedas sobrepostas")]
    w = 1.98
    gap = (8.36 - 4 * w) / 3
    for k, (fundo, disp) in enumerate(legendas):
        x = 0.89 + k * (w + gap)
        imagem(s, f"dados_{k + 1}.jpg", x, 1.28, w, w * 0.75, alt=f"Exemplo de foto: {fundo}, {disp}")
        caixa(s, x - 0.1, 2.8, w + 0.2, 0.5, [f"{{b:{fundo}}}", disp], tam=10.5, espaco=0)
    numeros = [("18", "fotos de celular (4080 × 3060 px), tiradas de cima"),
               ("129", "moedas anotadas à mão: centro, raio e valor"),
               ("4", "fundos: lençol, tecido branco, madeira, papelão"),
               ("3", "disposições: separadas, encostadas, sobrepostas")]
    for k, (n, t) in enumerate(numeros):
        x = 0.79 + 2.12 * k
        caixa(s, x, 3.4, 2.0, 0.78, n, fonte=TITULO, tam=40, ancora="b")
        caixa(s, x, 4.2, 2.0, 0.75, t, tam=10.5, cor=CINZA)
    notas(s, "FRANCIÉLIO. Tiramos 18 fotos com o celular, sempre de cima, com a tampa de caneta "
             "junto. Variamos o fundo e a disposição das moedas, das separadas às sobrepostas. "
             "Anotamos à mão o centro, o raio e o valor de cada uma das 129 moedas: esse gabarito "
             "é o que usamos para medir os acertos.")


def slide_visao_geral(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "VISÃO {i:GERAL}")
    etapas = [("Preparação", "Redução a 1/4|Gaussiano, σ = 2"),
              ("Escala", "Tampa de caneta|black-hat + Otsu|→ px/mm"),
              ("Detecção", "A: Otsu + Watershed|B: Hough|A+B: final"),
              ("Descritores", "Diâmetro|circularidade|cor (HSV, L*a*b*)"),
              ("Classificação", "Regras simples|Otsu na cor|da própria foto"),
              ("Valor total", "Soma dos valores|em reais")]
    xs = [1.55 + 1.42 * k for k in range(len(etapas))]
    yc = 2.05
    linha(s, xs[0], yc, xs[-1], yc)
    for k, (nome, det) in enumerate(etapas):
        circulo(s, xs[k], yc, 0.6, str(k + 1), tam=18)
        caixa(s, xs[k] - 0.71, 2.5, 1.42, 0.34, nome, tam=12, negrito=True, alinh="c", margem=0)
        caixa(s, xs[k] - 0.71, 2.84, 1.42, 0.9, det.split("|"), tam=10, cor=CINZA, alinh="c",
              espaco=1, margem=0.02)
    caixa(s, 0.79, 4.05, 8.4, 0.85,
          ["{i:Tudo é medido em milímetros: a escala vem de um objeto de tamanho conhecido na "
           "própria foto.}",
           "As abordagens A e B foram avaliadas separadamente e depois combinadas no sistema final."],
          tam=12, espaco=4)
    notas(s, "FRANCIÉLIO. O sistema tem seis etapas. Reduzimos a foto para 1/4 da resolução e "
             "suavizamos com um filtro Gaussiano. A tampa de caneta dá a escala em pixels por "
             "milímetro. Para achar as moedas comparamos duas abordagens, A e B, e depois as "
             "combinamos. De cada moeda extraímos tamanho e cor, aplicamos regras simples e somamos.")


def slide_escala(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "ESCALA: A {i:TAMPA} DE CANETA")
    legendas = ["(a) Foto reduzida e suavizada", "(b) Black-hat: realça o que é escuro e estreito",
                "(c) Retângulo de área mínima: 215 px → 3,67 px/mm"]
    w = 2.72
    gap = (8.36 - 3 * w) / 2
    for k, t in enumerate(legendas):
        x = 0.89 + k * (w + gap)
        imagem(s, f"escala_{k + 1}.jpg", x, 1.28, w, w / proporcao(f"escala_{k + 1}.jpg"), alt=t)
        caixa(s, x - 0.1, 1.28 + w / 2 + 0.05, w + 0.2, 0.5, t, tam=10.5)
    caixa(s, 0.79, 3.3, 8.4, 1.8,
          ["{b:Black-hat} (fechamento − imagem, disco de 35 px) realça a tampa e ignora sombras "
           "largas; depois vêm Otsu, abertura e fechamento.",
           "O componente mais alongado (comprimento ≥ 3,5 × largura) é a tampa: "
           "{b:escala = comprimento em px / 58,4 mm}.",
           "{b:Auto-calibração:} cada moeda reconhecida sugere uma escala, e a mediana delas corrige "
           "o erro de medida da tampa."], tam=12, espaco=9)
    notas(s, "FRANCIÉLIO. Para medir em milímetros precisamos de um objeto de tamanho conhecido. "
             "O black-hat destaca objetos escuros e estreitos, como a tampa, e ignora sombras "
             "largas. Depois do Otsu e da morfologia, o retângulo de área mínima dá o comprimento "
             "em pixels. No fim, as próprias moedas reconhecidas refinam a escala pela mediana.")


def slide_abordagem_a(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "A: OTSU + {i:WATERSHED}")
    legendas = ["1. Gradiente (Sobel, L*a*b*)", "2. Limiar de Otsu", "3. Fechar e preencher",
                "4. Abertura", "5. Distância + máximos", "6. Watershed"]
    ar = proporcao("etapa_a_1.jpg")
    w = min(1.72, (3.7 - 0.66) / 2 * ar)
    h = w / ar
    for k, t in enumerate(legendas):
        x, y = 0.89 + (k % 3) * (w + 0.12), 1.28 + (k // 3) * (h + 0.4)
        imagem(s, f"etapa_a_{k + 1}.jpg", x, y, w, h, alt=t)
        caixa(s, x - 0.1, y + h + 0.02, w + 0.2, 0.32, t, tam=9.5)
    x0 = 0.89 + 3 * w + 0.24 + 0.3
    caixa(s, x0 - 0.1, 1.2, 9.3 - x0, 0.7, "45,7%", fonte=TITULO, tam=36, ancora="b")
    caixa(s, x0 - 0.1, 1.9, 9.3 - x0, 0.35, "das 129 moedas foram detectadas", tam=11, cor=CINZA)
    caixa(s, x0 - 0.1, 2.45, 9.3 - x0, 2.6,
          ["Com moedas separadas, funciona bem: 75% de revocação.",
           "Moedas que se tocam viram uma região só: a distância tem um único máximo no aglomerado "
           "(5) e o Watershed não as separa (6).",
           "Com moedas sobrepostas, a revocação cai para 18,8%."], tam=11.5, espaco=7)
    notas(s, "FRANCIÉLIO. A abordagem A segue a sequência clássica: realce de bordas com Sobel, "
             "limiar de Otsu, fechamento e preenchimento de buracos para ter discos sólidos, "
             "abertura para tirar a textura do fundo, transformada de distância e Watershed. "
             "Funciona com moedas separadas, mas o aglomerado da esquerda tem um único máximo de "
             "distância e vira uma região só. Por isso fomos para a abordagem B. Passo para o José.")


def slide_abordagem_b(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "B: TRANSFORMADA DE {i:HOUGH}")
    w = 2.6
    for k, (nome, t) in enumerate([("comparacao_a.jpg", "{b:A:} 1 região para 8 moedas → 0/8"),
                                   ("comparacao_b.jpg", "{b:B:} 8 de 8 moedas · R$ 3,25 (correto)")]):
        x = 0.89 + k * (w + 0.15)
        h = w / proporcao(nome)
        imagem(s, nome, x, 1.28, w, h, alt=re.sub(r"\{b:(.+?)\}", r"\1", t))
        caixa(s, x - 0.1, 1.28 + h + 0.04, w + 0.2, 0.35, t, tam=10.5)
    x0 = 0.89 + 2 * w + 0.15 + 0.35
    caixa(s, x0 - 0.1, 1.22, 9.3 - x0, 3.8,
          ["Cada pixel de borda vota nos círculos que passam por ele; os picos do acumulador são "
           "os centros.",
           "Raios limitados pela escala: {b:9,2 a 15 mm}.",
           "Limiar do acumulador {b:param2 = 24}: o menor valor sem falsos positivos.",
           "Acha moedas sobrepostas: {b:94,6%} das 129 detectadas, nenhum falso positivo."],
          tam=11.5, espaco=8)
    notas(s, "JOSÉ. A transformada de Hough procura círculos diretamente: cada pixel de borda vota "
             "nos círculos que poderiam passar por ele, e os picos de votos são os centros. Como "
             "já sabemos a escala, limitamos o raio entre 9,2 e 15 mm. Escolhemos o limiar do "
             "acumulador varrendo valores: 24 é o menor sem nenhum falso positivo. Na mesma foto em "
             "que A falhou, B encontra as 8 moedas.")


def slide_sistema_final(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "A+B: HOUGH + {i:WATERSHED}")
    legendas = ["1. Círculos do Hough", "2. Marcadores (0,8r)", "3. Relevo: gradiente",
                "4. Watershed", "5. Classificação"]
    w = (8.36 - 4 * 0.1) / 5
    h = w / proporcao("marcadores_1.jpg")
    for k, t in enumerate(legendas):
        x = 0.89 + k * (w + 0.1)
        imagem(s, f"marcadores_{k + 1}.jpg", x, 1.28, w, h, alt=t)
        caixa(s, x - 0.1, 1.28 + h + 0.03, w + 0.2, 0.32, t, tam=9.5)
    caixa(s, 0.79, 1.28 + h + 0.5, 8.4, 1.6,
          ["Cada círculo do Hough vira o marcador de um Watershed sobre o gradiente. Só as zonas de "
           "sobreposição ficam em disputa, e a fronteira se acomoda na borda da moeda de cima.",
           "Assim a cor de cada moeda é medida só na parte visível. Neste conjunto, A+B teve os "
           "mesmos números do Hough: o ganho é a região certa de cada moeda."], tam=13, espaco=10)
    notas(s, "JOSÉ. O sistema final junta as duas ideias. Os centros do Hough viram marcadores: "
             "um disco de 80% do raio, sem as partes que se sobrepõem. O Watershed roda sobre o "
             "gradiente e a fronteira entre duas moedas sobrepostas cai na borda da moeda de cima. "
             "Sendo honestos: nas métricas, A+B empatou com B; o que ganhamos é medir a cor só na "
             "parte visível de cada moeda.")


def slide_classificacao(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "CLASSIFICAÇÃO POR {i:REGRAS}")
    regras = [("Bicolor → R$ 1", "O anel é bem mais amarelo que o centro: Δb* ≥ 8."),
              ("Prateada → 50c", "Otsu no índice de calor a* + b* da própria foto (o balanço de "
                                 "branco muda de uma foto para outra)."),
              ("Douradas → 5, 10, 25c", "Protótipo mais próximo em diâmetro e tom de cobre.")]
    for k, (t, d) in enumerate(regras):
        x = 0.79 + 2.85 * k
        caixa(s, x, 1.15, 0.7, 0.55, f"0{k + 1}", fonte=TITULO, tam=24, ancora="b")
        caixa(s, x + 0.58, 1.15, 2.2, 0.55, t, tam=13, negrito=True, ancora="b")
        caixa(s, x, 1.75, 2.75, 0.75, d, tam=10.5, cor=CINZA)
        imagem(s, f"regra_{k + 1}.png", x + 0.1, 2.55, 2.6,
               alt=f"Gráfico do descritor usado na regra {k + 1}, por classe verdadeira")
    caixa(s, 0.79, 4.55, 8.4, 0.6,
          "Pontos: moedas detectadas, pela classe verdadeira. 117 das 122 (95,9%) receberam o valor "
          "certo.", tam=11, cor=CINZA)
    notas(s, "JOSÉ. A classificação é feita por três regras, nesta ordem. A moeda de 1 real é a "
             "única bicolor: o anel é mais amarelo que o centro. Para separar a prateada das "
             "douradas, um limiar fixo de cor falha porque o celular muda o balanço de branco; "
             "então aplicamos Otsu no índice de calor das moedas da própria foto. Entre as "
             "douradas, o diâmetro e o tom de cobre decidem entre 5, 10 e 25 centavos.")


def slide_resultados(prs, lay, metricas):
    s = prs.slides.add_slide(lay)
    titulo(s, "RESULTADOS NAS {i:18 FOTOS}")
    m = metricas["combinado"]
    pct = lambda v: f"{100 * v:.1f}%".replace(".", ",").replace(",0%", "%")
    destaques = [(pct(m["revocacao"]), f"das moedas detectadas ({m['vp']} de {m['moedas']})"),
                 (pct(m["precisao"]), "de precisão: nenhum falso positivo"),
                 (pct(m["acuracia_classificacao"]), "das detectadas com o valor certo"),
                 (f"{m['total_exato']}/{m['fotos']}",
                  f"fotos com o total exato; erro médio de R$ {m['erro_medio_absoluto_reais']:.2f}"
                  .replace(".", ","))]
    for k, (n, t) in enumerate(destaques):
        x = 0.79 + 2.12 * k
        caixa(s, x, 1.1, 2.05, 0.78, n, fonte=TITULO, tam=38, ancora="b")
        caixa(s, x, 1.9, 2.0, 0.6, t, tam=10.5, cor=CINZA)
    linhas_tab = [["Método", "Revocação", "Classe correta", "Total exato", "Erro médio"]]
    for chave in ("watershed", "hough", "combinado"):
        r = metricas[chave]
        linhas_tab.append([r["nome"], pct(r["revocacao"]), pct(r["acuracia_classificacao"]),
                           f"{r['total_exato']}/{r['fotos']}",
                           f"R$ {r['erro_medio_absoluto_reais']:.2f}".replace(".", ",")])
    tabela(s, 0.89, 2.85, [2.9, 1.35, 1.45, 1.3, 1.36], linhas_tab, destaque=(3,))
    caixa(s, 0.79, 4.45, 8.4, 0.6,
          f"Cerca de {m['tempo_medio_s']:.2f} s por foto, sem treinar nenhum modelo.".replace(".", ",", 1),
          tam=11, cor=CINZA)
    notas(s, "JOSÉ. O sistema final detectou 122 das 129 moedas sem nenhum falso positivo, deu o "
             "valor certo para quase 96% delas e acertou o total exato em 12 das 18 fotos, com "
             "erro médio de 11 centavos. A abordagem A sozinha achou menos da metade das moedas. "
             "B e A+B têm os mesmos números, como comentamos.")


def slide_falhas(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "ONDE O SISTEMA {i:ERRA}")
    legendas = ["(a) Reflexo na madeira: 3 moedas não detectadas",
                "(b) O brilho desloca a borda e o diâmetro",
                "(c) Moeda quase toda coberta",
                "(d) 25 centavos escurecida, com raio menor → 5c"]
    w = 1.98
    gap = (8.36 - 4 * w) / 3
    for k, t in enumerate(legendas):
        x = 0.89 + k * (w + gap)
        imagem(s, f"falha_{k + 1}.jpg", x, 1.28, w, w, alt=t)
        caixa(s, x - 0.1, 3.3, w + 0.2, 0.55, t, tam=10)
    caixa(s, 0.79, 4.0, 8.4, 1.1,
          ["Tracejado branco: moeda que o sistema não encontrou.",
           "Tecido branco e papelão: total exato em {b:10 de 11 fotos}; madeira envernizada: 0 de 3. "
           "Como não há falsos positivos, o erro sempre subestima o total."], tam=11.5, espaco=5)
    notas(s, "JOSÉ. Os erros que sobraram têm causas claras. Na madeira envernizada o reflexo "
             "apaga a borda e o Hough perde moedas. O brilho também desloca a borda, e 2 mm de "
             "erro no diâmetro trocam 10 por 5 centavos. Moedas quase cobertas não têm borda "
             "suficiente. E uma moeda de 25 centavos escurecida, com o raio subestimado, parece "
             "uma de 5.")


def slide_conclusao(prs, lay):
    s = prs.slides.add_slide(lay)
    titulo(s, "EM {i:RESUMO}")
    itens = ["{b:Hough com raios limitados pela escala} foi muito mais robusto que Otsu + Watershed "
             "para moedas que se tocam: 94,6% contra 45,7% das moedas detectadas.",
             "{b:A cor precisa ser relativa à foto:} o Otsu no índice de calor separa prateadas de "
             "douradas mesmo com outro balanço de branco.",
             "{b:Técnicas clássicas bastaram:} total exato em 12 de 18 fotos, sem treinar modelos."]
    for k, t in enumerate(itens):
        y = 1.3 + 0.92 * k
        caixa(s, 0.79, y, 0.85, 0.6, f"0{k + 1}", fonte=TITULO, tam=28, ancora="t")
        caixa(s, 1.65, y + 0.06, 7.55, 0.85, t, tam=12.5)
    caixa(s, 0.79, 4.3, 8.4, 0.6,
          "{b:Próximos passos:} iluminação difusa, referência medida com paquímetro e ajuste de "
          "elipses à borda visível.", tam=11.5, cor=CINZA)
    notas(s, "JOSÉ. Três lições: o Hough com raios limitados pela escala resolve as moedas que se "
             "tocam, onde a segmentação por limiar falha; a cor precisa ser comparada dentro da "
             "própria foto; e técnicas clássicas, bem escolhidas, já resolvem bem o problema. Para "
             "melhorar: luz difusa contra reflexos, medir a tampa com paquímetro e ajustar elipses.")


def slide_obrigado(prs, lay):
    s = prs.slides.add_slide(lay)
    _cabecalho_ufpi(s)
    sub = s.placeholders[1].text_frame
    for k, t in enumerate(["Franciélio Evangelista dos Santos Castro", "José Felipe Lopes da Paz"]):
        p = sub.paragraphs[0] if k == 0 else sub.add_paragraph()
        _runs(p, t, CORPO, 12, TEXTO)
    titulo(s, "{i:OBRIGADO}", tamanho=42)
    caixa(s, 0.79, 4.3, 5.0, 0.8, ["{b:Perguntas?}", "Código, fotos e relatório:",
                                    "github.com/Cieliocas/UniversityWorks"], tam=11, espaco=1)
    imagem(s, "encerramento.jpg", 5.98, 0.90, 2.87, 4.19,
           alt="Moedas separadas sobre lençol estampado com o valor reconhecido de cada uma")
    notas(s, "JOSÉ. Agradecer e abrir para perguntas. O código, as fotos, o gabarito e o relatório "
             "estão no repositório.")


def _registrar_notes_master(prs):
    """O python-pptx cria o mestre de anotações sem listá-lo em <p:notesMasterIdLst>;
    o PowerPoint tolera, mas o Keynote e o QuickLook recusam o arquivo."""
    pres = prs.part._element
    if pres.find(qn("p:notesMasterIdLst")) is not None:
        return
    rid = next((r.rId for r in prs.part.rels.values() if r.reltype == RT.NOTES_MASTER), None)
    if rid is None:
        return
    lista = etree.Element(qn("p:notesMasterIdLst"))
    etree.SubElement(lista, qn("p:notesMasterId")).set(qn("r:id"), rid)
    pres.find(qn("p:sldMasterIdLst")).addnext(lista)


def montar_pptx():
    with open(RAIZ / "resultados" / "metricas.json", encoding="utf-8") as f:
        metricas = json.load(f)
    prs, capa, conteudo = preparar_modelo()
    slide_capa(prs, capa)
    for montar in (slide_roteiro, slide_problema, slide_dados, slide_visao_geral, slide_escala,
                   slide_abordagem_a, slide_abordagem_b, slide_sistema_final, slide_classificacao):
        montar(prs, conteudo)
    slide_resultados(prs, conteudo, metricas)
    slide_falhas(prs, conteudo)
    slide_conclusao(prs, conteudo)
    slide_obrigado(prs, capa)
    _registrar_notes_master(prs)
    prs.save(SAIDA_PPTX)
    print(f"apresentação salva em {SAIDA_PPTX} ({len(prs.slides)} slides)")


# ==========================================================================
# PDF: o PPTX é convertido em HTML (só os tipos de forma usados aqui) e o
# Chrome/Chromium imprime. Sem as fontes do modelo, cai em Didot/Avenir Next.
# ==========================================================================
NAVEGADORES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               "/Applications/Chromium.app/Contents/MacOS/Chromium",
               "google-chrome", "chromium", "chromium-browser", "chrome", "msedge"]
FAMILIA_TITULO = "'Playfair Display Medium', 'Playfair Display', Didot, 'Bodoni 72', serif"
FAMILIA_CORPO = "'DM Sans', 'Avenir Next', 'Helvetica Neue', Arial, sans-serif"
CSS_PDF = """
@page { size: 720pt 405pt; margin: 0; }
html, body { margin: 0; padding: 0; }
.slide { position: relative; width: 720pt; height: 405pt; overflow: hidden;
         background: #%s; break-after: page; }
.slide:last-child { break-after: auto; }
.abs { position: absolute; box-sizing: border-box; }
.txt { display: flex; flex-direction: column; overflow: visible; }
p { margin: 0; line-height: 1.2; overflow-wrap: break-word; }
table.tab { position: absolute; border-collapse: collapse; table-layout: fixed; }
table.tab td { box-sizing: border-box; vertical-align: middle; }
""" % FUNDO


def _pt(emu):
    return emu / 12700


def _cor(formato, padrao=TEXTO):
    """Cor RGB explícita; cores do tema (ex.: as linhas dos layouts) viram o texto padrão."""
    return f"#{formato.rgb}" if formato.type == MSO_COLOR_TYPE.RGB else f"#{padrao}"


def _caixa_css(x, y, w, h):
    return f"left:{_pt(x):.2f}pt;top:{_pt(y):.2f}pt;width:{_pt(w):.2f}pt;height:{_pt(h):.2f}pt;"


def _padrao_placeholder(shape, layout):
    """Tamanho, âncora e alinhamento que o placeholder herda do layout."""
    idx = shape.placeholder_format.idx
    for lp in layout.placeholders:
        if lp.placeholder_format.idx == idx:
            corpo = lp._element.txBody
            nivel = corpo.find(qn("a:lstStyle")).find(qn("a:lvl1pPr"))
            tam = int(nivel.find(qn("a:defRPr")).get("sz")) / 100
            return tam, corpo.bodyPr.get("anchor", "t"), nivel.get("algn", "l")
    return 18.0, "t", "l"


def _html_paragrafos(tf, tam_padrao, alinh_padrao, fonte_padrao):
    import html as _h
    alinh_css = {"l": "left", "ctr": "center", "r": "right"}
    saida = []
    for p in tf.paragraphs:
        al = {PP_ALIGN.CENTER: "center", PP_ALIGN.RIGHT: "right", PP_ALIGN.LEFT: "left"}.get(
            p.alignment, alinh_css.get(alinh_padrao, "left"))
        antes = p.space_before.pt if p.space_before is not None else 0
        spans = []
        for r in p.runs:
            f = r.font
            tam = f.size.pt if f.size is not None else tam_padrao
            familia = FAMILIA_TITULO if (f.name or fonte_padrao).startswith("Playfair") else FAMILIA_CORPO
            cor = _cor(f.color)
            spans.append(f'<span style="font-family:{familia};font-size:{tam}pt;'
                         f'font-weight:{700 if f.bold else 400};'
                         f'font-style:{"italic" if f.italic else "normal"};color:{cor}">'
                         f"{_h.escape(r.text)}</span>")
        saida.append(f'<p style="text-align:{al};margin-top:{antes}pt">{"".join(spans) or "&nbsp;"}</p>')
    return "".join(saida)


def _html_texto(shape, layout, caixa_css):
    tf = shape.text_frame
    tam, anc, alinh = 18.0, "t", "l"
    fonte = CORPO
    if shape.is_placeholder:
        tam, anc, alinh = _padrao_placeholder(shape, layout)
        if shape.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE):
            fonte = TITULO
    anc = {MSO_ANCHOR.TOP: "t", MSO_ANCHOR.MIDDLE: "ctr", MSO_ANCHOR.BOTTOM: "b"}.get(tf.vertical_anchor, anc)
    justifica = {"t": "flex-start", "ctr": "center", "b": "flex-end"}[anc]
    pad = (f"padding:{_pt(tf.margin_top):.2f}pt {_pt(tf.margin_right):.2f}pt "
           f"{_pt(tf.margin_bottom):.2f}pt {_pt(tf.margin_left):.2f}pt;")
    return (f'<div class="abs txt" style="{caixa_css}{pad}justify-content:{justifica}">'
            f"{_html_paragrafos(tf, tam, alinh, fonte)}</div>")


def _html_linha(shape):
    cor = _cor(shape.line.color)
    larg = _pt(shape.line.width) if shape.line.width else 0.75
    return (f'<svg class="abs" style="left:0;top:0;width:720pt;height:405pt" viewBox="0 0 720 405">'
            f'<line x1="{_pt(shape.begin_x):.2f}" y1="{_pt(shape.begin_y):.2f}" '
            f'x2="{_pt(shape.end_x):.2f}" y2="{_pt(shape.end_y):.2f}" '
            f'stroke="{cor}" stroke-width="{larg}"/></svg>')


def _html_tabela(shape):
    tbl = shape.table
    partes = [f'<table class="tab" style="left:{_pt(shape.left):.2f}pt;top:{_pt(shape.top):.2f}pt;'
              f'width:{_pt(shape.width):.2f}pt"><colgroup>']
    partes += [f'<col style="width:{_pt(c.width):.2f}pt">' for c in tbl.columns]
    partes.append("</colgroup>")
    for i, linha_t in enumerate(tbl.rows):
        partes.append(f'<tr style="height:{_pt(linha_t.height):.2f}pt">')
        for j in range(len(tbl.columns)):
            c = tbl.cell(i, j)
            bordas = ""
            tc_pr = c._tc.tcPr
            for tag, lado in (("a:lnT", "top"), ("a:lnB", "bottom")):
                el = tc_pr.find(qn(tag)) if tc_pr is not None else None
                if el is not None and int(el.get("w", "0")) > 0:
                    bordas += f"border-{lado}:{_pt(int(el.get('w'))):.2f}pt solid #{TEXTO};"
            pad = (f"padding:{_pt(c.margin_top):.2f}pt {_pt(c.margin_right):.2f}pt "
                   f"{_pt(c.margin_bottom):.2f}pt {_pt(c.margin_left):.2f}pt;")
            partes.append(f'<td style="{pad}{bordas}">{_html_paragrafos(c.text_frame, 11, "l", CORPO)}</td>')
        partes.append("</tr>")
    partes.append("</table>")
    return "".join(partes)


def pptx_para_html(caminho, pasta_imagens):
    prs = Presentation(caminho)
    paginas, n_img = [], 0
    for slide in prs.slides:
        layout = slide.slide_layout
        partes = ['<section class="slide">']
        partes += [_html_linha(sh) for sh in layout.shapes if sh._element.tag == qn("p:cxnSp")]
        for sh in slide.shapes:
            css = _caixa_css(sh.left, sh.top, sh.width, sh.height)
            if sh._element.tag == qn("p:cxnSp"):
                partes.append(_html_linha(sh))
            elif sh._element.tag == qn("p:pic"):
                n_img += 1
                arq = pasta_imagens / f"img{n_img}.{sh.image.ext}"
                arq.write_bytes(sh.image.blob)
                partes.append(f'<img class="abs" src="{arq.name}" style="{css}">')
            elif getattr(sh, "has_table", False) and sh.has_table:
                partes.append(_html_tabela(sh))
            else:
                if sh._element.tag == qn("p:sp") and not sh.is_placeholder and \
                        sh._element.spPr.find(qn("a:prstGeom")) is not None and \
                        sh._element.spPr.find(qn("a:prstGeom")).get("prst") == "ellipse":
                    fundo = _cor(sh.fill.fore_color) if sh.fill.type == 1 else "transparent"
                    partes.append(f'<div class="abs" style="{css}border-radius:50%;'
                                  f'border:{_pt(sh.line.width):.2f}pt solid #{TEXTO};background:{fundo}"></div>')
                if sh.has_text_frame and sh.text_frame.text.strip():
                    partes.append(_html_texto(sh, layout, css))
        partes.append("</section>")
        paginas.append("".join(partes))
    return (f'<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><style>{CSS_PDF}</style>'
            f'</head><body>{"".join(paginas)}</body></html>')


def _navegador():
    for c in NAVEGADORES:
        caminho = c if Path(c).exists() else shutil.which(c)
        if caminho:
            return caminho
    sys.exit("o PDF precisa do Google Chrome ou do Chromium instalado")


def gerar_pdf():
    tmp = Path(tempfile.mkdtemp())
    try:
        pagina = tmp / "apresentacao.html"
        pagina.write_text(pptx_para_html(SAIDA_PPTX, tmp), encoding="utf-8")
        subprocess.run([_navegador(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        "--virtual-time-budget=15000", f"--print-to-pdf={SAIDA_PDF}", pagina.as_uri()],
                       capture_output=True, check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"PDF salvo em {SAIDA_PDF}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pdf", action="store_true", help="também gera o PDF (precisa do Chrome)")
    ap.add_argument("--sem-figuras", action="store_true", help="reaproveita as figuras já geradas")
    args = ap.parse_args()
    if not args.sem_figuras:
        gerar_figuras()
    montar_pptx()
    if args.pdf:
        gerar_pdf()


if __name__ == "__main__":
    main()
