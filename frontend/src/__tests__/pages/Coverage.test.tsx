import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import Coverage from '../../pages/Coverage'
import { en } from '../../i18n/en'

// Mock the api module so the page never makes real HTTP calls.
vi.mock('../../api/client', () => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}))

import { api } from '../../api/client'
const mockApi = api as {
  get: ReturnType<typeof vi.fn>
  post: ReturnType<typeof vi.fn>
  put: ReturnType<typeof vi.fn>
}

const emptyCounts = { local: 0, imported: 0, available: 0, missing: 0, total: 0 }
const idleWatch = { directory: '', counts: { done: 0, error: 0, skipped: 0, total: 0 } }

beforeEach(() => {
  mockApi.get.mockImplementation((path: string) => {
    if (path.startsWith('/api/coverage/counts')) return Promise.resolve(emptyCounts)
    if (path.startsWith('/api/coverage/titles')) return Promise.resolve({ titles: [] })
    if (path.startsWith('/api/import/watch/status')) return Promise.resolve(idleWatch)
    return Promise.resolve({})
  })
  mockApi.post.mockResolvedValue({ ok: true })
  mockApi.put.mockResolvedValue({ ok: true })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Coverage page', () => {
  it('renders its heading and the empty title list', async () => {
    render(<Coverage />)

    expect(await screen.findByRole('heading', { name: en.cov_title })).toBeInTheDocument()
    expect(screen.getByText(en.cov_subtitle)).toBeInTheDocument()
    expect(await screen.findByText(en.cov_no_titles)).toBeInTheDocument()
    expect(screen.getByText(en.cov_card_local)).toBeInTheDocument()
  })

  it('shows the watched-folder counts and the title table headers', async () => {
    mockApi.get.mockImplementation((path: string) => {
      if (path.startsWith('/api/coverage/counts')) return Promise.resolve({ ...emptyCounts, local: 7 })
      if (path.startsWith('/api/coverage/titles')) {
        return Promise.resolve({
          titles: [{
            plex_guid: 'g1', title: 'Some Movie', year: 1999, media_type: 'movie',
            library_title: 'Movies', local_segments: 2, videoskip_status: null,
            skipdb_matches: 0, jumpscare_available: 0, coverage_state: 'local',
          }],
        })
      }
      if (path.startsWith('/api/import/watch/status')) {
        return Promise.resolve({ directory: '/data/import', counts: { done: 3, error: 1, skipped: 0, total: 4 } })
      }
      return Promise.resolve({})
    })
    render(<Coverage />)

    expect(await screen.findByText(/Some Movie/)).toBeInTheDocument()
    expect(screen.getByText(en.cov_watch_counts.replace('{imported}', '3').replace('{errors}', '1'))).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: en.cov_col_skipdb })).toBeInTheDocument()
  })
})
