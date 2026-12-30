import type { Agregacion, Transformacion } from './laboratorio'

/* Variables que el Laboratorio ofrece para pronosticar. Lista corta a propósito: solo las que
   (a) tienen un vínculo razonable con las noticias económicas (precios, actividad, confianza,
   mercado cambiario, crédito, recaudación) y (b) se publican con rezago, así que el sentimiento
   del mes aporta información antes del dato oficial. Al elegir una se ponen la transformación y
   la agregación que le corresponden. Para agregar o quitar variables basta editar esta lista. */
export type ObjetivoLab = { id: string; nombre: string; grupo: string; transf: Transformacion; agreg: Agregacion }

export const OBJETIVOS_LAB: ObjetivoLab[] = [
  { id: 'ipc_rd',        nombre: 'Inflación general (IPC)',               grupo: 'Precios',                transf: 'pct_mm', agreg: 'promedio' },
  { id: 'ipc_sub',       nombre: 'Inflación subyacente',                  grupo: 'Precios',                transf: 'pct_mm', agreg: 'promedio' },
  { id: 'inf_AyBNA',     nombre: 'Inflación de alimentos y bebidas',      grupo: 'Precios',                transf: 'pct_mm', agreg: 'promedio' },
  { id: 'inf_transport', nombre: 'Inflación de transporte',               grupo: 'Precios',                transf: 'pct_mm', agreg: 'promedio' },
  { id: 'imae',          nombre: 'Actividad económica (IMAE)',            grupo: 'Actividad y confianza',  transf: 'pct_aa', agreg: 'promedio' },
  { id: 'ICI',           nombre: 'Índice de confianza',                   grupo: 'Actividad y confianza',  transf: 'nivel',  agreg: 'promedio' },
  { id: 'rem_fam',       nombre: 'Remesas familiares',                    grupo: 'Sector externo',         transf: 'pct_aa', agreg: 'suma' },
  { id: 'tcn_venta_m',   nombre: 'Tipo de cambio (venta, promedio mes)',  grupo: 'Sector externo',         transf: 'pct_mm', agreg: 'promedio' },
  { id: 'embi_rd',       nombre: 'Riesgo país (EMBI RD)',                 grupo: 'Sector externo',         transf: 'nivel',  agreg: 'promedio' },
  { id: 'prest_tot',     nombre: 'Crédito al sector privado (MN)',        grupo: 'Crédito',                transf: 'pct_aa', agreg: 'ultimo' },
  { id: 'ing_trib',      nombre: 'Ingresos tributarios',                  grupo: 'Fiscal',                 transf: 'pct_aa', agreg: 'suma' },
  { id: 'iva',           nombre: 'Recaudación de ITBIS',                  grupo: 'Fiscal',                 transf: 'pct_aa', agreg: 'suma' },
]
