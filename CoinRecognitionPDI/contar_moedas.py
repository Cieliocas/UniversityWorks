#!/usr/bin/env python3
"""Conta e reconhece as moedas de uma foto e informa o valor total.

    python contar_moedas.py dataset/imagens/foto21.jpg
    python contar_moedas.py minha_foto.jpg --metodo hough --saida resultado.jpg

A foto deve conter, além das moedas, uma tampa de caneta preta (objeto de
referência de escala), sobre um fundo liso ou pouco texturizado.
"""

import argparse
from pathlib import Path

import cv2

from moedas import config, pipeline
from moedas import visualizacao as vis


def main():
    ap = argparse.ArgumentParser(description="Contagem e reconhecimento de moedas (R$).")
    ap.add_argument("imagem", type=Path, help="caminho da foto")
    ap.add_argument("--metodo", choices=pipeline.METODOS, default="combinado",
                    help="watershed (A), hough (B) ou combinado (A+B, padrão)")
    ap.add_argument("--saida", type=Path, help="imagem anotada (padrão: resultados/<nome>_resultado.jpg)")
    ap.add_argument("--mostrar", action="store_true", help="abre uma janela com o resultado")
    args = ap.parse_args()

    res = pipeline.processar(args.imagem, args.metodo)
    moedas = sorted(res["moedas"], key=lambda d: (d["cy"], d["cx"]))

    print(f"Escala: {res['px_mm_tampa']:.2f} px/mm pela tampa -> {res['px_mm']:.2f} px/mm após auto-calibração")
    print(f"{'#':>2}  {'moeda':<12} {'diâm. (mm)':>10}  {'grupo de cor':<13} {'valor':>8}")
    for k, d in enumerate(moedas, start=1):
        valor = config.MOEDAS[d["classe"]]["valor"]
        print(f"{k:>2}  {vis.NOMES[d['classe']]:<12} {d['d_mm']:>10.1f}  {d['grupo']:<13} "
              f"{'R$ ' + f'{valor:.2f}'.replace('.', ','):>8}")
    print(f"Total: {len(moedas)} moedas = R$ {res['total']:.2f}".replace(".", ","))

    saida = args.saida or Path(__file__).resolve().parent / "resultados" / f"{args.imagem.stem}_resultado.jpg"
    saida.parent.mkdir(parents=True, exist_ok=True)
    anotada = vis.anotar(res["img"], moedas, res["total"])
    cv2.imwrite(str(saida), anotada)
    print(f"Imagem anotada: {saida}")
    if args.mostrar:
        cv2.imshow("moedas", anotada)
        cv2.waitKey(0)


if __name__ == "__main__":
    main()
