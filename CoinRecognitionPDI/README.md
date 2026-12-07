# 🪙 Contagem e Reconhecimento Automático de Moedas

Trabalho final da disciplina **Processamento Digital de Imagens** (UFPI – CCN, período 2026.2), ministrada pelo Prof. Kelson Romulo Teixeira Aires. Opção 01 do enunciado.

**Autores:** Franciélio Evangelista dos Santos Castro e José Felipe Lopes da Paz

O sistema recebe uma foto de moedas brasileiras (2ª família do Real) sobre uma superfície, encontra cada moeda (inclusive quando estão encostadas ou umas sobre as outras), reconhece o valor de cada uma e informa a **contagem** e o **valor total em reais**.

<p align="center">
  <img src="resultados/anotadas/foto44.jpg" width="48%" alt="Resultado em moedas sobrepostas sobre tecido branco: 8 moedas, total R$ 3,25">
  <img src="resultados/anotadas/foto71.jpg" width="48%" alt="Resultado em moedas separadas sobre papelão: 8 moedas, total R$ 3,65">
</p>

📄 [Relatório (formato SBC)](relatorio/relatorio.pdf) · 🎞️ [Apresentação](apresentacao/apresentacao.pdf)

---

## 🧭 Como funciona

| Etapa | Técnica (conteúdo da disciplina) |
| :--- | :--- |
| Pré-processamento | Redução de escala (1/4) e **filtro Gaussiano** (σ = 2) |
| Escala em mm | Tampa de caneta preta como objeto de referência: **black-hat**, **Otsu**, abertura/fechamento e retângulo de área mínima → px/mm |
| **Abordagem A** | **Realce de bordas** (gradiente de Sobel nos canais L\*a\*b\*) → **Otsu** → **fechamento** → **preenchimento de buracos** → **abertura** → **transformada de distância** → **Watershed** |
| **Abordagem B** | **Transformada de Hough para círculos**, com a faixa de raios limitada pela escala da tampa |
| Sistema final (A+B) | Centros do Hough usados como **marcadores do Watershed** sobre o gradiente: separa a parte visível de cada moeda sobreposta |
| Descritores | Forma/tamanho (área, **diâmetro equivalente**, **circularidade**) e cor (**HSV** e **L\*a\*b\***: índice de calor a\*+b\*, diferença anel − centro) |
| Classificação | Regras simples: bicolor → R$ 1; **Otsu na cor** da própria foto separa prateadas de douradas; diâmetro + tom de cobre separam 5, 10 e 25 centavos |
| Valor total | Soma dos valores reconhecidos |

| Moeda | 5 centavos | 10 centavos | 25 centavos | 50 centavos | 1 real |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Diâmetro | 22 mm | 20 mm | 25 mm | 23 mm | 27 mm |
| Cor | cobre | dourada | dourada | prateada | bicolor |

## 📊 Resultados

18 fotos tiradas com celular, 4 fundos (lençol estampado, tecido branco, madeira, papelão), moedas separadas, encostadas e sobrepostas, 129 moedas anotadas à mão em [`dataset/gabarito.json`](dataset/gabarito.json).

| Método | Precisão | Revocação | Contagem exata | Classe correta (detectadas) | Acerto fim a fim | Total exato | Erro médio |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A: Otsu + Watershed | 98,3% | 45,7% | 5/18 | 81,4% | 37,2% | 4/18 | R$ 1,64 |
| B: Hough | 100% | 94,6% | 13/18 | 95,9% | 90,7% | 12/18 | R$ 0,11 |
| **A+B: Hough + Watershed** | **100%** | **94,6%** | **13/18** | **95,9%** | **90,7%** | **12/18** | **R$ 0,11** |

- A abordagem A funciona com moedas separadas, mas une moedas que se tocam numa só região (a transformada de distância tem um único máximo no aglomerado).
- O Hough encontra moedas sobrepostas; com o fundo de tecido branco e de papelão, o sistema acertou o valor total de 10 das 11 fotos.
- As falhas restantes vêm de reflexos na madeira, moedas quase totalmente cobertas e de moedas de 25 centavos escurecidas com raio subestimado (confundidas com 5 centavos).

Todas as métricas, tabelas por foto e figuras estão em [`resultados/`](resultados).

## 🚀 Como executar

Requer Python 3.10 ou mais recente.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Uma foto:

```bash
python contar_moedas.py dataset/imagens/foto21.jpg
```

```
Escala: 3.63 px/mm pela tampa -> 3.70 px/mm após auto-calibração
 #  moeda        diâm. (mm)  grupo de cor     valor
 1  10 centavos        20.1  dourada        R$ 0,10
 ...
Total: 7 moedas = R$ 2,65
```

Opções: `--metodo watershed|hough|combinado` e `--saida arquivo.jpg`.

Avaliação completa (métricas, tabelas e figuras do relatório, cerca de 30 s):

```bash
python avaliar.py
```

Relatório e slides (opcional):

```bash
cd relatorio && tectonic relatorio.tex && cd ..          # ou xelatex, duas vezes
pip install python-pptx
python apresentacao/gerar_apresentacao.py --pdf          # PDF impresso pelo Chrome/Chromium
```

> A foto precisa conter a tampa de caneta preta usada como referência. O comprimento dela (58,4 mm) está em `moedas/config.py` (`COMPRIMENTO_TAMPA_MM`); com outro objeto de referência, basta trocar esse valor.

## 📁 Estrutura

```
CoinRecognitionPDI/
├── contar_moedas.py      # uso: uma foto -> moedas e valor total
├── avaliar.py            # avaliação nas 18 fotos + figuras
├── moedas/
│   ├── config.py         # escala, especificações das moedas
│   ├── segmentacao.py    # filtragem, bordas, Otsu, morfologia, Watershed, Hough
│   ├── descritores.py    # área, diâmetro, circularidade, cor (HSV/Lab)
│   ├── classificacao.py  # regras de decisão e valor total
│   ├── pipeline.py       # encadeamento das etapas
│   ├── avaliacao.py      # casamento com o gabarito, matriz de confusão
│   └── visualizacao.py   # desenho dos resultados
├── dataset/
│   ├── imagens/          # 18 fotos originais (4080 × 3060)
│   └── gabarito.json     # posição, raio e valor de cada moeda
├── resultados/           # métricas (.json/.csv), fotos anotadas e figuras
├── relatorio/            # relatório SBC (LaTeX + PDF)
└── apresentacao/         # slides (PPTX + PDF) e o script que os gera
```
