import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { useT } from '../i18n'
import {
  Sparkles,
  RefreshCw,
  Plus,
  Pause,
  Play,
  RotateCcw,
  Trash2,
  Search,
  AlertTriangle,
  CheckCircle2,
  XCircle,
  Loader2,
} from 'lucide-react'

interface LibraryCoverage {
  library_id: string
  library_title: string
  total: number
  with_segments: number
  with_videoskip: number
  without_segments: number
  without_videoskip: number
}

interface Coverage {
  total: number
  with_segments: number
  with_videoskip: number
  without_segments: number
  without_videoskip: number
  libraries: LibraryCoverage[]
}

interface QueueRecent {
  title: string
  status: string
  skip_id: string
  imported: number
  last_error: string
  updated_at: string
}

interface QueueStatus {
  auto_fetch: boolean
  paused: boolean
  queued: number
  running: number
  done: number
  no_match: number
  failed: number
  skipped: number
  total: number
  daily_used: number
  daily_limit: number
  current: { plex_guid: string; title: string } | null
  recent: QueueRecent[]
}

interface SearchFile {
  skip_id: string
  author: string
  filters: string
  downloads: number
  recommended: boolean
}

interface MirrorStatus {
  videos: number
  skips: number
  last_refresh: string
  error: string
  skipdb_count: number
  skipdb_last_refresh: string
  skipdb_error: string
}

interface SearchResult {
  video_id: string
  title: string
  display_title: string
  year: number | null
  imdb_id: string
  skip_files: SearchFile[]
}

interface JsFilm {
  plex_guid: string
  title: string
  year: number | null
  tmdb_id: string
  matched_tmdb_id?: string
  matched?: number
  checked?: number
  cached: number
  segments: number
  library_title?: string
}

interface JsCheck {
  started?: boolean
  running: boolean
  done: number
  total: number
  imported: number
  matched: number
  no_match: number
  failed: number
  current: string
  last_error: string
}

const STATUS_STYLES: Record<string, string> = {
  done: 'text-green-400',
  imported: 'text-green-400',
  no_match: 'text-muted',
  failed: 'text-red-400',
  skipped: 'text-amber-400',
}

export default function VideoSkip() {
  const { t } = useT()
  const [coverage, setCoverage] = useState<Coverage | null>(null)
  const [queue, setQueue] = useState<QueueStatus | null>(null)
  const [mirror, setMirror] = useState<MirrorStatus | null>(null)
  const [mirrorLoading, setMirrorLoading] = useState(false)
  const [loading, setLoading] = useState(true)
  const [action, setAction] = useState('')
  const [message, setMessage] = useState<{ ok: boolean; message: string } | null>(null)
  const [query, setQuery] = useState('Oppenheimer')
  const [searching, setSearching] = useState(false)
  const [results, setResults] = useState<SearchResult[] | null>(null)
  const [searchError, setSearchError] = useState('')
  const [jsGuid, setJsGuid] = useState('')
  const [jsQuery, setJsQuery] = useState('')
  const [jsFilms, setJsFilms] = useState<JsFilm[]>([])
  const [jsFilm, setJsFilm] = useState<JsFilm | null>(null)
  const [jsResultsVisible, setJsResultsVisible] = useState(false)
  const [jsSearching, setJsSearching] = useState(false)
  const [jsLoading, setJsLoading] = useState(false)
  const [jsBulk, setJsBulk] = useState<{ done: number; total: number } | null>(null)
  const [jsCheck, setJsCheck] = useState<JsCheck | null>(null)
  const [jsResult, setJsResult] = useState<{ imported: number; scares: number; message?: string; title?: string } | null>(null)
  const [jsError, setJsError] = useState('')
  const [queuedError, setQueuedError] = useState(false)
  // Abort any in-flight search when a new one starts or the page unmounts so a
  // slow older response cannot overwrite a newer one's results.
  const searchAbort = useRef<AbortController | null>(null)
  const jsSearchAbort = useRef<AbortController | null>(null)

  const refresh = async () => {
    setLoading(true)
    try {
      const [c, q, m] = await Promise.all([
        api.get<Coverage>('/api/videoskip/coverage'),
        api.get<QueueStatus>('/api/videoskip/queue'),
        api.get<MirrorStatus>('/api/videoskip/mirror'),
      ])
      setCoverage(c)
      setQueue(q)
      setMirror(m)
    } catch {
      setMessage({ ok: false, message: t('vs_err_load') })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    refresh()
    // Queue depth changes while a sweep runs; polling keeps the page honest
    // without touching the Exchange (this is local DB state only).
    // AbortController is created per tick so stale responses from a previous
    // tick cannot overwrite state after a newer tick has already updated it.
    let controller = new AbortController()

    const tick = async () => {
      controller.abort()
      controller = new AbortController()
      try {
        setQueue(await api.get<QueueStatus>('/api/videoskip/queue', { signal: controller.signal }))
        setQueuedError(false)
      } catch (e) {
        // Ignore intentional aborts from the next tick / unmount; surface
        // everything else instead of swallowing it silently.
        if ((e as any)?.name !== 'AbortError') setQueuedError(true)
      }
    }

    tick()
    const id = setInterval(tick, 8000)
    return () => {
      clearInterval(id)
      controller.abort()
    }
  }, [])

  // Kill any in-flight search when the page unmounts.
  useEffect(() => () => {
    searchAbort.current?.abort()
    jsSearchAbort.current?.abort()
  }, [])

  const run = async (
    key: string,
    fn: () => Promise<{ ok: boolean; message: string }>,
  ) => {
    setAction(key)
    setMessage(null)
    try {
      setMessage(await fn())
      await refresh()
    } catch (e: any) {
      setMessage({ ok: false, message: e?.message ?? t('vs_err_action') })
    } finally {
      setAction('')
    }
  }

  const queueMissing = () =>
    run('queue', async () => {
      const r = await api.post<{ queued: number; candidates: number }>(
        '/api/videoskip/queue/enqueue',
        { limit: 50 },
      )
      return {
        ok: r.queued > 0,
        message: t('vs_queued', { queued: r.queued, candidates: r.candidates }),
      }
    })

  const togglePause = () =>
    run('pause', async () => {
      const pause = !queue?.paused
      await api.post(`/api/videoskip/queue/${pause ? 'pause' : 'resume'}`)
      return { ok: true, message: pause ? t('vs_queue_paused') : t('vs_queue_resumed') }
    })

  const retryFailed = () =>
    run('retry', async () => {
      const r = await api.post<{ queued: number }>('/api/videoskip/queue/retry-failed')
      return { ok: true, message: t('vs_requeued', { count: r.queued }) }
    })

  const clearQueue = () =>
    run('clear', async () => {
      const r = await api.post<{ deleted: number }>('/api/videoskip/queue/clear')
      return { ok: true, message: t('vs_cleared', { count: r.deleted }) }
    })

  const testExchange = () =>
    run('test', async () => {
      const r = await api.get<{
        ok: boolean
        results?: number
        latency_ms: number
        error?: string
      }>('/api/videoskip/health')
      return r.ok
        ? {
            ok: true,
            message: t('vs_exchange_ok', { count: r.results ?? 0, ms: r.latency_ms }),
          }
        : { ok: false, message: r.error || t('vs_exchange_unreachable') }
    })

  const search = async () => {
    if (!query.trim()) return
    // Abort any in-flight search before starting a new one; an older response
    // must never overwrite a newer one's results.
    searchAbort.current?.abort()
    searchAbort.current = new AbortController()
    const signal = searchAbort.current.signal
    setSearching(true)
    setSearchError('')
    setResults(null)
    try {
      const r = await api.get<{ results: SearchResult[] }>(
        `/api/videoskip/search?q=${encodeURIComponent(query)}`,
        { signal },
      )
      if (signal.aborted) return // superseded — do not touch state
      setResults(r.results)
    } catch (e: any) {
      // Aborted requests belong to a superseded transaction; the newer search
      // owns the UI state now.
      if ((e as any)?.name === 'AbortError' || signal.aborted) return
      setSearchError(e?.message ?? t('vs_search_failed'))
    } finally {
      // Only clear the spinner if this invocation is still the live one.
      if (!signal.aborted) setSearching(false)
    }
  }

  const fetchJumpscares = async (guid: string = jsGuid) => {
    const target = guid.trim()
    if (!target) return
    setJsLoading(true)
    setJsError('')
    setJsResult(null)
    try {
      const result = await api.post<{ imported: number; scares: number; message?: string; title?: string }>(
        `/api/jumpscares/title/${encodeURIComponent(target)}`,
      )
      setJsResult(result)
      // Update the row immediately; re-fetching replaces the source rows.
      setJsFilms(prev => prev.map(f =>
        f.plex_guid === target ? { ...f, cached: 1, segments: result.imported } : f,
      ))
    } catch (e) {
      setJsError(e instanceof Error ? e.message : t('vs_js_fetch_error'))
    } finally {
      setJsLoading(false)
    }
  }

  const selectJsFilm = (film: JsFilm) => {
    setJsFilm(film)
    setJsGuid(film.plex_guid)
    setJsResult(null)
    setJsError('')
    // Selecting a library match is the on-demand request; no second click.
    if (!film.cached && film.segments === 0) void fetchJumpscares(film.plex_guid)
  }

  const searchJsFilms = async (showResults = false) => {
    jsSearchAbort.current?.abort()
    const controller = new AbortController()
    jsSearchAbort.current = controller
    if (showResults) setJsResultsVisible(true)
    setJsSearching(true)
    setJsError('')
    try {
      const r = await api.get<{ films: JsFilm[] }>(
        `/api/jumpscares/library?q=${encodeURIComponent(jsQuery.trim())}`,
        { signal: controller.signal },
      )
      if (controller.signal.aborted) return
      setJsFilms(r.films)
      if (r.films.length === 1) {
        selectJsFilm(r.films[0])
      } else if (jsFilm && !r.films.some(f => f.plex_guid === jsFilm.plex_guid)) {
        setJsFilm(null)
        setJsGuid('')
      }
    } catch (e) {
      if (controller.signal.aborted || (e as { name?: string })?.name === 'AbortError') return
      setJsError(e instanceof Error ? e.message : t('vs_js_search_error'))
    } finally {
      if (!controller.signal.aborted) setJsSearching(false)
    }
  }

  const fetchMissing = async () => {
    const pending = jsFilms.filter(f => !f.cached && f.segments === 0)
    if (!pending.length) return
    setJsBulk({ done: 0, total: pending.length })
    try {
      for (let i = 0; i < pending.length; i++) {
        await fetchJumpscares(pending[i].plex_guid)
        setJsBulk({ done: i + 1, total: pending.length })
      }
    } finally {
      setJsBulk(null)
    }
  }

  const startCheck = async () => {
    setJsError('')
    try {
      setJsCheck(await api.post<JsCheck>('/api/jumpscares/library/check', { limit: 0 }))
    } catch (e) {
      setJsError(e instanceof Error ? e.message : t('vs_js_check_error'))
    }
  }

  useEffect(() => {
    void searchJsFilms()
    api.get<JsCheck>('/api/jumpscares/library/check').then(setJsCheck).catch(() => {})
  }, [])

  useEffect(() => {
    const q = jsQuery.trim()
    if (!q) {
      setJsResultsVisible(false)
      return
    }
    const timer = setTimeout(() => { void searchJsFilms(true) }, 250)
    return () => clearTimeout(timer)
  }, [jsQuery])

  useEffect(() => {
    if (!jsCheck?.running) return
    const id = setInterval(async () => {
      try {
        const next = await api.get<JsCheck>('/api/jumpscares/library/check')
        setJsCheck(next)
        if (!next.running) {
          clearInterval(id)
          void searchJsFilms()
        }
      } catch {
        // The next tick retries; the background job keeps running server-side.
      }
    }, 5000)
    return () => clearInterval(id)
  }, [jsCheck?.running])

  useEffect(() => {
    if (jsSearching || jsCheck?.running || !jsFilms.length) return
    // Opening the page starts the library sweep automatically when something
    // visible has not been checked yet. Negative matches count as checked.
    if (jsFilms.some(f => !f.cached && !f.matched && !f.checked && f.segments === 0)) {
      void startCheck()
    }
  }, [jsFilms, jsSearching, jsCheck?.running])

  const jsPending = jsFilms.filter(
    f => !f.cached && !f.matched && !f.checked && f.segments === 0,
  ).length

  const refreshMirror = async () => {
    setMirrorLoading(true)
    try {
      await api.post('/api/videoskip/mirror/refresh', {})
      await refresh()
    } finally {
      setMirrorLoading(false)
    }
  }

  const cards = [
    { label: t('vs_card_titles'), value: coverage?.total ?? 0, tone: 'text-white' },
    { label: t('vs_card_with_segments'), value: coverage?.with_segments ?? 0, tone: 'text-green-400' },
    { label: t('vs_card_from_videoskip'), value: coverage?.with_videoskip ?? 0, tone: 'text-blue-400' },
    { label: t('vs_card_no_videoskip'), value: coverage?.without_videoskip ?? 0, tone: 'text-amber-400' },
  ]

  return (
    <div className="space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[11px] uppercase tracking-[0.22em] text-hayaa-gold/80">
            {t('vs_eyebrow')}
          </p>
          <h1 className="mt-1 flex items-center gap-2 text-3xl font-semibold tracking-tight text-white">
            <Sparkles size={26} className="text-hayaa-gold" />
            {t('vs_title')}
          </h1>
          <p className="mt-1 text-sm text-muted">
            {t('vs_subtitle')}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={testExchange}
            disabled={!!action}
            className="flex items-center gap-2 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-2 text-xs text-gray-300 transition-colors hover:border-hayaa-gold/50 hover:text-white disabled:opacity-40"
          >
            {action === 'test' ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Sparkles size={14} />
            )}
            {t('vs_test_exchange')}
          </button>
          <button
            onClick={refresh}
            disabled={loading}
            className="flex items-center gap-2 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-2 text-xs text-gray-300 transition-colors hover:border-gray-500 hover:text-white disabled:opacity-40"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> {t('common_refresh')}
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-hayaa-border bg-hayaa-card/80 px-4 py-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-medium text-gray-200">{t('vs_mirror_title')}</p>
            <p className="mt-1 text-xs text-muted">
              {t('vs_mirror_counts', { videos: mirror?.videos ?? 0, skips: mirror?.skips ?? 0 })}
              {mirror?.last_refresh ? t('vs_mirror_updated', { time: mirror.last_refresh.slice(0, 16).replace('T', ' ') }) : ''}
              {t('vs_mirror_skipdb', { count: mirror?.skipdb_count ?? 0 })}
            </p>
            {(mirror?.error || mirror?.skipdb_error) && (
              <p className="mt-1 text-xs text-amber-400">{mirror?.error || mirror?.skipdb_error}</p>
            )}
          </div>
          <button
            onClick={refreshMirror}
            disabled={mirrorLoading}
            className="flex items-center gap-2 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-2 text-xs text-gray-300 transition-colors hover:border-hayaa-gold/50 hover:text-white disabled:opacity-40"
          >
            <RefreshCw size={14} className={mirrorLoading ? 'animate-spin' : ''} /> {t('vs_refresh_mirror')}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {cards.map(card => (
          <div
            key={card.label}
            className="rounded-xl border border-hayaa-border bg-hayaa-card/80 px-4 py-3"
          >
            <p className="text-[11px] uppercase tracking-wide text-muted">{card.label}</p>
            <p className={`mt-2 text-2xl font-semibold tabular-nums ${card.tone}`}>
              {loading ? '—' : card.value}
            </p>
          </div>
        ))}
      </div>

      {message && (
        <p
          className={`flex items-center gap-2 text-xs ${
            message.ok ? 'text-green-400' : 'text-red-400'
          }`}
        >
          {message.ok ? <CheckCircle2 size={13} /> : <XCircle size={13} />}
          {message.message}
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Queue */}
        <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-gray-200">{t('vs_queue_title')}</h2>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] ${
                queue?.paused
                  ? 'bg-amber-500/15 text-amber-400'
                  : queue?.auto_fetch
                    ? 'bg-green-500/15 text-green-400'
                    : 'bg-white/5 text-muted'
              }`}
            >
              {queue?.paused
                ? t('vs_queue_state_paused')
                : queue?.auto_fetch
                  ? t('vs_queue_state_auto')
                  : t('vs_queue_state_manual')}
            </span>
            <span className="ml-auto text-[11px] text-muted">
              {t('vs_daily_quota', { used: queue?.daily_used ?? 0, limit: queue?.daily_limit || '∞' })}
            </span>
          </div>

          <div className="mt-3 grid grid-cols-4 gap-2 text-center">
            {[
              [t('vs_stat_queued'), queue?.queued ?? 0, 'text-gray-200'],
              [t('vs_stat_running'), queue?.running ?? 0, 'text-blue-400'],
              [t('vs_stat_done'), queue?.done ?? 0, 'text-green-400'],
              [t('vs_stat_failed'), queue?.failed ?? 0, 'text-red-400'],
            ].map(([label, value, tone]) => (
              <div key={String(label)} className="rounded-lg bg-black/15 px-2 py-2">
                <p className={`text-lg font-semibold tabular-nums ${tone}`}>{value}</p>
                <p className="text-[10px] uppercase tracking-wide text-muted">{label}</p>
              </div>
            ))}
          </div>

          {queuedError && (
            <p className="mt-3 flex items-center gap-1.5 text-xs text-red-400">
              <AlertTriangle size={12} />
              {t('vs_queue_poll_error')}
            </p>
          )}

          {queue?.current && (
            <p className="mt-3 truncate text-xs text-hayaa-gold">
              {t('vs_now_playing', { title: queue.current.title })}
            </p>
          )}

          <div className="mt-3 flex flex-wrap gap-2">
            <button
              onClick={queueMissing}
              disabled={!!action || (coverage?.without_videoskip ?? 0) === 0}
              className="flex items-center gap-1.5 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-1.5 text-xs text-gray-300 transition-colors hover:border-hayaa-gold/50 hover:text-white disabled:opacity-40"
            >
              {action === 'queue' ? (
                <Loader2 size={13} className="animate-spin" />
              ) : (
                <Plus size={13} />
              )}
              {t('vs_queue_missing')}
            </button>
            <button
              onClick={togglePause}
              disabled={!!action}
              className="flex items-center gap-1.5 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-1.5 text-xs text-gray-300 transition-colors hover:border-hayaa-gold/50 hover:text-white disabled:opacity-40"
            >
              {queue?.paused ? <Play size={13} /> : <Pause size={13} />}
              {queue?.paused ? t('vs_resume') : t('vs_pause')}
            </button>
            <button
              onClick={retryFailed}
              disabled={!!action || (queue?.failed ?? 0) === 0}
              className="flex items-center gap-1.5 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-1.5 text-xs text-gray-300 transition-colors hover:border-hayaa-gold/50 hover:text-white disabled:opacity-40"
            >
              <RotateCcw size={13} /> {t('vs_retry_failed')}
            </button>
            <button
              onClick={clearQueue}
              disabled={!!action || (queue?.total ?? 0) === 0}
              className="flex items-center gap-1.5 rounded-lg border border-hayaa-border bg-hayaa-card px-3 py-1.5 text-xs text-gray-300 transition-colors hover:border-red-400/50 hover:text-red-300 disabled:opacity-40"
            >
              <Trash2 size={13} /> {t('vs_clear_finished')}
            </button>
          </div>

          <div className="mt-4 border-t border-hayaa-border/60 pt-3">
            <p className="mb-2 text-[11px] uppercase tracking-wide text-muted">
              {t('vs_recent_activity')}
            </p>
            {queue?.recent?.length ? (
              <div className="space-y-1.5">
                {queue.recent.slice(0, 5).map((row, index) => (
                  <div
                    key={`${row.title}-${index}`}
                    className="flex items-center gap-2 rounded-lg bg-black/15 px-2 py-1.5 text-[11px]"
                  >
                    <span
                      className={`w-16 flex-shrink-0 font-medium ${
                        STATUS_STYLES[row.status] ?? 'text-gray-400'
                      }`}
                    >
                      {row.status}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-gray-300">{row.title}</span>
                    {row.skip_id && (
                      <span className="text-muted">#{row.skip_id}</span>
                    )}
                    {row.imported > 0 && (
                      <span className="text-green-500">+{row.imported}</span>
                    )}
                    {row.last_error && (
                      <span title={row.last_error} className="text-red-400">
                        <AlertTriangle size={12} />
                      </span>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted">{t('vs_recent_empty')}</p>
            )}
          </div>
        </section>

        {/* Coverage by library */}
        <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
          <h2 className="text-sm font-semibold text-gray-200">{t('vs_by_library')}</h2>
          <p className="mt-1 text-xs text-muted">
            {t('vs_by_library_note')}
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-muted">
                <tr>
                  <th className="pb-2 text-left font-medium">{t('vs_col_library')}</th>
                  <th className="pb-2 text-right font-medium">{t('vs_col_titles')}</th>
                  <th className="pb-2 text-right font-medium">{t('vs_col_segments')}</th>
                  <th className="pb-2 text-right font-medium">{t('vs_col_videoskip')}</th>
                  <th className="pb-2 text-right font-medium">{t('vs_col_no_vs')}</th>
                </tr>
              </thead>
              <tbody>
                {coverage?.libraries.map(lib => (
                  <tr key={lib.library_id || lib.library_title} className="border-t border-hayaa-border/50">
                    <td className="py-2 pr-2 text-gray-200">{lib.library_title}</td>
                    <td className="px-1 py-2 text-right tabular-nums text-gray-400">{lib.total}</td>
                    <td className="px-1 py-2 text-right tabular-nums text-green-400">{lib.with_segments}</td>
                    <td className="px-1 py-2 text-right tabular-nums text-blue-400">{lib.with_videoskip}</td>
                    <td className="px-1 py-2 text-right tabular-nums text-amber-400">{lib.without_videoskip}</td>
                  </tr>
                ))}
                {!coverage?.libraries.length && (
                  <tr>
                    <td colSpan={5} className="py-4 text-center text-muted">
                      {t('vs_no_libraries')}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {/* Search */}
      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
        <h2 className="text-sm font-semibold text-gray-200">{t('vs_search_title')}</h2>
        <p className="mt-1 text-xs text-muted">
          {t('vs_search_note')}
        </p>
        <div className="mt-3 flex gap-2">
          <input
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && search()}
            placeholder={t('vs_search_placeholder')}
            className="min-w-0 flex-1 rounded-lg border border-hayaa-border bg-hayaa-darker px-3 py-2 text-sm text-gray-100 placeholder-gray-600 focus:border-hayaa-gold/60 focus:outline-none"
          />
          <button
            onClick={search}
            disabled={searching || !query.trim()}
            className="flex items-center gap-1.5 rounded-lg bg-hayaa-gold/15 px-3 py-2 text-xs text-hayaa-gold ring-1 ring-inset ring-hayaa-gold/30 transition-colors hover:bg-hayaa-gold/25 disabled:opacity-40"
          >
            {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            {t('common_search')}
          </button>
        </div>

        {searchError && <p className="mt-3 text-xs text-red-400">{searchError}</p>}

        {results && (
          <div className="mt-3 space-y-2">
            {results.length === 0 && (
              <p className="text-xs text-muted">{t('vs_no_results')}</p>
            )}
            {results.slice(0, 8).map(result => (
              <div
                key={result.video_id}
                className="rounded-lg border border-hayaa-border/70 bg-black/15 px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-gray-200">
                    {result.display_title}
                  </span>
                  {result.year && <span className="text-[11px] text-muted">{result.year}</span>}
                  {result.imdb_id && (
                    <span className="font-mono text-[10px] text-muted">{result.imdb_id}</span>
                  )}
                  <span className="ml-auto text-[11px] text-muted">
                    {t('vs_file_count', { count: result.skip_files.length })}
                  </span>
                </div>
                {result.skip_files.slice(0, 3).map(file => (
                  <p key={file.skip_id} className="mt-1 text-[11px] text-muted">
                    <span className="text-gray-400">{file.filters || t('vs_no_description')}</span>
                    {' '}· {t('vs_downloads', { count: file.downloads })}
                    {file.recommended && <span className="ml-1 text-hayaa-gold">{t('vs_recommended')}</span>}
                  </p>
                ))}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-hayaa-border bg-hayaa-card/80 p-4">
        <h2 className="text-sm font-semibold text-gray-200">{t('vs_js_title')}</h2>
        <p className="mt-1 text-xs text-muted">
          {t('vs_js_note')}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <input
            value={jsQuery}
            onChange={e => {
              setJsQuery(e.target.value)
              if (!e.target.value.trim()) setJsResultsVisible(false)
            }}
            onKeyDown={e => e.key === 'Enter' && searchJsFilms(true)}
            placeholder={t('vs_js_search_placeholder')}
            className="min-w-0 flex-1 rounded-lg border border-hayaa-border bg-hayaa-darker px-3 py-2 text-sm text-gray-100 placeholder-muted"
          />
          <button
            onClick={() => searchJsFilms(true)}
            disabled={jsSearching || !jsQuery.trim()}
            className="btn-outline text-xs"
          >
            {jsSearching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            {t('common_search')}
          </button>
          <button
            onClick={fetchMissing}
            disabled={!jsResultsVisible || jsSearching || jsLoading || !!jsBulk || jsPending === 0}
            className="btn-outline text-xs"
          >
            {jsBulk
              ? t('vs_fetching', { done: jsBulk.done, total: jsBulk.total })
              : t('vs_fetch_missing', { count: jsPending })}
          </button>
          <button
            onClick={startCheck}
            disabled={!!jsBulk || jsCheck?.running}
            className="btn-outline text-xs"
          >
            {jsCheck?.running
              ? t('vs_checking', { done: jsCheck.done, total: jsCheck.total })
              : t('vs_check_library')}
          </button>
        </div>
        {jsCheck && (jsCheck.running || jsCheck.done > 0) && (
          <p className="mt-2 text-xs text-muted" role="status">
            {jsCheck.running
              ? t('vs_check_running', { current: jsCheck.current || '…', done: jsCheck.done, total: jsCheck.total })
              : t('vs_check_checked', { done: jsCheck.done, total: jsCheck.total })}
            {t('vs_check_stats', { segments: jsCheck.imported, matched: jsCheck.matched, nomatch: jsCheck.no_match })}
            {jsCheck.failed ? t('vs_check_failed_suffix', { count: jsCheck.failed }) : ''}
          </p>
        )}
        {jsCheck?.last_error && <p className="mt-1 text-xs text-red-400">{jsCheck.last_error}</p>}
        <p className="mt-2 text-[11px] text-muted">
          {t('vs_check_note')}
        </p>
        {jsResultsVisible && jsFilms.length > 0 && (
          <div className="mt-2 max-h-48 divide-y divide-hayaa-border/60 overflow-y-auto rounded-lg border border-hayaa-border">
            {jsFilms.map(f => (
              <button
                key={f.plex_guid}
                onClick={() => selectJsFilm(f)}
                className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm ${jsFilm?.plex_guid === f.plex_guid ? 'bg-hayaa-gold/10 text-hayaa-gold' : 'text-gray-200 hover:bg-white/5'}`}
              >
                <span className="min-w-0 flex-1 truncate">{f.title}{f.year ? ` (${f.year})` : ''}</span>
                <span className="text-[11px] text-muted">
                  {jsLoading && jsFilm?.plex_guid === f.plex_guid
                    ? t('vs_js_row_fetching')
                    : f.segments
                      ? t('vs_js_row_scares', { count: f.segments })
                      : f.cached ? t('vs_js_row_no_scares')
                        : f.matched ? t('vs_js_row_matched')
                          : f.checked ? t('vs_js_row_no_match') : t('vs_js_row_unchecked')}
                </span>
              </button>
            ))}
          </div>
        )}
        {!jsSearching && jsFilms.length === 0 && (
          <p className="mt-2 text-xs text-muted">{t('vs_js_none')}</p>
        )}
        {jsFilm && (
          <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-hayaa-border bg-hayaa-darker px-3 py-2">
            <span className="min-w-0 flex-1 truncate text-xs text-gray-300">
              {jsFilm.title}{jsFilm.year ? ` (${jsFilm.year})` : ''}{t('vs_js_tmdb', { id: jsFilm.tmdb_id })}
            </span>
            <button
              onClick={() => fetchJumpscares(jsFilm.plex_guid)}
              disabled={jsLoading}
              className="flex items-center gap-1.5 rounded-lg bg-hayaa-gold/15 px-3 py-1.5 text-xs text-hayaa-gold ring-1 ring-inset ring-hayaa-gold/30 disabled:opacity-40"
            >
              {jsLoading ? <Loader2 size={14} className="animate-spin" /> : <AlertTriangle size={14} />}
              {jsLoading ? t('vs_js_fetching') : t('vs_js_fetch')}
            </button>
          </div>
        )}
        {jsError && <p className="mt-2 text-xs text-red-400">{jsError}</p>}
        {jsResult && (
          <p className="mt-2 text-xs text-green-400">
            {jsResult.imported > 0
              ? t('vs_js_imported', {
                  segments: jsResult.imported,
                  listed: jsResult.scares,
                  title: jsResult.title ? t('vs_js_imported_for', { title: jsResult.title }) : '',
                })
              : jsResult.message || t('vs_js_imported_none')}
          </p>
        )}
      </section>
    </div>
  )
}
