import { useCallback, useEffect, useRef, useState } from 'react'
import { Activity, AlertTriangle, Cpu, HardDrive, RefreshCw, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { toast } from '../components/Toast'

interface CacheEntry {
  files: number
  bytes: number
  clearable: boolean
}

interface ScanFailure {
  plex_guid: string
  title: string
  error_msg: string
  finished_at: string | null
  resolution: string | null
}

interface SystemStatus {
  data_dir: string
  uptime_s: number
  disk: { total: number; used: number; free: number }
  memory: { total: number; used: number; available: number } | null
  load: number[] | null
  cpu_count: number | null
  inference: {
    active_provider: string
    providers: string[]
    available_providers: string[]
    cuda_available: boolean
  }
  ffmpeg: { hwaccels: string[] }
  queue: { queued: number; scanning: number }
  scans: { recent_failures: ScanFailure[] }
  cache: Record<string, CacheEntry>
}

const CACHE_LABELS: Record<string, string> = {
  models: 'Models',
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

function duration(seconds: number): string {
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  if (d) return `${d}d ${h}h`
  if (h) return `${h}h ${m}m`
  return `${m}m`
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
      <p className="text-xs uppercase tracking-wide text-muted">{title}</p>
      {children}
    </section>
  )
}

export default function System() {
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [busy, setBusy] = useState('')
  const [confirming, setConfirming] = useState('')
  const [confirmReset, setConfirmReset] = useState<'' | 'scans' | 'models'>('')
  const [error, setError] = useState('')
  const alive = useRef(true)

  const load = useCallback(async (refresh = false, signal?: AbortSignal) => {
    try {
      const query = refresh ? '?refresh=1' : ''
      const next = await api.get<SystemStatus>(`/api/system/status${query}`, { signal })
      if (!alive.current) return
      setStatus(next)
      setError('')
    } catch (e) {
      if (!alive.current) return
      setError(e instanceof Error ? e.message : 'Could not load system status.')
    }
  }, [])

  useEffect(() => {
    alive.current = true
    const controller = new AbortController()
    load(false, controller.signal)
    const id = setInterval(() => { load() }, 10000)
    return () => {
      alive.current = false
      clearInterval(id)
      controller.abort()
    }
  }, [load])

  const clear = async (kind: string) => {
    setBusy(kind)
    try {
      const cache = await api.post<Record<string, CacheEntry>>('/api/system/cache/clear', { kind })
      setStatus(prev => prev ? { ...prev, cache } : prev)
      toast.success(`Cleared ${CACHE_LABELS[kind] ?? kind}.`)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : `Could not clear ${kind}.`)
    } finally {
      setBusy('')
      setConfirming('')
    }
  }

  const resetData = async (kind: 'scans' | 'models') => {
    setBusy(kind)
    try {
      await api.post(`/api/system/reset/${kind}`, { confirm: true })
      toast.success(kind === 'scans' ? 'Scan results cleared; titles are pending again.' : 'Detection models deleted.')
      setConfirmReset('')
      await load(true)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : `Could not reset ${kind}.`)
    } finally {
      setBusy('')
    }
  }

  if (!status) return <p className="text-sm text-muted">{error || 'Loading system status…'}</p>

  const diskPct = status.disk.total ? Math.round((status.disk.used / status.disk.total) * 100) : 0
  const diskLow = status.disk.total > 0 && status.disk.free / status.disk.total < 0.05
  const memPct = status.memory?.total ? Math.round((status.memory.used / status.memory.total) * 100) : null
  const hwaccels = status.ffmpeg.hwaccels
  const scansRunning = status.queue.scanning > 0

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] uppercase tracking-[0.22em] text-hayaa-gold/80">System</p>
          <h1 className="mt-1 flex items-center gap-2 text-3xl font-semibold tracking-tight text-white">
            <Activity size={26} className="text-hayaa-gold" /> System status
          </h1>
          <p className="mt-1 text-sm text-muted">Inference, hardware, queue, disk and cache health.</p>
        </div>
        <button onClick={() => load(true)} className="btn-outline text-xs py-1 px-2">
          <RefreshCw size={12} /> Refresh
        </button>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <Card title="Inference">
          <p className="mt-2 text-2xl font-semibold text-green-400">{status.inference.active_provider.toUpperCase()}</p>
          <p className="mt-1 text-xs text-muted">Using: {status.inference.providers.join(' → ')}</p>
          <p className="mt-1 text-xs text-muted">
            {status.inference.cuda_available ? 'CUDA is available' : 'CPU only'}
          </p>
          {status.inference.available_providers.length > 0 && (
            <p className="mt-1 break-words text-[11px] text-faint">
              Available: {status.inference.available_providers.join(', ')}
            </p>
          )}
        </Card>
        <Card title="Scan queue">
          <p className="mt-2 text-2xl font-semibold text-white">{status.queue.queued}</p>
          <p className="mt-1 text-xs text-muted">{status.queue.scanning} scanning now</p>
        </Card>
        <Card title="Data disk">
          <p className={`mt-2 text-2xl font-semibold ${diskLow ? 'text-red-400' : 'text-white'}`}>{diskPct}% used</p>
          <p className={`mt-1 text-xs ${diskLow ? 'text-red-400' : 'text-muted'}`}>
            {bytes(status.disk.free)} free of {bytes(status.disk.total)}
          </p>
          <p className="mt-1 break-all text-[11px] text-faint">{status.data_dir}</p>
        </Card>
        <Card title="Host">
          <p className="mt-2 text-lg font-semibold text-white">
            {status.load ? status.load.map(n => n.toFixed(2)).join(' / ') : 'No load data'}
          </p>
          <p className="mt-1 text-xs text-muted">
            load (1/5/15 min){status.cpu_count ? ` · ${status.cpu_count} CPUs` : ''}
          </p>
          {status.memory && (
            <p className="mt-1 text-xs text-muted">
              Memory {memPct}% · {bytes(status.memory.available)} free
            </p>
          )}
          <p className="mt-1 text-[11px] text-faint">Up {duration(status.uptime_s)}</p>
        </Card>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card title="Hardware decoding">
          <p className="mt-2 flex items-center gap-2 text-sm text-gray-200">
            <Cpu size={15} className={hwaccels.length ? 'text-green-400' : 'text-muted'} />
            {hwaccels.length ? 'ffmpeg reports hardware decoding' : 'No hardware decoders reported'}
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {hwaccels.length === 0
              ? <span className="text-xs text-muted">Software decode only.</span>
              : hwaccels.map(name => (
                <span key={name} className="rounded-full bg-white/5 px-2 py-0.5 text-[11px] text-gray-300">{name}</span>
              ))}
          </div>
          <p className="mt-2 text-[11px] text-faint">
            Detection here does not prove a device is passed through. A scan still falls back to software when ffmpeg cannot open the decoder.
          </p>
        </Card>

        <Card title="Recent scan errors">
          {status.scans.recent_failures.length === 0 ? (
            <p className="mt-2 text-sm text-muted">No failed scans recorded.</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {status.scans.recent_failures.map(row => (
                <li key={`${row.plex_guid}-${row.finished_at ?? ''}-${row.resolution ?? ''}`} className="text-xs">
                  <p className="flex items-center gap-1.5 text-gray-200">
                    <AlertTriangle size={12} className="flex-shrink-0 text-red-400" />
                    <span className="min-w-0 truncate" title={row.title}>{row.title}</span>
                    {row.resolution && <span className="text-faint">{row.resolution}p</span>}
                  </p>
                  <p className="mt-0.5 break-words text-red-300/80" title={row.error_msg}>{row.error_msg}</p>
                  {row.finished_at && <p className="mt-0.5 text-faint">{row.finished_at}</p>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80">
        <div className="flex items-center justify-between border-b border-hayaa-border px-4 py-3">
          <p className="flex items-center gap-2 text-sm font-medium text-gray-200"><HardDrive size={15} /> Caches</p>
          <span className="text-[11px] text-faint">Models and feedback frames are protected</span>
        </div>
        <ul className="divide-y divide-hayaa-border/60">
          {Object.entries(status.cache).map(([kind, entry]) => (
            <li key={kind} className="flex flex-wrap items-center gap-2 px-4 py-3 text-sm">
              <span className="min-w-0 flex-1 text-gray-200">{CACHE_LABELS[kind] ?? kind}</span>
              <span className="text-xs tabular-nums text-muted">{entry.files} files · {bytes(entry.bytes)}</span>
              {entry.clearable ? (
                confirming === kind ? (
                  <span className="flex items-center gap-1.5">
                    <button onClick={() => clear(kind)} disabled={busy === kind} className="btn-danger text-xs">
                      <Trash2 size={12} /> {busy === kind ? 'Clearing…' : 'Confirm'}
                    </button>
                    <button onClick={() => setConfirming('')} className="btn-outline text-xs">Cancel</button>
                  </span>
                ) : (
                  <button onClick={() => setConfirming(kind)} className="btn-outline text-xs">
                    <Trash2 size={12} /> Clear
                  </button>
                )
              ) : (
                <span className="text-[11px] text-faint" title={kind === 'feedback' ? 'Feedback frames are kept so the verifier can learn from them.' : 'Model files are needed for scanning.'}>
                  Protected
                </span>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80">
        <div className="border-b border-hayaa-border px-4 py-3">
          <p className="text-sm font-medium text-gray-200">Maintenance</p>
          <p className="mt-0.5 text-[11px] text-faint">Actions here delete data and cannot be undone.</p>
        </div>
        <ul className="divide-y divide-hayaa-border/60">
          <li className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
            <div className="min-w-0 flex-1">
              <p className="text-gray-200">Scan results</p>
              <p className="mt-0.5 text-xs text-muted">
                Delete every segment and set all titles back to pending. Settings, users and skip history are kept.
              </p>
            </div>
            {confirmReset === 'scans' ? (
              <span className="flex items-center gap-1.5">
                <button onClick={() => resetData('scans')} disabled={busy === 'scans'} className="btn-danger text-xs">
                  <Trash2 size={12} /> {busy === 'scans' ? 'Clearing…' : 'Confirm reset'}
                </button>
                <button onClick={() => setConfirmReset('')} className="btn-outline text-xs">Cancel</button>
              </span>
            ) : (
              <button
                onClick={() => setConfirmReset('scans')}
                disabled={scansRunning}
                title={scansRunning ? 'Stop the running scans first' : undefined}
                className="btn-outline text-xs disabled:opacity-40"
              >
                <Trash2 size={12} /> Reset scans
              </button>
            )}
          </li>
          <li className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
            <div className="min-w-0 flex-1">
              <p className="text-gray-200">Detection models</p>
              <p className="mt-0.5 text-xs text-muted">
                Remove downloaded NudeNet 640m and SigLIP weights. They download again on the next scan;
                the bundled 320n model is untouched.
              </p>
            </div>
            {confirmReset === 'models' ? (
              <span className="flex items-center gap-1.5">
                <button onClick={() => resetData('models')} disabled={busy === 'models'} className="btn-danger text-xs">
                  <Trash2 size={12} /> {busy === 'models' ? 'Deleting…' : 'Confirm delete'}
                </button>
                <button onClick={() => setConfirmReset('')} className="btn-outline text-xs">Cancel</button>
              </span>
            ) : (
              <button
                onClick={() => setConfirmReset('models')}
                disabled={scansRunning}
                title={scansRunning ? 'Stop the running scans first' : undefined}
                className="btn-outline text-xs disabled:opacity-40"
              >
                <Trash2 size={12} /> Delete models
              </button>
            )}
          </li>
        </ul>
        {scansRunning && (
          <p className="border-t border-hayaa-border px-4 py-2 text-xs text-yellow-400">
            A scan is running. Wait for it to finish before resetting scan data or deleting models.
          </p>
        )}
      </section>

      {error && <p className="text-sm text-red-400">{error}</p>}
    </div>
  )
}
