# Análise Zonal – Estoque de Carbono (Docker)

Os scripts `Zonal_shp.py` e `Prodes_Overlay_one_year.py` são executados em contêineres Docker. Não é necessário instalar Python, GDAL ou as dependências do projeto no computador.

O `docker-compose.yml` monta a pasta do projeto em `/app`. Os dados de entrada ficam em `inputs/`, conforme os caminhos definidos em `config.yaml`, e os resultados e logs são gravados em `output/`.

---

# Estrutura do Projeto

```text
docker/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── config.yaml
├── inputs/
│   ├── Dados/             # Rasters, shapefiles de supressão e GeoPackages PRODES
│   ├── Shape/             # Máscara da área de interesse
│   └── Tabela/            # processamentos.csv
├── output/                # Criada automaticamente; recebe resultados e logs
└── scripts/
    ├── Zonal_shp.py
    ├── Prodes_Overlay.py
    └── Prodes_Overlay_one_year.py
```

---

# Como funciona

O projeto utiliza dois arquivos de configuração:

| Arquivo | Responsabilidade |
| --- | --- |
| `config.yaml` | Define os caminhos dos dados, estados, produtos, padrões de nomes dos rasters e parâmetros globais. |
| `inputs/Tabela/processamentos.csv` | Define os processamentos PRODES (período, bioma, camada de origem e nome de saída). |

O serviço `prodes` executa `Prodes_Overlay_one_year.py` por padrão. Para processamentos anuais, esse script usa o raster do ano anterior ao ano do PRODES. O script `Prodes_Overlay.py` usa o raster do mesmo ano. Ambos leem as mesmas configurações e o mesmo CSV.

## Fluxogramas

Os diagramas Mermaid com a visão detalhamento dos dois processamentos estão em [`docs/fluxograma/`](docs/fluxograma/):

* [`pipeline_zonal.mmd`](docs/fluxograma/pipeline_zonal.mmd) — análise zonal de supressões.
* [`pipeline_prodes.mmd`](docs/fluxograma/pipeline_prodes.mmd) — cruzamento PRODES e extração dos dados dos rasters.

---

# Pré-requisitos

* Docker Desktop 4.x ou superior com backend WSL 2; **ou**
* Docker Engine instalado e em execução no WSL 2, com Docker Compose v2 (`docker compose`)
* Git Bash ou PowerShell para usar o Docker Desktop; para o Docker Engine no WSL 2, use o terminal da distribuição WSL.

> **Importante:** Use uma das opções de Docker acima e verifique se o Docker está em execução antes de executar qualquer comando.

---

# Configuração Inicial

1. Verifique se os dados de entrada estão nos caminhos usados pelo `config.yaml`, dentro de `inputs/`.
2. Edite o `config.yaml` para ajustar caminhos, estados, produtos e parâmetros, se necessário.
3. Edite `inputs/Tabela/processamentos.csv` para incluir ou alterar as regras PRODES.

Por padrão, `global.dir_raiz` aponta para `inputs` e `global.dir_saida` para `output`.

## Configurar `inputs/Tabela/processamentos.csv`

Cada linha define **um** processamento do PRODES. Colunas:

| Coluna         | Descrição                                                                                   |
| -------------- | --------------------------------------------------------------------------------------------- |
| `chave`        | Identificador único, usado para rodar um processamento específico (ex.: `anual_bio`).        |
| `nome`         | Nome descritivo (apenas informativo).                                                        |
| `tipo`         | `anual` (série de anos) ou `acumulado` (um único raster/ano fixo).                            |
| `ano_inicio`   | Primeiro ano da série (somente para `tipo=anual`).                                            |
| `ano_fim`      | **Último ano incluído** na série (somente para `tipo=anual`) — o script já ajusta o `range()` internamente, não é necessário somar +1. |
| `ano_raster`   | Ano fixo do raster (somente para `tipo=acumulado`).                                            |
| `gpkg`         | `amazonia` ou `mata` — bioma/GeoPackage de origem.                                             |
| `layer`        | Nome da camada dentro do GeoPackage do PRODES.                                                |
| `saida_base`   | Prefixo do nome da camada/arquivo de saída.                                                   |

Linhas vazias em colunas não aplicáveis ao `tipo` (por exemplo, `ano_raster` em processamentos anuais) devem ficar em branco. Para `tipo=anual`, `ano_fim` é inclusivo. No script padrão `Prodes_Overlay_one_year.py`, confirme também a existência do raster do ano anterior ao intervalo PRODES.

Observação: Apesar de não estar em uso o processamento acumulado no `config.yaml`, foi mantido a lógica do processamento pelos scripts.

---

# Construindo a imagem Docker

Execute o build na primeira utilização:

```bash
docker compose build
```

Também será necessário executar novamente caso ocorra alguma destas situações:

* alteração do `Dockerfile`;
* alteração do `requirements.txt`;
* atualização da imagem base do Python.

Alterações em:

* scripts Python;
* `config.yaml`;
* `inputs/Tabela/processamentos.csv`;

não exigem reconstrução da imagem, pois a pasta do projeto é montada em `/app`.

---

# Fluxo de Utilização

Após o build inicial, o fluxo normal será:

1. Atualizar os dados de entrada em `inputs/`, quando necessário.
2. Editar `config.yaml` e/ou `inputs/Tabela/processamentos.csv`.
3. Executar o processamento.

Não é necessário refazer o build após alterações nos dados, scripts ou arquivos de configuração.

---

# Executando os Scripts

## Análise Zonal

```bash
docker compose run --rm zonal
```

---

## Processamento PRODES

Executa todos os processamentos definidos em `inputs/Tabela/processamentos.csv`, para todos os produtos de `config.yaml`. `--no-deps` evita iniciar também o serviço `zonal`.

```bash
docker compose run --rm --no-deps prodes
```

---

## Extrair OPUNIT e analisar sobreposições

O script `scripts/Analisar_Opunits.py` extrai as feições que possuem valor no campo `Opunit` da máscara configurada em `prodes.shp_mascara`. Ele corrige geometrias inválidas antes de calcular as interseções e registra somente sobreposições com área positiva; contatos apenas por linha ou ponto não são contados. Cada par de feições é listado uma única vez, inclusive quando ambas pertencem à mesma OPUNIT.

```bash
docker compose run --rm --no-deps zonal python scripts/Analisar_Opunits.py
```

O script grava `output/analise_opunits.gpkg`, com a camada `opunits` e, quando há sobreposições, a camada `intersecoes`. Também grava `output/intersecoes_opunits.csv` com os identificadores, nomes, indicação de mesma OPUNIT e área de cada par. A soma de áreas impressa no log é uma soma por par e pode contar a mesma área mais de uma vez quando há sobreposição entre três ou mais feições.

---

## Analisar sobreposições nas entradas PRODES e Zonal

O script `scripts/Analisar_Intersecoes.py` verifica cada camada PRODES indicada em `inputs/Tabela/processamentos.csv` e cada shapefile do Zonal configurado em `config.yaml`, separadamente. No PRODES, respeita os estados e intervalos de anos configurados para o processamento. Fontes ausentes são registradas no resumo; contatos apenas por linha ou ponto não são contados como sobreposição.

```bash
docker compose run --rm --no-deps zonal python scripts/Analisar_Intersecoes.py
```

Os resultados são gravados em `output/intersecoes_prodes_zonal.gpkg` (geometrias das interseções), `output/intersecoes_prodes_zonal.csv` (identificadores e atributos dos pares) e `output/resumo_intersecoes_prodes_zonal.csv` (contagens e áreas por fonte). Todas as interseções de área positiva são mantidas, sem limite mínimo de área; portanto, o relatório também inclui sobreposições muito pequenas. A soma de áreas é calculada por par e pode contar a mesma área mais de uma vez em sobreposições entre três ou mais feições. O script é somente diagnóstico: não altera os processamentos PRODES nem Zonal.

---

## Executar apenas um processamento

Use a `chave` definida no `processamentos.csv`:

```bash
docker compose run --rm --no-deps prodes python scripts/Prodes_Overlay_one_year.py anual_bio
```

---

## Executar um processamento e um produto específico

Use a `chave` do CSV seguida da chave do produto no `config.yaml` (`biomassa` ou `solo`):

```bash
docker compose run --rm --no-deps prodes python scripts/Prodes_Overlay_one_year.py anual_bio biomassa
```

As chaves de exemplo (`anual_bio` e `biomassa`) correspondem ao CSV e ao catálogo atuais. Para usar a versão que seleciona o raster do mesmo ano do PRODES, substitua `Prodes_Overlay_one_year.py` por `Prodes_Overlay.py` no comando.

---

# Onde ficam os resultados?

Os scripts criam automaticamente a pasta `output/` ao iniciar e gravam nela todos os arquivos de resultado e logs. No computador, ela fica ao lado do `docker-compose.yml`.

Como essa pasta do projeto é montada em `/app` no contêiner, os arquivos permanecem disponíveis no computador após o encerramento do contêiner.

Exemplo de arquivos gerados:

```text
Docker/output/
├── amazonia_bio_2008_2025_biomassa.xlsx
├── resultados_amazonia.gpkg
├── resultados_mata_atlantica.gpkg
├── zonal_log_20260101_120000.log
├── prodes_log_20260101_120500.log
└── ...
```

---

# Estrutura dos Volumes Docker

O `docker-compose.yml` monta toda a pasta do projeto no contêiner:

```text
Computador
│
└── Docker/
    ├── config.yaml ────────────────────┐
    ├── inputs/                         │
    ├── scripts/                        ├──► /app (contêiner)
    └── output/                         │
                                        ┘

Docker
│
├── Python 3.13
├── GDAL
├── GeoPandas
├── Rasterio
├── ExactExtract
└── Demais dependências
```

---

# Depuração

## Ver logs em tempo real

```bash
docker compose logs -f zonal
```

---

## Acessar o terminal do contêiner

```bash
docker compose run --rm --entrypoint bash zonal
```

Exemplos de comandos dentro do contêiner:

```bash
ls /app/inputs
ls /app/inputs/Dados

python scripts/Zonal_shp.py
```

---

# Solução de Problemas

| Problema | Possível causa | Solução |
| --- | --- | --- |
| Arquivo ou caminho não encontrado | Dados ausentes ou caminho incorreto em `config.yaml` | Confira se o arquivo existe dentro de `inputs/` no caminho configurado. |
| `KeyError` | Campo ausente ou incorreto em `config.yaml` ou no CSV | Confira a estrutura do YAML e os nomes das colunas/chaves. |
| Falha ao abrir raster ou shapefile | Arquivo ausente ou incompleto | Confirme se os dados e os arquivos auxiliares do shapefile estão em `inputs/`. |
| `KeyError` ao selecionar um processamento ou produto | Chave informada não existe no CSV ou em `config.yaml` | Use uma `chave` de `inputs/Tabela/processamentos.csv` e um produto cadastrado (`biomassa` ou `solo`). |

---

# Observações

* Não é necessário criar `.env`: os caminhos padrão são definidos em `config.yaml` e os dados ficam em `inputs/`.
* `config.yaml` controla os parâmetros globais, os dados de entrada e o catálogo de produtos.
* `inputs/Tabela/processamentos.csv` controla as regras de cada processamento PRODES.
* Os resultados são gravados em `output/`, disponível no computador porque a pasta do projeto é montada em `/app`.
* Reconstrua a imagem apenas após alterações no `Dockerfile`, em `requirements.txt` ou na imagem base.
