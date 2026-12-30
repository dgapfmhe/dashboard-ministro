"""Hojas de SENTIMIENTO y PRONÓSTICO DE INFLACIÓN con 15/30 días para el Excel descargable.

Lo usa `build_dashboard_excel.py`:
    from excel_sentimiento import agregar_hojas_sentimiento
    agregar_hojas_sentimiento(wb, client)

Hojas que agrega
  sent_mensual         ISEP (filtrado), ISEC, SPS y n por categoría (TODO, GEN y sectores), universo query
  sent_semanal         GEN y TODO: n, SPS, ISEP filtrado/suavizado, ISEC
  sent_diaria          GEN y TODO: n, positivas/neutras/negativas, SPS, ISEP filtrado, ISEC
  sent_15_30           sentimiento General del mes con los primeros 15 días vs el mes completo (30 días)
  pron_inflacion_15_30 nowcast de la inflación mensual (IPC % m/m → interanual) del mes en curso con
                       el sentimiento de 15 días y de 30 días, backtest fuera de muestra y gráfico

Notas metodológicas
  · ISEC con pesos base 0,7 / 0,1 / 0,1 / 0,1 (misma fórmula del dashboard: laboratorio.isec_desde_agregado).
  · ISEP = nivel latente del SPS (filtro de Kalman, tiempo real), mismo modelo que pipelines/noticias/indices.py.
  · Ventana 15 días: para CADA mes de la historia se usan solo los días 1–15, así el modelo se estima
    con la misma información que se tiene a mitad de mes (simetría entre estimación y pronóstico).
  · Ventana 30 días: el mes completo. En el mes en curso se usan los días disponibles hasta la fecha.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Font

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "dashboard-web" / "public" / "lab"))
sys.path.insert(0, str(RAIZ / "dashboard-min"))

B = Font(bold=True)
UNIVERSO = "query"
OBJETIVO = "ipc_rd"


# ─────────────────────────── lectura Supabase ───────────────────────────
def _todo(sb, tabla: str, cols: str, filtros: list[tuple], en: tuple | None = None) -> list[dict]:
    out: list[dict] = []
    for off in range(0, 2_000_000, 1000):
        q = sb.table(tabla).select(cols)
        for c, v in filtros:
            q = q.eq(c, v)
        if en:
            q = q.in_(en[0], en[1])
        # orden único: con varias categorías por fecha, ordenar solo por fecha repite o pierde filas entre páginas
        q = q.order("fecha")
        if "categoria_id" in cols:
            q = q.order("categoria_id")
        d = q.range(off, off + 999).execute().data or []
        out += d
        if len(d) < 1000:
            break
    return out


def _modelo_principal(sb) -> str:
    d = sb.table("sent_modelos").select("id").eq("principal", True).execute().data
    return d[0]["id"] if d else "pysentimiento_es"


def _categorias(sb) -> list[tuple[str, str]]:
    d = sb.table("sent_categorias").select("id,nombre,nivel").lte("nivel", 1).order("id").execute().data or []
    orden = {"TODO": 0, "GEN": 1}
    d.sort(key=lambda r: (orden.get(r["id"], 2), r["id"]))
    return [(r["id"], r["nombre"]) for r in d]


# ─────────────────────────── cálculos ───────────────────────────
def _isec(ag: pd.DataFrame, freq: str) -> pd.DataFrame:
    import laboratorio as L
    if ag.empty:
        return pd.DataFrame()
    return L.isec_desde_agregado(ag[["fecha", "n", "n_pos", "n_neg", "suma_pol"]], freq)


def ventana_mensual(ag_d: pd.DataFrame, dias: int, hoy: date) -> pd.DataFrame:
    """Agrega filas DIARIAS a mensual usando solo los días 1..`dias` de cada mes.
    Devuelve fecha (inicio de mes), n, n_pos, n_neu, n_neg, suma_pol, dias_usados."""
    a = ag_d.copy()
    a["fecha"] = pd.to_datetime(a["fecha"])
    a = a[a["fecha"].dt.day <= dias]
    a["mes"] = a["fecha"].dt.to_period("M").dt.to_timestamp()
    g = a.groupby("mes").agg(n=("n", "sum"), n_pos=("n_pos", "sum"), n_neu=("n_neu", "sum"),
                             n_neg=("n_neg", "sum"), suma_pol=("suma_pol", "sum"),
                             dias_usados=("fecha", "nunique"), ultimo_dia=("fecha", "max"))
    g = g.reset_index().rename(columns={"mes": "fecha"})
    # mes en curso: con ventana de 15 días solo vale si ya pasaron los 15 días (si no, sería
    # una "quincena" incompleta, distinta de la que usó el modelo en la historia)
    mes_actual = pd.Timestamp(hoy).to_period("M").to_timestamp()
    if dias < 28:
        incompleto = (g["fecha"] == mes_actual) & (g["ultimo_dia"].dt.day < dias)
        g = g[~incompleto]
    return g


def isep_mensual(m: pd.DataFrame) -> pd.Series:
    """Filtro de Kalman (nivel latente AR(1) con ruido ∝ 1/n) sobre el SPS mensual."""
    from pipelines.noticias.indices import _latente_cls
    t = m.set_index("fecha").sort_index()
    t = t.reindex(pd.date_range(t.index.min(), t.index.max(), freq="MS"))
    t["n"] = t["n"].fillna(0)
    ok = t.index[t["n"] >= 10]
    t = t.loc[ok[0]:]
    y = (t["suma_pol"] / t["n"].replace(0, np.nan)).where(t["n"] > 0)
    r = _latente_cls()(y.values, t["n"].replace(0, 1).values).fit(disp=False, maxiter=300)
    return pd.Series(r.filtered_state[0], index=t.index)


def tabla_15_30(ag_d: pd.DataFrame, hoy: date) -> pd.DataFrame:
    out = []
    for dias, suf in ((15, "15"), (31, "30")):
        m = ventana_mensual(ag_d, dias, hoy)
        if m.empty:
            continue
        isec = _isec(m, "M")
        isep = isep_mensual(m)
        mm = m.set_index("fecha")
        df = pd.DataFrame({
            f"dias_{suf}": mm["dias_usados"], f"n_{suf}": mm["n"], f"isep_{suf}": isep,
            f"sps_{suf}": isec["sps"], f"isec_{suf}": isec["isec"],
        })
        out.append(df)
    t = pd.concat(out, axis=1).sort_index()
    t.index.name = "fecha"
    return t


def _ipc(sb) -> dict:
    d = _todo(sb, "series_datos", "fecha,valor", [("variable_id", OBJETIVO)])
    return {"fechas": [r["fecha"] for r in d], "valores": [r["valor"] for r in d]}


def nowcast_15_30(ipc: dict, t1530: pd.DataFrame) -> list[dict]:
    """Corre el motor del Laboratorio para cada (indicador, ventana). Devuelve un registro por corrida."""
    import laboratorio as L
    corridas = []
    for fuente in ("isep", "isec"):   # principal: ISEP filtrado; ISEC como referencia secundaria
        for suf, etq in (("15", "15 días"), ("30", "30 días")):
            col = f"{fuente}_{suf}"
            s = t1530[col].dropna()
            nombre = f"{fuente.upper()} {etq}"
            payload = {
                "objetivo": {"id": OBJETIVO, **ipc, "agregacion": "promedio"},
                "frecuencia": "M", "transformacion": "pct_mm", "escala_interanual": True,
                "desde": "2017-01-01",
                "exogenas": [{"id": col, "nombre": nombre, "fechas": [f.strftime("%Y-%m-%d") for f in s.index],
                              "valores": [float(v) for v in s.values], "rezago": 0,
                              "transformacion": "nivel", "agregacion": "promedio"}],
                # ENFOQUE N.º 1: VAR(2) ISEP filtrado + inflación m/m que usa las NOTICIAS DEL MES
                # PRONOSTICADO (condicionado al ISEP observado del mes t, 15 o 30 días).
                # El VAR(2) estándar (solo rezagos, como prediccionesIPC.ipynb) queda de comparación.
                "modelos": [{"id": "var_mes", "tipo": "var", "p": 2, "condicional": True,
                             "nombre": f"VAR(2) noticias del mes + {nombre}"},
                            {"id": "var", "tipo": "var", "p": 2, "nombre": f"VAR(2) estándar + {nombre}"},
                            {"id": "arx", "tipo": "arx", "p": 2, "nombre": f"ARX(2) + {nombre}"},
                            {"id": "sarimax", "tipo": "sarimax", "p": 1, "d": 0, "q": 1,
                             "nombre": f"SARIMAX(1,0,1) + {nombre}"}],
                "combinacion": {"activa": True, "metodos": ["promedio"]},
                "backtest": {"esquema": "rolling", "ventana": 60, "min_train": 36, "reestimar_cada": 12},
            }
            try:
                r = L.correr(payload)
            except Exception as e:  # noqa: BLE001
                corridas.append({"fuente": fuente, "ventana": etq, "error": f"{type(e).__name__}: {e}"})
                continue
            corridas.append({"fuente": fuente, "ventana": etq, "suf": suf, "nombre_exog": nombre,
                             "res": r, "error": None})
    return corridas


# ─────────────────────────── escritura ───────────────────────────
def _escribir_df(ws, df: pd.DataFrame, fila: int = 1, col: int = 1, indice: str = "fecha") -> int:
    cab = [indice] + list(df.columns)
    for j, c in enumerate(cab):
        ws.cell(row=fila, column=col + j, value=c).font = B
    for i, (idx, r) in enumerate(df.iterrows(), start=fila + 1):
        v0 = idx.date() if isinstance(idx, pd.Timestamp) else idx
        ws.cell(row=i, column=col, value=v0)
        if isinstance(v0, date):
            ws.cell(row=i, column=col).number_format = "yyyy-mm-dd"
        for j, v in enumerate(r.values, start=1):
            if v is None or (isinstance(v, float) and not np.isfinite(v)) or (v is pd.NA):
                continue
            ws.cell(row=i, column=col + j, value=float(v) if isinstance(v, (np.floating, float)) else
                    (int(v) if isinstance(v, (np.integer, int)) else v))
    ws.freeze_panes = ws.cell(row=fila + 1, column=col + 1)
    ws.column_dimensions["A"].width = 12
    return fila + len(df)


def _hoja_leeme(ws, titulo: str, lineas: list[str]) -> int:
    ws.cell(row=1, column=1, value=titulo).font = Font(size=13, bold=True)
    for i, t in enumerate(lineas, start=2):
        ws.cell(row=i, column=1, value=t)
    return len(lineas) + 3


def _serie_lat(rows: list[dict], cat: str, col: str) -> pd.Series:
    d = [r for r in rows if r["categoria_id"] == cat]
    if not d:
        return pd.Series(dtype=float)
    return pd.Series([r[col] for r in d], index=pd.to_datetime([r["fecha"] for r in d]), dtype=float)


def _f(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def agregar_hojas_sentimiento(wb, sb, hoy: date | None = None) -> None:
    hoy = hoy or date.today()
    modelo = _modelo_principal(sb)
    cats = _categorias(sb)
    ids = [c for c, _ in cats]
    print(f"Sentimiento: modelo {modelo}, {len(ids)} categorías")

    # ---- latentes y agregados ----
    lat_m = _todo(sb, "sent_latente", "fecha,categoria_id,n,observado,filtrado,filtrado_se,suavizado",
                  [("freq", "M"), ("universo", UNIVERSO), ("modelo_id", modelo)], ("categoria_id", ids))
    ag_m = _todo(sb, "sent_agregado", "fecha,categoria_id,n,n_pos,n_neu,n_neg,suma_pol",
                 [("freq", "M"), ("universo", UNIVERSO), ("modelo_id", modelo)], ("categoria_id", ids))
    lat_w = _todo(sb, "sent_latente", "fecha,categoria_id,n,observado,filtrado,suavizado",
                  [("freq", "W"), ("universo", UNIVERSO), ("modelo_id", modelo)], ("categoria_id", ["GEN", "TODO"]))
    ag_w = _todo(sb, "sent_agregado", "fecha,categoria_id,n,n_pos,n_neu,n_neg,suma_pol",
                 [("freq", "W"), ("universo", UNIVERSO), ("modelo_id", modelo)], ("categoria_id", ["GEN", "TODO"]))
    lat_d = _todo(sb, "sent_latente", "fecha,categoria_id,n,observado,filtrado",
                  [("freq", "D"), ("universo", UNIVERSO), ("modelo_id", modelo)], ("categoria_id", ["GEN", "TODO"]))
    ag_d = _todo(sb, "sent_agregado", "fecha,categoria_id,n,n_pos,n_neu,n_neg,suma_pol",
                 [("freq", "D"), ("universo", UNIVERSO), ("modelo_id", modelo)], ("categoria_id", ["GEN", "TODO"]))
    agm, agw, agd = (pd.DataFrame(x) for x in (ag_m, ag_w, ag_d))

    # ---- sent_mensual (todas las categorías, formato ancho) ----
    bloques = []
    for cat, _ in cats:
        sub = agm[agm["categoria_id"] == cat] if not agm.empty else agm
        isec = _isec(sub, "M") if len(sub) else pd.DataFrame()
        b = pd.DataFrame({
            f"isep_{cat}": _serie_lat(lat_m, cat, "filtrado"),
            f"isec_{cat}": isec["isec"] if len(isec) else pd.Series(dtype=float),
            f"sps_{cat}": isec["sps"] if len(isec) else _serie_lat(lat_m, cat, "observado"),
            f"n_{cat}": _serie_lat(lat_m, cat, "n"),
        })
        if b.notna().any().any():
            bloques.append(b)
    if bloques:
        ws = wb.create_sheet("sent_mensual")
        df = pd.concat(bloques, axis=1).sort_index()
        df = df[df.notna().any(axis=1)]
        _escribir_df(ws, df)
        print(f"  sent_mensual: {len(df)} meses × {df.shape[1]} columnas")

    # ---- sent_semanal / sent_diaria (GEN y TODO) ----
    for nombre, lat, ag, freq in (("sent_semanal", lat_w, agw, "W"), ("sent_diaria", lat_d, agd, "D")):
        partes = []
        for cat in ("GEN", "TODO"):
            sub = ag[ag["categoria_id"] == cat] if not ag.empty else ag
            if sub.empty:
                continue
            a = sub.copy(); a["fecha"] = pd.to_datetime(a["fecha"]); a = a.set_index("fecha").sort_index()
            isec = _isec(sub, freq)
            cols = {f"n_{cat}": a["n"]}
            if freq == "D":
                cols.update({f"pos_{cat}": a["n_pos"], f"neu_{cat}": a["n_neu"], f"neg_{cat}": a["n_neg"]})
            cols.update({f"sps_{cat}": isec["sps"], f"isep_filtrado_{cat}": _serie_lat(lat, cat, "filtrado")})
            if freq == "W":
                cols[f"isep_suavizado_{cat}"] = _serie_lat(lat, cat, "suavizado")
            cols[f"isec_{cat}"] = isec["isec"]
            partes.append(pd.DataFrame(cols))
        if partes:
            ws = wb.create_sheet(nombre)
            df = pd.concat(partes, axis=1).sort_index()
            df = df[df.filter(like="n_").fillna(0).sum(axis=1) > 0]
            _escribir_df(ws, df)
            print(f"  {nombre}: {len(df)} filas")

    # ---- 15 vs 30 días + nowcast de inflación ----
    gen_d = agd[agd["categoria_id"] == "GEN"] if not agd.empty else agd
    if gen_d.empty:
        print("  (sin datos diarios GEN: se omite el nowcast 15/30)")
        return
    t1530 = tabla_15_30(gen_d, hoy)
    ws = wb.create_sheet("sent_15_30")
    ini = _hoja_leeme(ws, "Sentimiento General del mes: primeros 15 días vs mes completo (30 días)", [
        "Para cada mes: *_15 usa solo noticias de los días 1–15; *_30 usa el mes completo "
        "(en el mes en curso, los días disponibles hasta la fecha: ver dias_30).",
        "n = noticias · SPS = polaridad media · ISEC = 0,7·SPS + 0,1·lnATM + 0,1·IDM + 0,1·VS · "
        "ISEP = nivel latente del SPS (Kalman, tiempo real). Universo: query (set del paper).",
    ])
    _escribir_df(ws, t1530, fila=ini)

    ipc = _ipc(sb)
    corridas = nowcast_15_30(ipc, t1530)
    _hoja_pronostico(wb, corridas, t1530, hoy, modelo)


def _hoja_pronostico(wb, corridas: list[dict], t1530: pd.DataFrame, hoy: date, modelo: str) -> None:
    ws = wb.create_sheet("pron_inflacion_15_30")
    ok = [c for c in corridas if not c["error"]]
    ws.cell(row=1, column=1, value="Pronóstico de inflación con 15 y 30 días de sentimiento del mes").font = Font(size=14, bold=True)
    if not ok:
        ws.cell(row=3, column=1, value="No se pudo estimar: " + "; ".join(c["error"] or "" for c in corridas))
        return
    r0 = ok[0]["res"]
    fobj = pd.Timestamp(r0["fecha_pronostico"])
    d15 = t1530["dias_15"].get(fobj)
    d30 = t1530["dias_30"].get(fobj)
    dias_mes = (fobj + pd.offsets.MonthEnd(0)).day
    meta = [
        ("Variable objetivo", "Inflación mensual: IPC General (ipc_rd) % m/m; también su interanual implícita"),
        ("Mes pronosticado", fobj.strftime("%Y-%m")),
        ("Último dato oficial de IPC", r0["ultimo_real"]["fecha"][:7] + f"  ({r0['ultimo_real']['valor']:.3f}% m/m)"),
        ("Generado", hoy.isoformat() + f"  · modelo de sentimiento: {modelo}"),
        ("Sentimiento del mes — ventana 15 días",
         f"{int(d15)} de 15 días con noticias" if d15 == d15 and d15 is not None else
         "aún no se completan los 15 días: se usa el último valor (persistencia)"),
        ("Sentimiento del mes — ventana 30 días",
         (f"{int(d30)} de {dias_mes} días" + (" (mes completo)" if d30 is not None and d30 >= dias_mes - 1 else " (parcial: mes en curso)"))
         if d30 == d30 and d30 is not None else "sin datos del mes: se usa el último valor"),
        ("Enfoque n.º 1", "La inflación del mes t se pronostica con las NOTICIAS DEL MISMO MES t (el mes posterior al "
                          "último IPC publicado). Modelo principal: VAR(2) de ISEP filtrado e inflación m/m condicionado "
                          "al ISEP observado del mes: E[π(t) | rezagos, ISEP(t)] (covarianza de los errores del VAR). "
                          "En negrita: ISEP del mes completo (en el mes en curso, los días disponibles). "
                          "El VAR(2) estándar (solo rezagos, como el notebook) y el ISEC van como comparación."),
        ("Método", "Motor del Laboratorio (mismo que el dashboard). Ventana MÓVIL de 60 meses: cada modelo se estima "
                   "con los últimos 60 meses (evaluación y pronóstico vigente); las referencias PA y AR con ventana "
                   "creciente. Evaluación desde el mes 37; RMSE/AR < 1 = mejor que el AR. ARX/SARIMAX usan el sentimiento del mes (t)."),
    ]
    for i, (k, v) in enumerate(meta, start=3):
        ws.cell(row=i, column=1, value=k).font = B
        ws.cell(row=i, column=2, value=v)
    fila = 3 + len(meta) + 1

    # ---- tabla de pronósticos vigentes ----
    cab = ["Modelo", "Sentimiento", "Ventana", "Valor del indicador en el mes", "Pronóstico % m/m", "LI 95%", "LS 95%",
           "Interanual implícita %", "MSE", "RMSE", "Error medio (real − pron.)", "p (error medio = 0)",
           "RMSE / AR", "p Diebold-Mariano vs AR", "Acierto dirección %", "n evaluaciones",
           "Último mes evaluado", "Pron. interanual %", "Real interanual %", "Error interanual (pp)",
           "RMSE interanual", "Error medio interanual"]
    vistos_ref = set()
    filas_tab: list[tuple[str, list]] = []   # (grupo, fila)
    bt_cols: dict[str, pd.Series] = {}
    bt_ia: dict[str, pd.Series] = {}
    real_bt = real_ia = None
    for c in ok:
        r = c["res"]
        x_val = _f((r.get("exog_sig") or {}).get(f"{c['nombre_exog']} (t)"))
        for m in r["modelos"]:
            if m.get("error") or not m.get("pronostico"):
                continue
            es_ref = m["id"] in ("rw", "ar")
            if es_ref and m["id"] in vistos_ref:
                continue
            if es_ref:
                vistos_ref.add(m["id"])
            p, mt, mi = m["pronostico"], m.get("metricas") or {}, m.get("metricas_interanual") or {}
            ui = mi.get("ultimo") or {}
            clave = m["nombre"] if es_ref or c["nombre_exog"] in m["nombre"] else f"{m['nombre']} ({c['nombre_exog']})"
            if es_ref:
                grupo = "ref"
            elif c["fuente"] == "isep":
                grupo = "var" if m["id"].startswith("var") else "otros"
            else:
                grupo = "isec"
            filas_tab.append((grupo, [clave, "—" if es_ref else c["nombre_exog"].split()[0], "—" if es_ref else c["ventana"],
                       None if es_ref else x_val, _f(p.get("media")), _f(p.get("li95")), _f(p.get("ls95")),
                       _f(p.get("interanual")), _f(mt.get("mse")), _f(mt.get("rmse")), _f(mt.get("me")), _f(mt.get("p_me")),
                       _f(mt.get("rrmse_ar")), _f(mt.get("p_dm_ar")),
                       None if mt.get("acierto_dir") is None else round(100 * mt["acierto_dir"], 1), mt.get("n"),
                       (ui.get("fecha") or "")[:7] or None, _f(ui.get("pred")), _f(ui.get("real")), _f(ui.get("error")),
                       _f(mi.get("rmse")), _f(mi.get("me"))]))
            bt = m.get("backtest")
            if bt:
                s = pd.Series(bt["pred"], index=pd.to_datetime(bt["fechas"]), dtype=float)
                bt_cols[clave] = s
                if real_bt is None:
                    real_bt = pd.Series(bt["real"], index=pd.to_datetime(bt["fechas"]), dtype=float)
            bi = m.get("backtest_interanual")
            if bi:
                bt_ia[clave] = pd.Series(bi["pred"], index=pd.to_datetime(bi["fechas"]), dtype=float)
                if real_ia is None:
                    real_ia = pd.Series(bi["real"], index=pd.to_datetime(bi["fechas"]), dtype=float)
    for titulo, grupos in (("MODELO PRINCIPAL — VAR(2) con ISEP filtrado y noticias del mes pronosticado", ("var",)),
                           ("OTROS MODELOS CON ISEP FILTRADO", ("otros",)),
                           ("REFERENCIAS (sin sentimiento)", ("ref",)),
                           ("ISEC — referencia secundaria", ("isec",))):
        ws.cell(row=fila, column=1, value=titulo).font = Font(size=12, bold=True)
        fila += 1
        for j, c in enumerate(cab, start=1):
            ws.cell(row=fila, column=j, value=c).font = B
        fila += 1
        for g in grupos:
            for gg, valores in filas_tab:
                if gg != g:
                    continue
                for j, v in enumerate(valores, start=1):
                    cell = ws.cell(row=fila, column=j, value=v)
                    if isinstance(v, float) and j >= 4:
                        cell.number_format = "0.0000" if j == 9 else "0.000"
                    if g == "var" and "noticias del mes + ISEP 30" in str(valores[0]):
                        cell.font = B   # modelo principal (enfoque n.º 1)
                fila += 1
        fila += 1

    # ---- resumen: ¿mejora usar 15 o 30 días? ----
    ws.cell(row=fila, column=1, value="LECTURA RÁPIDA").font = Font(size=12, bold=True)
    fila += 1
    mejores = []
    for c in ok:
        for m in c["res"]["modelos"]:
            mt = m.get("metricas") or {}
            if m["id"] not in ("rw", "ar") and not m.get("error") and mt.get("rrmse_ar") is not None:
                nom = m["nombre"] if c["nombre_exog"] in m["nombre"] else f"{m['nombre']} ({c['nombre_exog']})"
                mejores.append((mt["rrmse_ar"], nom, c["ventana"], m["pronostico"]["media"]))
    mejores.sort()
    for gg, v in filas_tab:
        if gg == "var" and v[4] is not None and "noticias del mes" in str(v[0]):
            ia = f" · interanual {v[7]:.2f}%" if v[7] is not None else ""
            rr = f" · RMSE {v[9]:.3f} (RMSE/AR {v[12]:.3f})" if v[9] is not None and v[12] is not None else ""
            em = f" · error medio {v[10]:+.3f} (p={v[11]:.2f})" if v[10] is not None and v[11] is not None else ""
            ul = (f" · último mes {v[16]}: pron. {v[17]:.2f}% vs real {v[18]:.2f}% a/a" if v[16] and v[17] is not None
                  and v[18] is not None else "")
            ws.cell(row=fila, column=1, value=f"Principal · {v[0]}: {v[4]:.3f}% m/m{ia}{rr}{em}{ul}")
            fila += 1
    ws.cell(row=fila, column=1, value="Mejores por error fuera de muestra (todos, incluido ISEC):").font = B
    fila += 1
    for k, (rr, nom, ven, med) in enumerate(mejores[:3], start=1):
        ws.cell(row=fila, column=1, value=f"{k}. {nom}: RMSE/AR = {rr:.3f} → pronóstico {med:.3f}% m/m")
        fila += 1
    fila += 1

    # ---- historial fuera de muestra ----
    if real_bt is not None and bt_cols:
        ws.cell(row=fila, column=1, value="HISTORIAL FUERA DE MUESTRA (backtest, % m/m)").font = Font(size=12, bold=True)
        fila += 1
        hist = pd.concat({"real": real_bt, **bt_cols}, axis=1).sort_index()
        ini_hist = fila
        fin_hist = _escribir_df(ws, hist, fila=fila)
        ws.freeze_panes = None
        # gráfico: real vs AR vs mejor 15 días vs mejor 30 días
        ch = LineChart()
        ch.title = "Inflación m/m: real vs VAR(2) con ISEP filtrado (fuera de muestra)"
        ch.height, ch.width = 9, 22
        cols_graf = ["real", "AR(p) automático", "VAR(2) noticias del mes + ISEP 30 días", "VAR(2) noticias del mes + ISEP 15 días"]
        for k in cols_graf:
            if k in hist.columns:
                j = list(hist.columns).index(k) + 2
                ch.add_data(Reference(ws, min_col=j, min_row=ini_hist, max_row=fin_hist), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=ini_hist + 1, max_row=fin_hist))
        ws.add_chart(ch, "O3")
        if real_ia is not None and bt_ia:
            principal = [k for k in bt_ia if "noticias del mes + ISEP" in k]
            sel = {"real a/a": real_ia, **{f"{k} a/a": bt_ia[k] for k in principal},
                   **({"AR a/a": bt_ia["AR(p) automático"]} if "AR(p) automático" in bt_ia else {})}
            ia_df = pd.concat(sel, axis=1).sort_index()
            col0 = len(hist.columns) + 3
            ws.cell(row=ini_hist - 1, column=col0, value="HISTORIAL INTERANUAL (%)").font = B
            _escribir_df(ws, ia_df, fila=ini_hist, col=col0)
            ws.freeze_panes = None
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 26
    for col in "CDEFGHIJKLM":
        ws.column_dimensions[col].width = 15
    avisos = sorted({a for c in ok for a in c["res"].get("avisos", [])})
    if avisos:
        fila = ws.max_row + 2
        ws.cell(row=fila, column=1, value="Avisos del motor").font = B
        for a in avisos:
            fila += 1
            ws.cell(row=fila, column=1, value=a)
    print(f"  pron_inflacion_15_30: mes {fobj:%Y-%m}, {len(mejores)} modelos con sentimiento")
