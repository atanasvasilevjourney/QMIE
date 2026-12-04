import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { RuleScreenerRow } from '../types'
import { Empty, PanelShell } from './RadarPanel'

type Props = {
  row: RuleScreenerRow | null
}

export function RuleTerminalChart({ row }: Props) {
  const hostRef = useRef<HTMLDivElement>(null)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    const el = hostRef.current
    if (!el || !row) return

    let disposed = false
    const run = async () => {
      setErr(null)
      try {
        const data = await api.chartsRule(
          row.symbol,
          row.timeframe,
          180,
          row.signal_price,
          row.stop_loss ?? undefined,
          row.take_profit ?? undefined,
        )
        if (disposed || !hostRef.current) return
        const { createChart, ColorType, CrosshairMode } = await import('lightweight-charts')
        hostRef.current.replaceChildren()
        const chart = createChart(hostRef.current, {
          height: 320,
          layout: {
            background: { type: ColorType.Solid, color: 'transparent' },
            textColor: '#a7b6c6',
          },
          grid: { vertLines: { color: '#33415544' }, horzLines: { color: '#33415544' } },
          crosshair: { mode: CrosshairMode.Normal },
          timeScale: { borderColor: '#334155' },
          rightPriceScale: { borderColor: '#334155' },
        })
        const candle = chart.addCandlestickSeries({
          upColor: '#5dcc8a',
          downColor: '#e85a8c',
          borderVisible: false,
          wickUpColor: '#5dcc8a',
          wickDownColor: '#e85a8c',
        })
        candle.setData(
          data.bars.map((b) => ({
            time: Math.floor(b.t / 1000) as import('lightweight-charts').UTCTimestamp,
            open: b.o,
            high: b.h,
            low: b.l,
            close: b.c,
          })),
        )
        const ema20 = chart.addLineSeries({ color: '#3ec8d8', lineWidth: 2 })
        ema20.setData(
          data.ema20.map((p) => ({
            time: Math.floor(p.t / 1000) as import('lightweight-charts').UTCTimestamp,
            value: p.v,
          })),
        )
        const ema50 = chart.addLineSeries({ color: '#e0a54b', lineWidth: 2 })
        ema50.setData(
          data.ema50.map((p) => ({
            time: Math.floor(p.t / 1000) as import('lightweight-charts').UTCTimestamp,
            value: p.v,
          })),
        )
        const lv = data.levels || {}
        for (const [key, price] of Object.entries(lv)) {
          if (price == null) continue
          candle.createPriceLine({
            price: Number(price),
            title: key,
            lineWidth: 1,
            color: key === 'stop' ? '#e85a8c' : key === 'take_profit' ? '#5dcc8a' : '#3ec8d8',
          })
        }
        chart.timeScale().fitContent()
        return () => chart.remove()
      } catch (e) {
        if (!disposed) setErr(e instanceof Error ? e.message : 'Chart failed')
      }
    }
    const cleanupPromise = run()
    return () => {
      disposed = true
      void cleanupPromise
      el.replaceChildren()
    }
  }, [row])

  if (!row) {
    return (
      <PanelShell title="Chart" subtitle="Select a signal row">
        <Empty>Pick a row to load OHLC + EMA20/50.</Empty>
      </PanelShell>
    )
  }

  return (
    <PanelShell title="Chart" subtitle={`${row.symbol} · ${row.timeframe} · ${row.rule_id}`}>
      {err ? <Empty>{err}</Empty> : null}
      <div ref={hostRef} className="w-full min-h-[320px]" />
    </PanelShell>
  )
}