import { useCallback, useEffect, useState } from 'react'
import { Activity, Cpu, HardDrive, RefreshCw, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { toast } from '../components/Toast'

interface CacheEntry {
  files: number
  bytes: number
}

interface SystemStatus {
  data_dir: string
  disk: { total: number; used: number; free: number }
  inference: { active_provider: string; providers: string[]; cuda_available: boolean }
  queue: { queued: number; scanning: number }
  cache: Record<string, CacheEntry>
}

const CACHE_LABELS: Record<string, string> = {
  models: 'Models (protected)',
  thumbnails: 'Segment thumbnails',
  posters: 'Posters',
  previews: 'Preview clips',
  hover: 'Hover previews',
  feedback: 'Feedback frames',
}

function bytes(value: number): string {
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(1)} GB`
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} MB`
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${value} B`
}

export default function System() {
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      setStatus(await api.get<SystemStatus>('/api/system/status', { signal }))
      setError('')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load system status.')
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
    const id = setInterval(() => {
      controller.abort()
      load().catch(() => {})
    }, 10000)
    return () => { clearInterval(id); controller.abort() }
  }, [load])

  const clear = async (kind: string) => {
    setBusy(kind)
    try {
      const cache = await api.post<Record<string, CacheEntry>>('/api/system/cache/clear', { kind })
      setStatus(prev => prev ? { ...prev, cache } : prev)
      toast.success(`Cleared ${kind}.`)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : `Could not clear ${kind}.`)
    } finally {
      setBusy('')
    }
  }

  if (!status) return <p className="text-sm text-muted">{error || 'Loading system status…'}</p>

  const diskPct = status.disk.total ? Math.round((status.disk.used / status.disk.total) * 100) : 0

  return (
    <div className="space-y-6">
      <div>
        <p className="text-[11px] uppercase tracking-[0.22em] text-hayaa-gold/80">System</p>
        <h1 className="mt-1 flex items-center gap-2 text-3xl font-semibold tracking-tight text-white">
          <Activity size={26} className="text-hayaa-gold" /> System status
        </h1>
        <p className="mt-1 text-sm text-muted">Inference, queue, disk and cache health.</p>
      </div>

      <div className="grid gap-3 md:grid-cols-3">
        <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
          <p className="flex items-center gap-2 text-xs uppercase tracking-wide text-muted"><Cpu size={14} /> Inference</p>
          <p className="mt-2 text-2xl font-semibold text-green-400">{status.inference.active_provider}</p>
          <p className="mt-1 text-xs text-muted">{status.inference.providers.join(' → ')}</p>
          <p className="mt-1 text-xs text-muted">{status.inference.cuda_available ? 'CUDA visible' : 'CPU only'}</p>
        </section>
        <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
          <p className="text-xs uppercase tracking-wide text-muted">Scan queue</p>
          <p className="mt-2 text-2xl font-semibold text-white">{status.queue.queued}</p>
          <p className="mt-1 text-xs text-muted">{status.queue.scanning} scanning now</p>
        </section>
        <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
          <p className="flex items-center gap-2 text-xs uppercase tracking-wide text-muted"><HardDrive size={14} /> Data disk</p>
          <p className="mt-2 text-2xl font-semibold text-white">{diskPct}% used</p>
          <p className="mt-1 text-xs text-muted">{bytes(status.disk.free)} free of {bytes(status.disk.total)}</p>
          <p className="mt-1 break-all text-[11px] text-faint">{status.data_dir}</p>
        </section>
      </div>

      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80">
        <div className="flex items-center justify-between border-b border-hayaa-border px-4 py-3">
          <p className="text-sm font-medium text-gray-200">Caches</p>
          <button onClick={() => load()} className="btn-outline text-xs"><RefreshCw size={12} /> Refresh</button>
        </div>
        <ul className="divide-y divide-hayaa-border/60">
          {Object.entries(status.cache).map(([kind, entry]) => (
            <li key={kind} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
              <span className="min-w-0 flex-1 text-gray-200">{CACHE_LABELS[kind] ?? kind}</span>
              <span className="text-xs tabular-nums text-muted">{entry.files} files · {bytes(entry.bytes)}</span>
              {kind !== 'models' && (
                <button onClick={() => clear(kind)} disabled={busy === kind} className="btn-danger text-xs">
                  <Trash2 size={12} /> {busy === kind ? 'Clearing…' : 'Clear'}
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>

      {error && <p className="text-sm text-red-400">{error}</p>}
    </div>
  )
}
