"""Parâmetros globais do sistema de contagem e reconhecimento de moedas.

Todos os valores em pixels referem-se à imagem já reduzida pelo fator ESCALA.
"""

# As fotos originais têm 4080x3060 px. Trabalhamos em 1/4 da resolução
# (1020x765 px): é suficiente para medir as moedas e deixa o processamento
# ~16x mais rápido.
ESCALA = 0.25

# Objeto de referência: tampa de caneta preta presente em todas as fotos.
# Comprimento calibrado na foto33 (moedas separadas, diâmetros oficiais
# conhecidos). Pode ser substituído pela medida feita com uma régua.
COMPRIMENTO_TAMPA_MM = 58.4

# Moedas da 2ª família do Real em circulação (dados do Banco Central).
# A moeda de 1 centavo (17 mm) deixou de ser cunhada em 2004 e não aparece
# no dataset, por isso não foi incluída.
MOEDAS = {
    "5c": {"valor": 0.05, "diametro_mm": 22.0, "cor": "cobre"},
    "10c": {"valor": 0.10, "diametro_mm": 20.0, "cor": "dourada"},
    "25c": {"valor": 0.25, "diametro_mm": 25.0, "cor": "dourada"},
    "50c": {"valor": 0.50, "diametro_mm": 23.0, "cor": "prateada"},
    "1R": {"valor": 1.00, "diametro_mm": 27.0, "cor": "bicolor"},
}
CLASSES = list(MOEDAS)

# Faixa de raios plausíveis (mm) usada para filtrar regiões e para o Hough.
# O mínimo (9,2 mm) fica abaixo do raio da moeda de 10c (10 mm) e acima do
# raio do núcleo prateado da moeda de R$ 1 (~8,6 mm), que é um círculo forte
# e seria confundido com uma moeda de 50c.
RAIO_MIN_MM = 9.2
RAIO_MAX_MM = 15.0
