"""Extrai feições OPUNIT e identifica sobreposições com área positiva."""

import logging
import os
from pathlib import Path

import geopandas as gpd
import yaml
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
from shapely.ops import unary_union


DIR_PROJETO = Path(__file__).resolve().parent.parent
with open(DIR_PROJETO / "config.yaml", "r", encoding="utf-8") as arquivo:
    CFG = yaml.safe_load(arquivo)

DIR_RAIZ = Path(os.environ.get("DIR_RAIZ", CFG["global"]["dir_raiz"]))
if not DIR_RAIZ.is_absolute():
    DIR_RAIZ = DIR_PROJETO / DIR_RAIZ

DIR_SAIDA = Path(CFG["global"]["dir_saida"])
if not DIR_SAIDA.is_absolute():
    DIR_SAIDA = DIR_PROJETO / DIR_SAIDA

SHP_MASCARA = DIR_RAIZ / CFG["prodes"]["shp_mascara"]
CRS_AREA = CFG["global"]["crs_area"]
GPKG_SAIDA = DIR_SAIDA / "analise_opunits.gpkg"
CSV_SAIDA = DIR_SAIDA / "intersecoes_opunits.csv"

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
log = logging.getLogger("analise_opunits")


def obter_poligonos(geometry):
    """Retorna apenas as partes poligonais de uma interseção."""
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    if isinstance(geometry, GeometryCollection):
        partes = [
            parte
            for item in geometry.geoms
            if (parte := obter_poligonos(item)) is not None
        ]
        return unary_union(partes) if partes else None
    return None


def analisar_intersecoes(opunits: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    projetadas = opunits.to_crs(CRS_AREA).reset_index(drop=True)
    projetadas.geometry = projetadas.geometry.make_valid()
    indice_espacial = projetadas.sindex
    intersecoes = []

    for indice_a, geometria_a in enumerate(projetadas.geometry):
        candidatos = indice_espacial.query(geometria_a, predicate="intersects")
        for indice_b in candidatos:
            indice_b = int(indice_b)
            if indice_b <= indice_a:
                continue

            feicao_a = projetadas.iloc[indice_a]
            feicao_b = projetadas.iloc[indice_b]
            geometria = obter_poligonos(
                geometria_a.intersection(feicao_b.geometry)
            )
            if geometria is None or geometria.is_empty or geometria.area <= 0:
                continue

            intersecoes.append(
                {
                    "OBJECTID_1": feicao_a["OBJECTID"],
                    "Opunit_1": feicao_a["Opunit"],
                    "OBJECTID_2": feicao_b["OBJECTID"],
                    "Opunit_2": feicao_b["Opunit"],
                    "mesma_opunit": feicao_a["Opunit"] == feicao_b["Opunit"],
                    "area_intersec_ha": geometria.area / 10_000,
                    "geometry": geometria,
                }
            )

    colunas = [
        "OBJECTID_1",
        "Opunit_1",
        "OBJECTID_2",
        "Opunit_2",
        "mesma_opunit",
        "area_intersec_ha",
        "geometry",
    ]
    return gpd.GeoDataFrame(
        intersecoes, columns=colunas, geometry="geometry", crs=CRS_AREA
    )


def main() -> None:
    if not SHP_MASCARA.is_file():
        raise FileNotFoundError(f"Shapefile não encontrado: {SHP_MASCARA}")

    mascara = gpd.read_file(SHP_MASCARA)
    if mascara.crs is None:
        raise ValueError(f"O shapefile não possui CRS definido: {SHP_MASCARA}")
    if "Opunit" not in mascara.columns or "OBJECTID" not in mascara.columns:
        raise ValueError("A máscara precisa conter os campos 'Opunit' e 'OBJECTID'.")

    opunits = mascara.loc[
        mascara["Opunit"].notna()
        & mascara["Opunit"].astype(str).str.strip().ne("")
    ].copy()
    if opunits.empty:
        raise ValueError("Nenhuma feição com valor de Opunit foi encontrada.")

    geometria_ausente = opunits.geometry.isna() | opunits.geometry.is_empty
    if geometria_ausente.any():
        log.warning(
            "%s feições OPUNIT sem geometria válida foram excluídas.",
            int(geometria_ausente.sum()),
        )
        opunits = opunits.loc[~geometria_ausente].copy()

    invalidas = int((~opunits.geometry.is_valid).sum())
    if invalidas:
        log.warning("Corrigindo %s geometrias inválidas com make_valid.", invalidas)
        opunits.geometry = opunits.geometry.make_valid()

    intersecoes = analisar_intersecoes(opunits)
    DIR_SAIDA.mkdir(parents=True, exist_ok=True)

    if GPKG_SAIDA.exists():
        GPKG_SAIDA.unlink()
    opunits.to_file(GPKG_SAIDA, layer="opunits", driver="GPKG")
    if not intersecoes.empty:
        intersecoes_saida = intersecoes.to_crs(opunits.crs)
        intersecoes_saida.to_file(
            GPKG_SAIDA, layer="intersecoes", driver="GPKG", mode="a"
        )
    else:
        log.info("Nenhuma interseção com área positiva foi encontrada.")

    intersecoes.drop(columns="geometry").to_csv(
        CSV_SAIDA, index=False, encoding="utf-8-sig"
    )

    mesma_opunit = int(intersecoes["mesma_opunit"].sum())
    log.info("Feições OPUNIT extraídas: %s", len(opunits))
    log.info(
        "Pares com interseção de área positiva: %s (%s da mesma Opunit; %s de Opunits diferentes)",
        len(intersecoes),
        mesma_opunit,
        len(intersecoes) - mesma_opunit,
    )
    log.info(
        "Soma das áreas das interseções por par: %.4f ha",
        intersecoes["area_intersec_ha"].sum(),
    )
    log.info("GeoPackage: %s", GPKG_SAIDA)
    log.info("Tabela CSV: %s", CSV_SAIDA)


if __name__ == "__main__":
    main()
