import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { useT } from '../i18n'
import { CheckCircle2, RefreshCw, Search, ShieldQuestion } from 'lucide-react'

interface Counts {
  local: number
  imported: number
  available: number
  missing: number
  total: number
}

interface TitleCoverage {
  plex_guid: string
  title: string
  year: number | null
  media_type: string
  library_title: string
  local_segments: number
  videoskip_status: string | null
  skipdb_matches: number
  jumpscare_available: number
  coverage_state: string
}

interface WatchStatus {
  directory: string
  counts: { done: number; error: number; skipped: number; total: number }
}

interface ResolveResult {
  plex_guid: string
  ok: boolean
  actions: string[]
  imported: number
  error: string
}

const STATES = ['', 'local', 'imported', 'available', 'missing']

export default function Coverage() {
  const { t } = useT()
  const [counts, setCounts] = useState<Counts | null>(null)
  const [titles, setTitles] = useState<TitleCoverage[]>([])
  const [state, setState] = useState('')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [watch, setWatch] = useState<WatchStatus | null>(null)
  const [watchDir, setWatchDir] = useState('')
  const [watchBusy, setWatchBusy] = useState(false)

  const load = async () => {
    const params = new URLSearchParams({ limit: '100' })
    if (state) params.set('state', state)
    if (query.trim()) params.set('q', query.trim())
    const [c, res, w] = await Promise.all([
      api.get<Counts>('/api/coverage/counts'),
      api.get<{ titles: TitleCoverage[] }>(`/api/coverage/titles?${params}`),
      api.get<WatchStatus>('/api/import/watch/status'),
    ])
    setCounts(c)
    setTitles(res.titles)
    setWatch(w)
    setSelected(prev => new Set([...prev].filter(guid => res.titles.some(row => row.plex_guid === guid))))
  }

  useEffect(() => { load().catch(() => setMessage(t('cov_err_load'))) }, [state])
  useEffect(() => { if (watch?.directory) setWatchDir(watch.directory) }, [watch?.directory])

  const saveWatch = async () => {
    setWatchBusy(true)
    setMessage('')
    try {
      await api.put('/api/settings', { import_watch_dir: watchDir.trim() })
      await load()
      setMessage(t('cov_watch_saved'))
    } catch (e) {
      setMessage(e instanceof Error ? e.message : t('cov_watch_save_error'))
    } finally {
      setWatchBusy(false)
    }
  }

  const scanWatch = async () => {
    setWatchBusy(true)
    setMessage('')
    try {
      const r = await api.post<{ scanned: number; imported: number; errors: string[] }>('/api/import/watch/scan')
      setMessage(t('cov_watch_scan_done', { imported: r.imported, scanned: r.scanned }) +
        (r.errors?.length ? ` ${r.errors.join(' · ')}` : ''))
      await load()
    } catch (e) {
      setMessage(e instanceof Error ? e.message : t('cov_watch_scan_error'))
    } finally {
      setWatchBusy(false)
    }
  }

  const toggle = (guid: string) => setSelected(prev => {
    const next = new Set(prev)
    next.has(guid) ? next.delete(guid) : next.add(guid)
    return next
  })

  const prioritise = async () => {
    if (!selected.size) return
    setBusy(true)
    try {
      await api.post('/api/scan/priority', { plex_guids: [...selected].slice(0, 500), priority: true })
      setMessage(t('cov_prioritised', { count: selected.size }))
      setSelected(new Set())
    } finally {
      setBusy(false)
    }
  }

  const resolve = async () => {
    if (!selected.size) return
    setBusy(true)
    setMessage('')
    try {
      const r = await api.post<{ results: ResolveResult[] }>('/api/coverage/resolve', {
        plex_guids: [...selected].slice(0, 50),
        sources: ['videoskip', 'skipdb', 'scan'],
      })
      const imported = r.results.reduce((sum, row) => sum + row.imported, 0)
      setMessage(t('cov_resolved', { count: r.results.length, imported }))
      setSelected(new Set())
      await load()
    } catch (e) {
      setMessage(e instanceof Error ? e.message : t('cov_resolve_failed'))
    } finally {
      setBusy(false)
    }
  }

  const cards = [
    [t('cov_card_local'), counts?.local ?? 0, 'text-green-400'],
    [t('cov_card_imported'), counts?.imported ?? 0, 'text-blue-400'],
    [t('cov_card_available'), counts?.available ?? 0, 'text-amber-300'],
    [t('cov_card_missing'), counts?.missing ?? 0, 'text-red-300'],
  ] as const

  return (
    <div className="space-y-6">
      <div>
        <p className="text-[11px] uppercase tracking-[0.22em] text-hayaa-gold/80">{t('cov_eyebrow')}</p>
        <h1 className="mt-1 flex items-center gap-2 text-3xl font-semibold tracking-tight text-white">
          <ShieldQuestion size={26} className="text-hayaa-gold" /> {t('cov_title')}
        </h1>
        <p className="mt-1 text-sm text-muted">{t('cov_subtitle')}</p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {cards.map(([label, value, tone]) => (
          <div key={label} className="rounded-xl border border-hayaa-border bg-hayaa-card/80 px-4 py-3">
            <p className="text-xs text-muted">{label}</p>
            <p className={`mt-1 text-2xl font-semibold ${tone}`}>{value}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select value={state} onChange={e => setState(e.target.value)}
          className="rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-2 text-sm text-gray-200">
          {STATES.map(s => <option key={s || 'all'} value={s}>{s || t('cov_all_states')}</option>)}
        </select>
        <div className="flex items-center gap-2 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-2">
          <Search size={14} className="text-muted" />
          <input value={query} onChange={e => setQuery(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') load() }}
            placeholder={t('cov_search_placeholder')} className="w-48 bg-transparent text-sm text-gray-200 outline-none" />
        </div>
        <button onClick={load} className="btn-outline">{t('common_refresh')}</button>
        <button onClick={prioritise} disabled={busy || !selected.size} className="btn-outline">{t('cov_prioritise')}</button>
        <button onClick={resolve} disabled={busy || !selected.size} className="btn-primary">
          {busy ? <RefreshCw size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
          {t('cov_resolve', { count: selected.size })}
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-hayaa-border bg-hayaa-card/60 px-3 py-2.5">
        <label className="text-xs text-muted">{t('cov_watch_title')}</label>
        <input
          value={watchDir}
          onChange={e => setWatchDir(e.target.value)}
          placeholder="/data/import"
          className="min-w-0 flex-1 rounded-lg border border-hayaa-border bg-hayaa-darker px-3 py-1.5 text-sm text-gray-100 placeholder-muted"
        />
        <button onClick={saveWatch} disabled={watchBusy} className="btn-outline text-xs">{t('common_save')}</button>
        <button onClick={scanWatch} disabled={watchBusy || !watchDir.trim()} className="btn-outline text-xs">
          {watchBusy ? t('cov_scanning') : t('cov_scan_now')}
        </button>
        <span className="text-xs text-muted">
          {t('cov_watch_counts', { imported: watch?.counts.done ?? 0, errors: watch?.counts.error ?? 0 })}
        </span>
      </div>
      <p className="-mt-2 text-[11px] text-muted">
        {t('cov_watch_hint_before')}<code>/data/import</code>{t('cov_watch_hint_after')}
      </p>

      {message && <p className="text-sm text-muted">{message}</p>}

      <div className="overflow-hidden rounded-xl border border-hayaa-border bg-hayaa-card/60">
        <table className="w-full text-sm">
          <thead className="bg-hayaa-dark text-xs uppercase tracking-wide text-muted">
            <tr>
              <th className="w-10 px-3 py-2" />
              <th className="px-3 py-2 text-start">{t('cov_col_title')}</th>
              <th className="px-3 py-2 text-start">{t('cov_col_state')}</th>
              <th className="px-3 py-2 text-start">{t('cov_col_local')}</th>
              <th className="px-3 py-2 text-start">{t('cov_col_videoskip')}</th>
              <th className="px-3 py-2 text-start">{t('cov_col_skipdb')}</th>
            </tr>
          </thead>
          <tbody>
            {titles.map(row => (
              <tr key={row.plex_guid} className="border-t border-hayaa-border/60">
                <td className="px-3 py-2">
                  <input type="checkbox" checked={selected.has(row.plex_guid)}
                    onChange={() => toggle(row.plex_guid)} className="accent-hayaa-gold" />
                </td>
                <td className="px-3 py-2 text-gray-100">
                  {row.title}{row.year ? ` (${row.year})` : ''}
                  <span className="ms-2 text-xs text-muted">{row.library_title}</span>
                </td>
                <td className="px-3 py-2 capitalize text-gray-300">{row.coverage_state}</td>
                <td className="px-3 py-2 text-gray-300">{row.local_segments}</td>
                <td className="px-3 py-2 text-gray-300">{row.videoskip_status || '—'}</td>
                <td className="px-3 py-2 text-gray-300">{row.skipdb_matches}</td>
              </tr>
            ))}
            {!titles.length && (
              <tr><td colSpan={6} className="px-3 py-8 text-center text-muted">{t('cov_no_titles')}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
