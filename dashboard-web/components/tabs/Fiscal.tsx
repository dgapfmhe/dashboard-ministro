'use client'
import { useEffect, useMemo, useState } from 'react'
import { fetchSeries } from '@/lib/queries'
import { monthsAgo, pibTrailing4Q, xFmtMonth } from '@/lib/utils'
import ChartWrapper from '@/components/charts/ChartWrapper'
import LineChartSimple from '@/components/charts/LineChartSimple'
import ComboChartDual from '@/components/charts/ComboChartDual'
import type { SeriesMap } from '@/types'
import { C } from '@/lib/colors'

/* Estado de Operaciones mensual del Gobierno Central Presupuestario (Hacienda), MM RD$.
   Son flujos del mes con mucha estacionalidad: por defecto se muestran acumulados de 12 meses. */
type Item = { id: string; label: string; color: string }
const IMPUESTOS: Item[] = [
  { id: 'eo_isr',    label: 'ISR (ingresos)',        color: C.blue },
  { id: 'iva',       label: 'ITBIS',                 color: C.red },
  { id: 'i_sel',     label: 'Selectivos',            color: C.amber },
  { id: 'isct',      label: 'Comercio exterior',     color: C.teal },
  { id: 'isp',       label: 'Propiedad',             color: C.purple },
  { id: 'ist_fc',    label: 'Transacc. financieras', color: C.gray },
  { id: 'isb',       label: 'Uso de bienes',         color: C.green },
]
const GASTOS: Item[] = [
  { id: 'eo_remun',        label: 'Remuneraciones',          color: C.blue },
  { id: 'u_bys',           label: 'Bienes y servicios',      color: C.lightBlue },
  { id: 'eo_interes',      label: 'Intereses',               color: C.red },
  { id: 'eo_subs',         label: 'Subsidios',               color: C.amber },
  { id: 'eo_don_gasto',    label: 'Donaciones otorgadas',    color: C.teal },
  { id: 'prest_soc',       label: 'Prestaciones sociales',   color: C.green },
  { id: 'eo_otros_gastos', label: 'Otras transferencias',    color: C.gray },
  { id: 'eo_inv_neta',     label: 'Inversión neta',          color: C.purple },
]
const IDS = [...new Set(['eo_ing_tot', 'ing_trib', 'eo_gasto_tot', 'eo_erogacion', 'gk', 'res_primario', 'res_global', 'res_spnf',
  'eo_subs_elec', 'eo_pas_int', 'eo_pas_ext', 'pib_nom', ...IMPUESTOS.map(x => x.id), ...GASTOS.map(x => x.id)])]

type Mapa = Record<string, number>
type Fila = Record<string, number | string>
type Vista = 'acum' | 'pct' | 'yoy'
const VISTAS: [Vista, string][] = [['acum', 'MM RD$ (12 meses)'], ['pct', '% del total'], ['yoy', 'Crecimiento interanual']]

const mesMenos = (mes: string, n: number) => {
  const [y, m] = mes.split('-').map(Number)
  const t = y * 12 + (m - 1) - n
  return `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, '0')}`
}
const aMapa = (s: { fecha: string; valor: number }[] | undefined): Mapa => {
  const m: Mapa = {}
  for (const d of s ?? []) if (isFinite(d.valor)) m[d.fecha.slice(0, 7)] = d.valor
  return m
}
/** Suma de `n` meses terminados en `mes`; null si falta alguno. */
const suma = (m: Mapa | undefined, mes: string, n = 12): number | null => {
  let t = 0
  for (let i = 0; i < n; i++) {
    const v = m?.[mesMenos(mes, i)]
    if (v == null) return null
    t += v
  }
  return t
}
const crec = (a: number | null, b: number | null) => (a == null || b == null || b === 0 ? null : (a / b - 1) * 100)
const mm = (v: number) => `${(v / 1000).toFixed(1)}B`
const mm0 = (v: number) => `${(v / 1000).toFixed(0)}B`
const p1 = (v: number) => `${v?.toFixed(1) ?? '—'}%`
const miles = (v: number | null) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: 0 }))

function Botones<T extends string>({ opts, val, on }: { opts: [T, string][]; val: T; on: (v: T) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1 mb-2 px-2">
      {opts.map(([k, l]) => (
        <button key={k} onClick={() => on(k)}
          className={`text-[10px] px-2 py-0.5 rounded border transition-colors ${val === k
            ? 'bg-[#1B3A5C] text-white border-[#1B3A5C]' : 'border-[#D1D9E0] text-[#6B7280] hover:bg-[#EEF0F4]'}`}>{l}</button>
      ))}
    </div>
  )
}

function useRange(def: [string, string]) {
  const [r, setR] = useState<[string, string]>(def)
  return [r, (f: string, t: string) => setR([f, t])] as const
}

export default function Fiscal() {
  const [series, setSeries] = useState<SeriesMap>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [flujo, setFlujo] = useState<'acum' | 'mes'>('acum')
  const [vImp, setVImp] = useState<Vista>('acum')
  const [vGas, setVGas] = useState<Vista>('acum')
  const [selImp, setSelImp] = useState<string[]>(['eo_isr', 'iva', 'i_sel', 'isct'])
  const [selGas, setSelGas] = useState<string[]>(['eo_remun', 'eo_interes', 'eo_subs', 'eo_inv_neta'])

  useEffect(() => {
    fetchSeries(IDS, '2000-01-01').then(setSeries)
      .catch(e => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false))
  }, [])

  const def: [string, string] = [monthsAgo(60), new Date().toISOString().slice(0, 7)]
  const [r1, on1] = useRange(def)
  const [r2, on2] = useRange(def)
  const [r3, on3] = useRange(def)
  const [r4, on4] = useRange(def)
  const [r5, on5] = useRange(def)

  const M = useMemo(() => Object.fromEntries(IDS.map(id => [id, aMapa(series[id])])) as Record<string, Mapa>, [series])
  const meses = useMemo(() => Object.keys(M.eo_ing_tot ?? {}).sort(), [M])
  const ult = meses[meses.length - 1]
  const pib = useMemo(() => {
    const out: Mapa = {}
    for (const mes of meses) { const v = pibTrailing4Q(series.pib_nom ?? [], mes); if (v) out[mes] = v }
    return out
  }, [series.pib_nom, meses])

  /** Filas {fecha, k1, k2...} sin claves nulas. */
  const filas = (cols: Record<string, (mes: string) => number | null>): Fila[] =>
    meses.map(mes => {
      const f: Fila = { fecha: mes }
      for (const [k, fn] of Object.entries(cols)) { const v = fn(mes); if (v != null && isFinite(v)) f[k] = Math.round(v * 100) / 100 }
      return f
    }).filter(f => Object.keys(f).length > 1)
  const rango = (d: Fila[], r: [string, string]) => d.filter(x => String(x.fecha) >= r[0] && String(x.fecha) <= r[1])

  const flujoDe = (id: string) => (mes: string) => (flujo === 'acum' ? suma(M[id], mes) : M[id]?.[mes] ?? null)
  const pctPib = (id: string) => (mes: string) => { const s = suma(M[id], mes); return s == null || !pib[mes] ? null : (s / pib[mes]) * 100 }
  const vista = (v: Vista, id: string, total: string) => (mes: string) => {
    const s = suma(M[id], mes)
    if (v === 'acum') return s
    if (v === 'yoy') return crec(s, suma(M[id], mesMenos(mes, 12)))
    const t = suma(M[total], mes)
    return s == null || !t ? null : (s / t) * 100
  }

  const ingGasto = filas({ ing: flujoDe('eo_ing_tot'), ero: flujoDe('eo_erogacion') })
  const resultado = filas({ pri: pctPib('res_primario'), glo: pctPib('res_global'), spnf: pctPib('res_spnf') })
  const tributarios = filas({ nivel: m => M.ing_trib?.[m] ?? null, yoy: m => crec(suma(M.ing_trib, m), suma(M.ing_trib, mesMenos(m, 12))) })
    .filter(f => f.nivel != null && f.yoy != null)
  const intereses = filas({ nivel: m => suma(M.eo_interes, m), pct: m => { const a = suma(M.eo_interes, m), b = suma(M.eo_ing_tot, m); return a != null && b ? (a / b) * 100 : null } })
    .filter(f => f.pct != null)
  const capital = filas({ nivel: m => suma(M.gk, m), pct: pctPib('gk') }).filter(f => f.pct != null)
  const electrico = filas({ nivel: m => suma(M.eo_subs_elec, m), pct: pctPib('eo_subs_elec') }).filter(f => f.pct != null)
  const financ = filas({ int: m => suma(M.eo_pas_int, m), ext: m => suma(M.eo_pas_ext, m) })
  const impuestos = filas(Object.fromEntries(IMPUESTOS.map(x => [x.id, vista(vImp, x.id, 'ing_trib')])))
  const gastos = filas(Object.fromEntries(GASTOS.map(x => [x.id, vista(vGas, x.id, 'eo_erogacion')])))

  const badge = (label: string, v: number | null | undefined, unit: string, f: (x: number) => string) =>
    (ult && v != null ? { label, value: v, fecha: xFmtMonth(ult), unit, valueFormatter: f } : undefined)

  if (error) return <div className="bg-red-50 border border-red-200 text-red-700 text-[12px] rounded-lg p-3">No se pudieron cargar los datos fiscales: {error}</div>

  const detalle = (titulo: string, sub: string, items: Item[], datos: Fila[], v: Vista, setV: (v: Vista) => void,
                   sel: string[], setSel: (f: (p: string[]) => string[]) => void, r: [string, string], on: (f: string, t: string) => void, nombre: string) => (
    <ChartWrapper title={titulo} subtitle={sub} from={r[0]} to={r[1]} isLoading={loading} onRangeChange={on} downloadName={nombre} fullWidth height={360}>
      <Botones opts={VISTAS} val={v} on={setV} />
      <div className="flex flex-wrap gap-2 mb-3 px-2">
        {items.map(x => {
          const activo = sel.includes(x.id)
          return (
            <button key={x.id} onClick={() => setSel(p => (p.includes(x.id) ? p.filter(y => y !== x.id) : [...p, x.id]))}
              className="text-[10px] px-2 py-0.5 rounded-full border transition-colors"
              style={{ borderColor: x.color, background: activo ? x.color : 'white', color: activo ? 'white' : x.color }}>{x.label}</button>
          )
        })}
      </div>
      <div style={{ height: 280 }}>
        <LineChartSimple data={rango(datos, r)}
          series={items.filter(x => sel.includes(x.id)).map(x => ({ key: x.id, label: x.label, color: x.color }))}
          unit={v === 'acum' ? 'MM RD$' : ''} yFormatter={v === 'acum' ? mm0 : p1} refLine={v === 'yoy' ? 0 : undefined} />
      </div>
    </ChartWrapper>
  )

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      <TablaEjecucion M={M} pib={pib} ult={ult} loading={loading} />

      <ChartWrapper title="Ingresos y Erogación Total" subtitle={`MM de RD$ — ${flujo === 'acum' ? 'acumulado 12 meses' : 'flujo del mes'} · erogación = gastos + inversión`}
        from={r1[0]} to={r1[1]} isLoading={loading} onRangeChange={on1} downloadName="fiscal-ingresos-erogacion" height={350}>
        <Botones opts={[['acum', 'Acumulado 12 meses'], ['mes', 'Mensual']]} val={flujo} on={setFlujo} />
        <div style={{ height: 310 }}>
          <LineChartSimple data={rango(ingGasto, r1)} unit="MM RD$" yFormatter={mm0}
            series={[{ key: 'ing', label: 'Ingresos', color: C.blue }, { key: 'ero', label: 'Erogación', color: C.red }]} />
        </div>
      </ChartWrapper>

      <ChartWrapper title="Resultado Fiscal (% del PIB)" subtitle="Acumulado 12 meses sobre el PIB nominal de los últimos 4 trimestres publicados · negativo = déficit"
        lastValue={badge('Global GC', ult ? pctPib('res_global')(ult) : null, 'del PIB', p1)}
        from={r1[0]} to={r1[1]} isLoading={loading} onRangeChange={on1} downloadName="fiscal-resultado-pib" height={350}>
        <LineChartSimple data={rango(resultado, r1)} unit="del PIB" yFormatter={p1} refLine={0}
          series={[{ key: 'glo', label: 'Global Gob. Central', color: C.red, strokeWidth: 2.5 }, { key: 'pri', label: 'Primario Gob. Central', color: C.blue },
                   { key: 'spnf', label: 'Global SPNF', color: C.gray, dashed: true }]} />
      </ChartWrapper>

      <ChartWrapper title="Ingresos Tributarios" subtitle="Recaudación del mes en MM RD$ (barras) y crecimiento interanual del acumulado 12 meses (línea)"
        from={r2[0]} to={r2[1]} isLoading={loading} onRangeChange={on2} downloadName="fiscal-tributarios">
        <ComboChartDual data={rango(tributarios, r2)} barKey="nivel" barLabel="Ingresos tributarios (MM RD$)" barColor={C.blue}
          lineKey="yoy" lineLabel="Crec. interanual 12m %" lineColor={C.red} yLeftFormatter={mm0} yRightFormatter={p1} xFormatter={xFmtMonth} />
      </ChartWrapper>

      <ChartWrapper title="Intereses de la Deuda" subtitle="Acumulado 12 meses en MM RD$ (barras) y como % de los ingresos totales (línea)"
        from={r2[0]} to={r2[1]} isLoading={loading} onRangeChange={on2} downloadName="fiscal-intereses">
        <ComboChartDual data={rango(intereses, r2)} barKey="nivel" barLabel="Intereses (MM RD$)" barColor={C.lightBlue}
          lineKey="pct" lineLabel="% de los ingresos" lineColor={C.red} yLeftFormatter={mm0} yRightFormatter={p1} xFormatter={xFmtMonth} />
      </ChartWrapper>

      {detalle('Impuestos por Tipo', 'Acumulado 12 meses · % del total = sobre los ingresos tributarios · seleccionar impuestos',
        IMPUESTOS, impuestos, vImp, setVImp, selImp, setSelImp, r3, on3, 'fiscal-impuestos')}
      {detalle('Gasto por Tipo', 'Acumulado 12 meses · % del total = sobre la erogación total · seleccionar partidas',
        GASTOS, gastos, vGas, setVGas, selGas, setSelGas, r4, on4, 'fiscal-gastos')}

      <ChartWrapper title="Gasto de Capital" subtitle="Acumulado 12 meses en MM RD$ (barras) y % del PIB (línea)"
        from={r5[0]} to={r5[1]} isLoading={loading} onRangeChange={on5} downloadName="fiscal-gasto-capital">
        <ComboChartDual data={rango(capital, r5)} barKey="nivel" barLabel="Gasto de capital (MM RD$)" barColor={C.purple}
          lineKey="pct" lineLabel="% del PIB" lineColor={C.amber} yLeftFormatter={mm0} yRightFormatter={p1} xFormatter={xFmtMonth} />
      </ChartWrapper>

      <ChartWrapper title="Subsidios al Sector Eléctrico" subtitle="Acumulado 12 meses en MM RD$ (barras) y % del PIB (línea)"
        from={r5[0]} to={r5[1]} isLoading={loading} onRangeChange={on5} downloadName="fiscal-subsidio-electrico">
        <ComboChartDual data={rango(electrico, r5)} barKey="nivel" barLabel="Subsidio eléctrico (MM RD$)" barColor={C.amber}
          lineKey="pct" lineLabel="% del PIB" lineColor={C.blue} yLeftFormatter={mm0} yRightFormatter={v => `${v?.toFixed(2) ?? '—'}%`} xFormatter={xFmtMonth} />
      </ChartWrapper>

      <ChartWrapper title="Financiamiento Neto por Origen" subtitle="Incurrimiento neto de pasivos (desembolsos y emisiones menos amortizaciones), acumulado 12 meses, MM RD$"
        from={r5[0]} to={r5[1]} isLoading={loading} onRangeChange={on5} downloadName="fiscal-financiamiento" fullWidth>
        <LineChartSimple data={rango(financ, r5)} unit="MM RD$" yFormatter={mm} refLine={0}
          series={[{ key: 'int', label: 'Interno', color: C.blue }, { key: 'ext', label: 'Externo', color: C.amber }]} />
      </ChartWrapper>

      <p className="col-span-full text-[10px] text-[#9CA3AF]">
        Fuente: Ministerio de Hacienda y Economía, Estado de Operaciones del Gobierno Central Presupuestario (mensual, cifras preliminares). Gasto de capital según MEFP 1986.
        Resultado global = préstamo/endeudamiento neto, incluye la discrepancia estadística. En 2015 los ingresos incluyen RD$93,157 MM de donación por el descuento de la deuda de Petrocaribe.
      </p>
    </div>
  )
}

/* ─── Ejecución: último mes y acumulado del año ───────────────────── */
const FILAS_TABLA: { id: string; label: string; nivel: 0 | 1 | 2; saldo?: boolean }[] = [
  { id: 'eo_ing_tot', label: 'Ingresos totales', nivel: 0 },
  { id: 'ing_trib', label: 'Ingresos tributarios', nivel: 1 },
  { id: 'eo_isr', label: 'ISR', nivel: 2 },
  { id: 'iva', label: 'ITBIS', nivel: 2 },
  { id: 'i_sel', label: 'Selectivos', nivel: 2 },
  { id: 'isct', label: 'Comercio exterior', nivel: 2 },
  { id: 'eo_erogacion', label: 'Erogación total', nivel: 0 },
  { id: 'eo_remun', label: 'Remuneraciones', nivel: 1 },
  { id: 'eo_interes', label: 'Intereses', nivel: 1 },
  { id: 'eo_subs', label: 'Subsidios', nivel: 1 },
  { id: 'gk', label: 'Gasto de capital (informativo)', nivel: 1 },
  { id: 'res_primario', label: 'Resultado primario', nivel: 0, saldo: true },
  { id: 'res_global', label: 'Resultado global', nivel: 0, saldo: true },
]

function TablaEjecucion({ M, pib, ult, loading }: { M: Record<string, Mapa>; pib: Mapa; ult?: string; loading: boolean }) {
  if (loading || !ult) return (
    <div className="col-span-full bg-white rounded-xl border border-[#D1D9E0] p-4 text-[11px] text-[#6B7280]">
      {loading ? 'Cargando datos fiscales…' : 'Sin datos fiscales.'}</div>
  )
  const nMes = Number(ult.slice(5)), anio = Number(ult.slice(0, 4)), prev = mesMenos(ult, 12)
  const nombreMes = xFmtMonth(ult).slice(0, 3)
  const cab = [xFmtMonth(ult), xFmtMonth(prev), 'Var.', `Ene–${nombreMes} ${anio}`, `Ene–${nombreMes} ${anio - 1}`, 'Var.', '12 meses, % PIB']
  const variacion = (a: number | null, b: number | null, saldo?: boolean) => {
    if (a == null || b == null) return '—'
    if (saldo) return `${a - b >= 0 ? '+' : '−'}${miles(Math.abs(a - b))}`
    const c = crec(a, b)
    return c == null ? '—' : `${c >= 0 ? '+' : '−'}${Math.abs(c).toFixed(1)}%`
  }
  return (
    <div className="col-span-full bg-white rounded-xl border border-[#D1D9E0] shadow-sm p-4">
      <h3 className="text-[13px] font-semibold text-[#1A202C]">Ejecución Fiscal del Gobierno Central — {xFmtMonth(ult)}</h3>
      <p className="text-[11px] text-[#6B7280] mb-2">MM de RD$ · variación en % (en los resultados, diferencia en MM RD$)</p>
      <div className="overflow-x-auto">
        <table className="w-full text-[11px] tabular-nums">
          <thead><tr className="text-[#6B7280] border-b border-[#E2E8F0]">
            <th className="text-left font-medium py-1.5 px-2">Partida</th>
            {cab.map((h, i) => <th key={i} className="text-right font-medium py-1.5 px-2 whitespace-nowrap">{h}</th>)}
          </tr></thead>
          <tbody>
            {FILAS_TABLA.map(f => {
              const m = M[f.id], a = m?.[ult] ?? null, b = m?.[prev] ?? null
              const ya = suma(m, ult, nMes), yb = suma(m, prev, nMes), s = suma(m, ult)
              return (
                <tr key={f.id} className={`border-b border-[#F1F3F6] ${f.nivel === 0 ? 'font-semibold text-[#1A202C] bg-[#F7F8FA]' : 'text-[#4A5568]'}`}>
                  <td className={`py-1.5 whitespace-nowrap ${['px-2', 'pl-6 pr-2', 'pl-10 pr-2'][f.nivel]}`}>{f.label}</td>
                  {[miles(a), miles(b), variacion(a, b, f.saldo), miles(ya), miles(yb), variacion(ya, yb, f.saldo),
                    s != null && pib[ult] ? `${((s / pib[ult]) * 100).toFixed(1)}%` : '—'].map((x, i) =>
                    <td key={i} className="px-2 text-right whitespace-nowrap">{x}</td>)}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
