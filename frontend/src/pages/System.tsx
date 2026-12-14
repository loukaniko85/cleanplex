import { useCallback, useEffect, useRef, useState } from 'react'
import { Activity, AlertTriangle, Cpu, HardDrive, RefreshCw, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { toast } from '../components/Toast'
import { useT, type TranslationKey } from '../i18n'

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

const CACHE_LABELS: Record<string, TranslationKey> = {
  models: 'sys_cache_models',
  thumbnails: 'sys_cache_thumbnails',
  posters: 'sys_cache_posters',
  previews: 'sys_cache_previews',
  hover: 'sys_cache_hover',
  feedback: 'sys_cache_feedback',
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
  const { t } = useT()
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
      setError(e instanceof Error ? e.message : t('sys_err_load'))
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

  const cacheLabel = (kind: string) => {
    const key = CACHE_LABELS[kind]
    return key ? t(key) : kind
  }

  const clear = async (kind: string) => {
    setBusy(kind)
    try {
      const cache = await api.post<Record<string, CacheEntry>>('/api/system/cache/clear', { kind })
      setStatus(prev => prev ? { ...prev, cache } : prev)
      toast.success(t('sys_cache_cleared', { label: cacheLabel(kind) }))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('sys_cache_clear_error', { kind }))
    } finally {
      setBusy('')
      setConfirming('')
    }
  }

  const resetData = async (kind: 'scans' | 'models') => {
    setBusy(kind)
    try {
      await api.post(`/api/system/reset/${kind}`, { confirm: true })
      toast.success(kind === 'scans' ? t('sys_reset_scans_done') : t('sys_reset_models_done'))
      setConfirmReset('')
      await load(true)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('sys_reset_error', { kind }))
    } finally {
      setBusy('')
    }
  }

  if (!status) return <p className="text-sm text-muted">{error || t('sys_loading')}</p>

  const diskPct = status.disk.total ? Math.round((status.disk.used / status.disk.total) * 100) : 0
  const diskLow = status.disk.total > 0 && status.disk.free / status.disk.total < 0.05
  const memPct = status.memory?.total ? Math.round((status.memory.used / status.memory.total) * 100) : null
  const hwaccels = status.ffmpeg.hwaccels
  const scansRunning = status.queue.scanning > 0

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] uppercase tracking-[0.22em] text-hayaa-gold/80">{t('sys_eyebrow')}</p>
          <h1 className="mt-1 flex items-center gap-2 text-3xl font-semibold tracking-tight text-white">
            <Activity size={26} className="text-hayaa-gold" /> {t('sys_title')}
          </h1>
          <p className="mt-1 text-sm text-muted">{t('sys_subtitle')}</p>
        </div>
        <button onClick={() => load(true)} className="btn-outline text-xs py-1 px-2">
          <RefreshCw size={12} /> {t('common_refresh')}
        </button>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <Card title={t('sys_card_inference')}>
          <p className="mt-2 text-2xl font-semibold text-green-400">{status.inference.active_provider.toUpperCase()}</p>
          <p className="mt-1 text-xs text-muted">{t('sys_using', { providers: status.inference.providers.join(' → ') })}</p>
          <p className="mt-1 text-xs text-muted">
            {status.inference.cuda_available ? t('sys_cuda_available') : t('sys_cpu_only')}
          </p>
          {status.inference.available_providers.length > 0 && (
            <p className="mt-1 break-words text-[11px] text-muted">
              {t('sys_available_providers', { providers: status.inference.available_providers.join(', ') })}
            </p>
          )}
        </Card>
        <Card title={t('sys_card_queue')}>
          <p className="mt-2 text-2xl font-semibold text-white">{status.queue.queued}</p>
          <p className="mt-1 text-xs text-muted">{t('sys_scanning_now', { count: status.queue.scanning })}</p>
        </Card>
        <Card title={t('sys_card_disk')}>
          <p className={`mt-2 text-2xl font-semibold ${diskLow ? 'text-red-400' : 'text-white'}`}>{t('sys_disk_used', { pct: diskPct })}</p>
          <p className={`mt-1 text-xs ${diskLow ? 'text-red-400' : 'text-muted'}`}>
            {t('sys_disk_free', { free: bytes(status.disk.free), total: bytes(status.disk.total) })}
          </p>
          <p className="mt-1 break-all text-[11px] text-muted">{status.data_dir}</p>
        </Card>
        <Card title={t('sys_card_host')}>
          <p className="mt-2 text-lg font-semibold text-white">
            {status.load ? status.load.map(n => n.toFixed(2)).join(' / ') : t('sys_no_load')}
          </p>
          <p className="mt-1 text-xs text-muted">
            {t('sys_load_label')}{status.cpu_count ? t('sys_cpus', { count: status.cpu_count }) : ''}
          </p>
          {status.memory && (
            <p className="mt-1 text-xs text-muted">
              {t('sys_memory', { pct: memPct ?? '', free: bytes(status.memory.available) })}
            </p>
          )}
          <p className="mt-1 text-[11px] text-muted">{t('sys_uptime', { duration: duration(status.uptime_s) })}</p>
        </Card>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card title={t('sys_card_hw')}>
          <p className="mt-2 flex items-center gap-2 text-sm text-gray-200">
            <Cpu size={15} className={hwaccels.length ? 'text-green-400' : 'text-muted'} />
            {hwaccels.length ? t('sys_hw_ok') : t('sys_hw_none')}
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {hwaccels.length === 0
              ? <span className="text-xs text-muted">{t('sys_software_only')}</span>
              : hwaccels.map(name => (
                <span key={name} className="rounded-full bg-white/5 px-2 py-0.5 text-[11px] text-gray-300">{name}</span>
              ))}
          </div>
          <p className="mt-2 text-[11px] text-muted">
            {t('sys_hw_note')}
          </p>
        </Card>

        <Card title={t('sys_card_failures')}>
          {status.scans.recent_failures.length === 0 ? (
            <p className="mt-2 text-sm text-muted">{t('sys_no_failures')}</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {status.scans.recent_failures.map(row => (
                <li key={`${row.plex_guid}-${row.finished_at ?? ''}-${row.resolution ?? ''}`} className="text-xs">
                  <p className="flex items-center gap-1.5 text-gray-200">
                    <AlertTriangle size={12} className="flex-shrink-0 text-red-400" />
                    <span className="min-w-0 truncate" title={row.title}>{row.title}</span>
                    {row.resolution && <span className="text-muted">{row.resolution}p</span>}
                  </p>
                  <p className="mt-0.5 break-words text-red-300/80" title={row.error_msg}>{row.error_msg}</p>
                  {row.finished_at && <p className="mt-0.5 text-muted">{row.finished_at}</p>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80">
        <div className="flex items-center justify-between border-b border-hayaa-border px-4 py-3">
          <p className="flex items-center gap-2 text-sm font-medium text-gray-200"><HardDrive size={15} /> {t('sys_caches')}</p>
          <span className="text-[11px] text-muted">{t('sys_protected_note')}</span>
        </div>
        <ul className="divide-y divide-hayaa-border/60">
          {Object.entries(status.cache).map(([kind, entry]) => (
            <li key={kind} className="flex flex-wrap items-center gap-2 px-4 py-3 text-sm">
              <span className="min-w-0 flex-1 text-gray-200">{cacheLabel(kind)}</span>
              <span className="text-xs tabular-nums text-muted">{t('sys_cache_files', { count: entry.files, size: bytes(entry.bytes) })}</span>
              {entry.clearable ? (
                confirming === kind ? (
                  <span className="flex items-center gap-1.5">
                    <button onClick={() => clear(kind)} disabled={busy === kind} className="btn-danger text-xs">
                      <Trash2 size={12} /> {busy === kind ? t('sys_clearing') : t('common_confirm')}
                    </button>
                    <button onClick={() => setConfirming('')} className="btn-outline text-xs">{t('common_cancel')}</button>
                  </span>
                ) : (
                  <button onClick={() => setConfirming(kind)} className="btn-outline text-xs">
                    <Trash2 size={12} /> {t('common_clear')}
                  </button>
                )
              ) : (
                <span className="text-[11px] text-muted" title={kind === 'feedback' ? t('sys_protected_feedback_title') : t('sys_protected_models_title')}>
                  {t('sys_protected')}
                </span>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80">
        <div className="border-b border-hayaa-border px-4 py-3">
          <p className="text-sm font-medium text-gray-200">{t('sys_maintenance')}</p>
          <p className="mt-0.5 text-[11px] text-muted">{t('sys_maintenance_note')}</p>
        </div>
        <ul className="divide-y divide-hayaa-border/60">
          <li className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
            <div className="min-w-0 flex-1">
              <p className="text-gray-200">{t('sys_scan_results')}</p>
              <p className="mt-0.5 text-xs text-muted">
                {t('sys_scan_results_desc')}
              </p>
            </div>
            {confirmReset === 'scans' ? (
              <span className="flex items-center gap-1.5">
                <button onClick={() => resetData('scans')} disabled={busy === 'scans'} className="btn-danger text-xs">
                  <Trash2 size={12} /> {busy === 'scans' ? t('sys_clearing') : t('sys_confirm_reset')}
                </button>
                <button onClick={() => setConfirmReset('')} className="btn-outline text-xs">{t('common_cancel')}</button>
              </span>
            ) : (
              <button
                onClick={() => setConfirmReset('scans')}
                disabled={scansRunning}
                title={scansRunning ? t('sys_stop_scans_first') : undefined}
                className="btn-outline text-xs disabled:opacity-40"
              >
                <Trash2 size={12} /> {t('sys_reset_scans')}
              </button>
            )}
          </li>
          <li className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
            <div className="min-w-0 flex-1">
              <p className="text-gray-200">{t('sys_models')}</p>
              <p className="mt-0.5 text-xs text-muted">
                {t('sys_models_desc')}
              </p>
            </div>
            {confirmReset === 'models' ? (
              <span className="flex items-center gap-1.5">
                <button onClick={() => resetData('models')} disabled={busy === 'models'} className="btn-danger text-xs">
                  <Trash2 size={12} /> {busy === 'models' ? t('common_deleting') : t('sys_confirm_delete')}
                </button>
                <button onClick={() => setConfirmReset('')} className="btn-outline text-xs">{t('common_cancel')}</button>
              </span>
            ) : (
              <button
                onClick={() => setConfirmReset('models')}
                disabled={scansRunning}
                title={scansRunning ? t('sys_stop_scans_first') : undefined}
                className="btn-outline text-xs disabled:opacity-40"
              >
                <Trash2 size={12} /> {t('sys_delete_models')}
              </button>
            )}
          </li>
        </ul>
        {scansRunning && (
          <p className="border-t border-hayaa-border px-4 py-2 text-xs text-yellow-400">
            {t('sys_scan_running')}
          </p>
        )}
      </section>

      {error && <p className="text-sm text-red-400">{error}</p>}
    </div>
  )
}
