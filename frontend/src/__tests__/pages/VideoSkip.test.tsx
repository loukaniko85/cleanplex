import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import VideoSkip from '../../pages/VideoSkip'
import { en } from '../../i18n/en'

// Mock the api module so the page never makes real HTTP calls.
vi.mock('../../api/client', () => ({
  api: { get: vi.fn(), post: vi.fn() },
}))

import { api } from '../../api/client'
const mockApi = api as {
  get: ReturnType<typeof vi.fn>
  post: ReturnType<typeof vi.fn>
}

const emptyCoverage = {
  total: 0, with_segments: 0, with_videoskip: 0,
  without_segments: 0, without_videoskip: 0, libraries: [],
}
const emptyQueue = {
  auto_fetch: false, paused: false, queued: 0, running: 0, done: 0, no_match: 0,
  failed: 0, skipped: 0, total: 0, daily_used: 0, daily_limit: 0, current: null, recent: [],
}
const emptyMirror = {
  videos: 0, skips: 0, last_refresh: '', error: '',
  skipdb_count: 0, skipdb_last_refresh: '', skipdb_error: '',
}
const idleCheck = {
  running: false, done: 0, total: 0, imported: 0,
  matched: 0, no_match: 0, failed: 0, current: '', last_error: '',
}

beforeEach(() => {
  mockApi.get.mockImplementation((path: string) => {
    if (path.startsWith('/api/videoskip/coverage')) return Promise.resolve(emptyCoverage)
    if (path.startsWith('/api/videoskip/queue')) return Promise.resolve(emptyQueue)
    if (path.startsWith('/api/videoskip/mirror')) return Promise.resolve(emptyMirror)
    if (path.startsWith('/api/jumpscares/library/check')) return Promise.resolve(idleCheck)
    if (path.startsWith('/api/jumpscares/library')) return Promise.resolve({ films: [] })
    return Promise.resolve({})
  })
  mockApi.post.mockResolvedValue({ ok: true })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('VideoSkip page', () => {
  it('renders its heading and the queue and library empty states', async () => {
    render(<VideoSkip />)

    expect(await screen.findByRole('heading', { name: en.vs_title })).toBeInTheDocument()
    expect(screen.getByText(en.vs_queue_title)).toBeInTheDocument()
    expect(await screen.findByText(en.vs_recent_empty)).toBeInTheDocument()
    expect(await screen.findByText(en.vs_no_libraries)).toBeInTheDocument()
    expect(await screen.findByText(en.vs_js_none)).toBeInTheDocument()
  })

  it('shows the coverage counters from the API', async () => {
    mockApi.get.mockImplementation((path: string) => {
      if (path.startsWith('/api/videoskip/coverage')) {
        return Promise.resolve({ ...emptyCoverage, total: 42, with_segments: 30 })
      }
      if (path.startsWith('/api/videoskip/queue')) return Promise.resolve(emptyQueue)
      if (path.startsWith('/api/videoskip/mirror')) return Promise.resolve(emptyMirror)
      if (path.startsWith('/api/jumpscares/library/check')) return Promise.resolve(idleCheck)
      return Promise.resolve({ films: [] })
    })
    render(<VideoSkip />)

    expect(await screen.findByText('42')).toBeInTheDocument()
    expect(screen.getByText('30')).toBeInTheDocument()
    expect(screen.getAllByText(en.vs_card_titles).length).toBeGreaterThan(0)
    expect(screen.getAllByText(en.vs_card_with_segments).length).toBeGreaterThan(0)
  })
})
