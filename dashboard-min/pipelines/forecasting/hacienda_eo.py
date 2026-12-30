"""Estado de Operaciones (EO) mensual del Ministerio de Hacienda y Economía.

Port de la sección "Data Hacienda: Estado de Operaciones" de `Data_dgapf_gg1.R`:
busca en https://www.hacienda.gob.do/estadisticas-fiscales/ el enlace vigente de
"Gobierno central presupuestario estado de operaciones mensual RD$ y US$" y lee la
hoja 1 (millones de RD$, enero 2000 en adelante).

Diferencias con el R:
  - Usa SIEMPRE el enlace vigente de la página (el R terminaba fijando una URL vieja).
  - Identifica cada cuenta por su CÓDIGO (col. A) y su sección (Gobierno Central o
    resto del SPNF), no por el nombre: hay nombres repetidos ("Otros pasivos",
    "Préstamos"...). En el R, `otros_pas_ai` recibía los datos del resto del SPNF.
  - Agrega los totales (ingresos, gastos, erogación, resultados, financiamiento).
"""
from __future__ import annotations

import html as _html
import re
import unicodedata
from datetime import date
from pathlib import Path

import openpyxl
import pandas as pd

from core.config import ensure_output_dir
from core.http_utils import download_to, http_get
from core.logging_utils import get_logger

log = get_logger(__name__)

URL_EF = "https://www.hacienda.gob.do/estadisticas-fiscales/"
NOMBRE_ENLACE = "gobierno central presupuestario estado de operaciones mensual"

# código de cuenta -> variable_id (Gobierno Central Presupuestario)
CUENTAS_GC = {
    # ingresos
    "1": "eo_ing_tot", "11": "ing_trib", "111": "eo_isr", "1111": "isr_pf", "1112": "isr_se", "1113": "isr_otros",
    "113": "isp", "114": "eo_bys", "11411": "iva", "11414": "ist_fc", "1142": "i_sel", "1144": "isse", "1145": "isb",
    "115": "isct", "116": "otros_imp", "12": "cs_ing", "13": "don", "14": "otros_ing",
    # gastos
    "2": "eo_gasto_tot", "21": "eo_remun", "211": "ss", "212": "cs_gasto", "22": "u_bys",
    "24": "eo_interes", "241": "inter_nr", "242": "inter_r", "25": "eo_subs", "251": "subs_sp", "252": "subs_ep",
    "26": "eo_don_gasto", "261": "don_ge", "262": "don_ogint", "2631": "don_gg_corr", "2632": "don_gg_cap",
    "27": "prest_soc", "28": "eo_otros_gastos", "2821": "transf_corr_ncop", "2822": "transf_cap_ncop",
    # activos no financieros y resultados
    "31": "eo_inv_neta", "311": "act_f", "313": "obj_val", "314": "act_np", "2M": "eo_erogacion",
    "PB": "res_primario", "NLB": "res_global",
    # financiamiento
    "32": "eo_act_fin", "3212": "din_ld", "3215": "part_cap_di", "3218": "otras_cpc",
    "33": "eo_pas_tot", "331": "eo_pas_int", "33132": "emis_ai", "33133": "amort_ai", "33134": "resto_ai",
    "33141": "loan_sb_ai", "33142": "loan_snb_ai", "3318": "otros_pas_ai",
    "332": "eo_pas_ext", "33231": "emis_ae", "33232": "amort_ae", "33233": "resto_ae",
    "33241": "desemb_loan_ae", "33242": "amort_loan_ae", "33243": "resto_loan_ae",
}
# resto del Sector Público No Financiero
CUENTAS_RSPNF = {
    "3212": "din_ld_rspnf", "3213": "tdd_rspnf", "3218": "cpc_rspnf", "322": "de_rspnf",
    "3313": "pas_tdd_ai", "3314": "loan_rspnf", "3318": "otros_pas_rspnf", "332": "ae_rspnf",
}
# filas sin código: (sección, inicio de la etiqueta normalizada) -> variable_id
ETIQUETAS = {
    ("gc", "de los cuales: al sector electrico"): "eo_subs_elec",
    ("gc", "resultado operativo bruto"): "eo_res_oper",
    ("gc", "partida informativa: gasto de capital"): "gk",
    ("gc", "discrepancia estadistica"): "eo_discrep",
    ("rspnf", "prestamo neto"): "res_rspnf",
    ("spnf", "prestamo neto"): "res_spnf",
}
# sin estas cuentas el archivo no es el esperado
OBLIGATORIAS = {"eo_ing_tot", "ing_trib", "iva", "eo_gasto_tot", "eo_erogacion", "gk", "res_primario", "res_global"}

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _norm(x) -> str:
    t = unicodedata.normalize("NFKD", _html.unescape(str(x or ""))).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t).strip().lower()


def buscar_url_eo() -> str:
    """Enlace vigente del EO mensual en la página de estadísticas fiscales."""
    pagina = http_get(URL_EF).text
    for m in re.finditer(r'<a[^>]+href="([^"]+\.xlsx?)"[^>]*>(.*?)</a>', pagina, re.S | re.I):
        if _norm(re.sub(r"<[^>]+>", "", m[2])).startswith(NOMBRE_ENLACE):
            return _html.unescape(m[1])
    raise RuntimeError(f"No encontré el enlace '{NOMBRE_ENLACE}' en {URL_EF}")


def _columnas_fecha(filas: list[tuple]) -> dict[int, date]:
    """Columna -> mes. La fila de meses es la que trae 'Enero'...; el año está más arriba
    en la misma columna (a veces solo sobre enero, por celdas combinadas)."""
    i_mes = next((i for i, r in enumerate(filas[:25]) if sum(_norm(x)[:3] in MESES for x in r[2:]) >= 12), None)
    if i_mes is None:
        raise ValueError("EO: no encontré la fila de meses")
    out: dict[int, date] = {}
    anio = None
    for j in range(2, len(filas[i_mes])):
        mes = _norm(filas[i_mes][j])[:3]
        if mes not in MESES:
            continue
        for i in range(i_mes):
            m = re.fullmatch(r"(?:19|20)\d{2}", _norm(filas[i][j]).removesuffix(".0"))
            if m:
                anio = int(m[0])
        if anio is None:
            raise ValueError(f"EO: columna {j} sin año")
        out[j] = date(anio, MESES.index(mes) + 1, 1)
    fechas = list(out.values())
    esperado = [d.date() for d in pd.date_range(fechas[0], periods=len(fechas), freq="MS")]
    if fechas != esperado:
        raise ValueError("EO: los meses no son consecutivos; cambió el formato del archivo")
    return out


def parsear_eo(path: Path) -> pd.DataFrame:
    """Lee la hoja 1 (RD$) y devuelve variable_id, fecha, valor (millones de RD$)."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    filas = list(wb.worksheets[0].iter_rows(values_only=True))
    if not any("millones de pesos" in _norm(r[1]) for r in filas[:15] if len(r) > 1):
        raise ValueError("EO: la hoja 1 no está en millones de RD$")
    cols = _columnas_fecha(filas)

    seccion, vistas, datos = "gc", set(), []
    for r in filas:
        if len(r) < 3:
            continue
        cod = str(r[0]).strip().removesuffix(".0") if r[0] is not None else ""
        etq = _norm(r[1])
        if not cod and etq.startswith("resto del sector publico no financiero"):
            seccion = "rspnf"
            continue
        if not cod and etq.startswith("sector publico no financiero"):
            seccion = "spnf"
            continue
        if cod and seccion != "spnf":
            var = (CUENTAS_GC if seccion == "gc" else CUENTAS_RSPNF).get(cod)
        else:
            var = next((v for (s, ini), v in ETIQUETAS.items() if s == seccion and etq.startswith(ini)), None)
        if not var or var in vistas:
            continue
        vistas.add(var)
        for j, f in cols.items():
            v = r[j] if j < len(r) else None
            if isinstance(v, (int, float)):
                datos.append({"variable_id": var, "fecha": f, "valor": float(v)})

    faltan = OBLIGATORIAS - vistas
    if faltan:
        raise ValueError(f"EO: faltan cuentas obligatorias {sorted(faltan)}; cambió el formato del archivo")
    otras = (set(CUENTAS_GC.values()) | set(CUENTAS_RSPNF.values()) | set(ETIQUETAS.values())) - vistas
    if otras:
        log.warning("EO: cuentas no encontradas: %s", sorted(otras))
    return pd.DataFrame(datos)


def descargar_eo() -> pd.DataFrame:
    """Descarga el EO mensual vigente y lo devuelve en formato largo."""
    url = buscar_url_eo()
    dest = ensure_output_dir().parent / "raw" / "hacienda" / "eo_mensual.xlsx"
    df = parsear_eo(download_to(url, dest))
    df["fuente_raw"] = url.rsplit("/", 1)[-1]
    log.info("EO Hacienda → %d filas, %d variables, hasta %s", len(df), df["variable_id"].nunique(), df["fecha"].max())
    return df
