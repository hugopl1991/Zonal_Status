"""Analisa sobreposições entre feições das entradas PRODES e Zonal."""

import csv
import logging
import os
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio
import yaml
from shapely import force_2d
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

CRS_AREA = CFG["global"]["crs_area"]
ESTADOS_PRODES = CFG["prodes"]["estados"]
CAMPO_ESTADO = CFG["prodes"]["state_gpkg"]
CAMPO_ANO = CFG["prodes"]["year_gpkg"]
ARQUIVO_PROCESSAMENTOS = (
    DIR_RAIZ / CFG["prodes"]["processamentos_csv"]
)
GPKG_SAIDA = DIR_SAIDA / "intersecoes_prodes_zonal.gpkg"
CSV_PARES = DIR_SAIDA / "intersecoes_prodes_zonal.csv"
CSV_RESUMO = DIR_SAIDA / "resumo_intersecoes_prodes_zonal.csv"
TAMANHO_BLOCO = 20_000

COLUNAS_PARES = [
    "dataset",
    "tipo",
    "fid_1",
    "fid_2",
    "state_1",
    "state_2",
    "year_1",
    "year_2",
    "key_1",
    "key_2",
    "opunit_1",
    "opunit_2",
    "same_opunit",
    "area_ha",
    "geometry",
]

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
log = logging.getLogger("analise_intersecoes")


def field_names(info: dict) -> dict[str, str]:
    return {str(name).casefold(): str(name) for name in info["fields"]}


def get_text(row, field: str | None) -> str:
    if field is None:
        return ""
    value = row[field]
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def polygonal_part(geometry):
    if isinstance(geometry, Polygon):
        return MultiPolygon([geometry])
    if isinstance(geometry, MultiPolygon):
        return geometry
    if isinstance(geometry, GeometryCollection):
        parts = [
            polygon
            for item in geometry.geoms
            if (polygon := polygonal_part(item)) is not None
        ]
        if not parts:
            return None
        merged = unary_union(parts)
        if isinstance(merged, Polygon):
            return MultiPolygon([merged])
        if isinstance(merged, MultiPolygon):
            return merged
    return None


def build_sources() -> list[dict]:
    processamentos = pd.read_csv(ARQUIVO_PROCESSAMENTOS)
    sources = []

    for _, row in processamentos.iterrows():
        gpkg_key = str(row["gpkg"])
        source = {
            "dataset": str(row["chave"]),
            "tipo": "prodes",
            "path": DIR_RAIZ / CFG["prodes"][f"gpkg_{gpkg_key}"],
            "layer": str(row["layer"]),
            "where": None,
            "fallback_state": "",
        }
        sources.append(source)

    zonal = CFG["zonal"]
    for year, year_cfg in zonal["anos"].items():
        for semester, pattern in year_cfg["semestres"]:
            for state in zonal["estados"]:
                path = (
                    DIR_RAIZ
                    / year_cfg["pasta_shape"]
                    / pattern.format(estado=state)
                )
                dataset = "_".join(
                    part
                    for part in (
                        "zonal",
                        str(year),
                        str(semester),
                        str(state),
                        path.stem,
                    )
                    if part
                )
                sources.append(
                    {
                        "dataset": dataset,
                        "tipo": "zonal",
                        "path": path,
                        "layer": None,
                        "where": None,
                        "fallback_state": str(state),
                    }
                )

    return sources


def add_prodes_filter(source: dict, fields: dict[str, str]) -> None:
    state_field = fields.get(CAMPO_ESTADO.casefold())
    year_field = fields.get(CAMPO_ANO.casefold())
    if state_field is None or year_field is None:
        raise ValueError(
            f"{source['dataset']}: campos {CAMPO_ESTADO!r} e {CAMPO_ANO!r} "
            "não encontrados."
        )

    states = ", ".join(
        "'" + str(state).replace("'", "''") + "'"
        for state in ESTADOS_PRODES
    )
    clauses = [f'"{state_field}" IN ({states})']

    if source["tipo"] == "prodes":
        source_row = source["config_row"]
        if str(source_row["tipo"]).casefold() == "anual":
            clauses.append(
                f'"{year_field}" BETWEEN {int(source_row["ano_inicio"])} '
                f'AND {int(source_row["ano_fim"])}'
            )
    source["where"] = " AND ".join(clauses)


def read_source(source: dict) -> tuple[gpd.GeoDataFrame, dict[str, str]]:
    info = pyogrio.read_info(source["path"], layer=source["layer"])
    fields = field_names(info)

    if source["tipo"] == "prodes":
        add_prodes_filter(source, fields)

    preferred_fields = (
        CAMPO_ESTADO,
        CAMPO_ANO,
        "uuid",
        "id",
        "id_1",
        "opunit",
    )
    columns = list(
        dict.fromkeys(
            fields[name.casefold()]
            for name in preferred_fields
            if name.casefold() in fields
        )
    )
    gdf = pyogrio.read_dataframe(
        source["path"],
        layer=source["layer"],
        columns=columns,
        where=source["where"],
        fid_as_index=True,
    )
    return gdf, fields


def analyze_source(
    source: dict,
    pair_writer: csv.DictWriter,
    gpkg_exists: bool,
) -> tuple[dict, bool]:
    if not source["path"].is_file():
        log.warning("Fonte ausente, ignorada: %s", source["path"])
        return {
            "dataset": source["dataset"],
            "tipo": source["tipo"],
            "arquivo": str(source["path"].relative_to(DIR_PROJETO)),
            "status": "ausente",
            "feicoes": 0,
            "geometrias_invalidas_corrigidas": 0,
            "pares_sobrepostos": 0,
            "mesma_opunit": 0,
            "area_pares_ha": 0.0,
            "maior_intersecao_ha": 0.0,
        }, gpkg_exists

    gdf, fields = read_source(source)
    input_count = len(gdf)
    if gdf.crs is None:
        raise ValueError(f"{source['dataset']}: arquivo sem CRS definido.")

    missing_geometry = gdf.geometry.isna() | gdf.geometry.is_empty
    gdf = gdf.loc[~missing_geometry].copy()
    invalid = ~gdf.geometry.is_valid
    invalid_count = int(invalid.sum())
    if invalid_count:
        gdf.loc[invalid, gdf.geometry.name] = gdf.loc[
            invalid
        ].geometry.make_valid()

    state_field = fields.get(CAMPO_ESTADO.casefold())
    year_field = fields.get(CAMPO_ANO.casefold())
    key_field = fields.get("uuid") or fields.get("id") or fields.get("id_1")
    opunit_field = fields.get("opunit")

    if gdf.empty:
        log.info("%s: sem feições com geometria.", source["dataset"])
        return {
            "dataset": source["dataset"],
            "tipo": source["tipo"],
            "arquivo": str(source["path"].relative_to(DIR_PROJETO)),
            "status": "vazio",
            "feicoes": input_count,
            "geometrias_invalidas_corrigidas": invalid_count,
            "pares_sobrepostos": 0,
            "mesma_opunit": 0,
            "area_pares_ha": 0.0,
            "maior_intersecao_ha": 0.0,
        }, gpkg_exists

    gdf["source_fid"] = gdf.index.map(str)
    projected = gdf.to_crs(CRS_AREA).reset_index(drop=True)
    projected.geometry = projected.geometry.make_valid()
    geometries = projected.geometry.array
    spatial_index = projected.sindex

    pairs = 0
    same_opunit_count = 0
    total_area_ha = 0.0
    max_area_ha = 0.0
    output_records = []

    for start in range(0, len(projected), TAMANHO_BLOCO):
        end = min(start + TAMANHO_BLOCO, len(projected))
        matches = spatial_index.query(
            projected.geometry.iloc[start:end],
            predicate="intersects",
        )
        for local_index, other_index in zip(matches[0], matches[1]):
            index_1 = start + int(local_index)
            index_2 = int(other_index)
            if index_1 >= index_2:
                continue

            intersection = polygonal_part(
                geometries[index_1].intersection(geometries[index_2])
            )
            if intersection is None:
                continue
            intersection = force_2d(intersection)
            if intersection.is_empty or intersection.area <= 0:
                continue

            feature_1 = gdf.iloc[index_1]
            feature_2 = gdf.iloc[index_2]
            opunit_1 = get_text(feature_1, opunit_field)
            opunit_2 = get_text(feature_2, opunit_field)
            same_opunit = bool(
                opunit_1
                and opunit_2
                and opunit_1.casefold() == opunit_2.casefold()
            )
            area_ha = intersection.area / 10_000
            state_1 = get_text(feature_1, state_field) or source["fallback_state"]
            state_2 = get_text(feature_2, state_field) or source["fallback_state"]

            record = {
                "dataset": source["dataset"],
                "tipo": source["tipo"],
                "fid_1": str(feature_1["source_fid"]),
                "fid_2": str(feature_2["source_fid"]),
                "state_1": state_1,
                "state_2": state_2,
                "year_1": get_text(feature_1, year_field),
                "year_2": get_text(feature_2, year_field),
                "key_1": get_text(feature_1, key_field),
                "key_2": get_text(feature_2, key_field),
                "opunit_1": opunit_1,
                "opunit_2": opunit_2,
                "same_opunit": same_opunit,
                "area_ha": area_ha,
            }
            output_records.append({**record, "geometry": intersection})
            pair_writer.writerow(record)
            pairs += 1
            same_opunit_count += int(same_opunit)
            total_area_ha += area_ha
            max_area_ha = max(max_area_ha, area_ha)

        if output_records:
            intersections = gpd.GeoDataFrame(
                output_records,
                columns=COLUNAS_PARES,
                geometry="geometry",
                crs=CRS_AREA,
            )
            intersections.to_file(
                GPKG_SAIDA,
                layer="intersecoes",
                driver="GPKG",
                mode="a" if gpkg_exists else "w",
            )
            gpkg_exists = True
            output_records.clear()

        log.info(
            "%s: analisadas %s/%s feições; %s pares sobrepostos.",
            source["dataset"],
            end,
            len(projected),
            pairs,
        )

    summary = {
        "dataset": source["dataset"],
        "tipo": source["tipo"],
        "arquivo": str(source["path"].relative_to(DIR_PROJETO)),
        "status": "concluido",
        "feicoes": input_count,
        "geometrias_invalidas_corrigidas": invalid_count,
        "pares_sobrepostos": pairs,
        "mesma_opunit": same_opunit_count,
        "area_pares_ha": total_area_ha,
        "maior_intersecao_ha": max_area_ha,
    }
    return summary, gpkg_exists


def main() -> None:
    if not ARQUIVO_PROCESSAMENTOS.is_file():
        raise FileNotFoundError(
            f"CSV de processamentos não encontrado: {ARQUIVO_PROCESSAMENTOS}"
        )

    DIR_SAIDA.mkdir(parents=True, exist_ok=True)
    if GPKG_SAIDA.exists():
        GPKG_SAIDA.unlink()

    processamentos = pd.read_csv(ARQUIVO_PROCESSAMENTOS)
    sources = build_sources()
    for source in sources:
        if source["tipo"] == "prodes":
            source["config_row"] = processamentos.loc[
                processamentos["chave"] == source["dataset"]
            ].iloc[0]

    summaries = []
    gpkg_exists = False
    failures = 0
    with open(CSV_PARES, "w", newline="", encoding="utf-8-sig") as arquivo_csv:
        pair_writer = csv.DictWriter(
            arquivo_csv,
            fieldnames=COLUNAS_PARES[:-1],
            extrasaction="ignore",
        )
        pair_writer.writeheader()

        for source in sources:
            try:
                summary, gpkg_exists = analyze_source(
                    source, pair_writer, gpkg_exists
                )
                summaries.append(summary)
            except Exception:
                failures += 1
                log.exception("Falha na análise da fonte %s.", source["dataset"])
                summaries.append(
                    {
                        "dataset": source["dataset"],
                        "tipo": source["tipo"],
                        "arquivo": str(source["path"]),
                        "status": "erro",
                        "feicoes": 0,
                        "geometrias_invalidas_corrigidas": 0,
                        "pares_sobrepostos": 0,
                        "mesma_opunit": 0,
                        "area_pares_ha": 0.0,
                        "maior_intersecao_ha": 0.0,
                    }
                )

    pd.DataFrame(summaries).to_csv(
        CSV_RESUMO, index=False, encoding="utf-8-sig"
    )
    total_pairs = sum(row["pares_sobrepostos"] for row in summaries)
    log.info("Fontes analisadas: %s; pares sobrepostos: %s.", len(sources), total_pairs)
    log.info("CSV de pares: %s", CSV_PARES)
    log.info("CSV de resumo: %s", CSV_RESUMO)
    if gpkg_exists:
        log.info("Geometrias de interseção: %s", GPKG_SAIDA)
    if failures:
        raise RuntimeError(f"A análise falhou para {failures} fonte(s).")


if __name__ == "__main__":
    main()
