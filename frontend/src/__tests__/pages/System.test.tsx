import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import System from '../../pages/System'
import { api } from '../../api/client'

vi.mock('../../api/client', () => ({
  api: { get: vi.fn(), post: vi.fn() },
}))

const mockApi = api as {
  get: ReturnType<typeof vi.fn>
  post: ReturnType<typeof vi.fn>
}

function status(overrides: Record<string, unknown> = {}) {
  return {
    data_dir: '/data',
    uptime_s: 3600,
    disk: { total: 1000, used: 200, free: 800 },
    memory: { total: 1000, used: 300, available: 700 },
    load: [0.1, 0.2, 0.3],
    cpu_count: 8,
    inference: {
      active_provider: 'cuda',
      providers: ['CUDAExecutionProvider', 'CPUExecutionProvider'],
      available_providers: ['CUDAExecutionProvider', 'CPUExecutionProvider'],
      cuda_available: true,
    },
    ffmpeg: { hwaccels: ['cuda'] },
    queue: { queued: 2, scanning: 0 },
    scans: { recent_failures: [] },
    cache: {
      models: { files: 1, bytes: 100, clearable: false },
      thumbnails: { files: 2, bytes: 200, clearable: true },
      feedback: { files: 0, bytes: 0, clearable: false },
    },
    ...overrides,
  }
}

beforeEach(() => {
  mockApi.get.mockResolvedValue(status())
  mockApi.post.mockResolvedValue(status().cache)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('System page', () => {
  it('shows the active provider and hardware decoders', async () => {
    render(<System />)
    expect(await screen.findByText('CUDA')).toBeInTheDocument()
    expect(screen.getByText('cuda')).toBeInTheDocument()
  })

  it('resets scans only after a second confirmation', async () => {
    render(<System />)
    fireEvent.click(await screen.findByRole('button', { name: /Reset scans/ }))
    expect(mockApi.post).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: /Confirm reset/ }))

    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith('/api/system/reset/scans', { confirm: true }),
    )
  })

  it('deletes downloaded models after confirmation', async () => {
    render(<System />)
    fireEvent.click(await screen.findByRole('button', { name: /Delete models/ }))
    fireEvent.click(screen.getByRole('button', { name: /Confirm delete/ }))

    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith('/api/system/reset/models', { confirm: true }),
    )
  })

  it('blocks both maintenance actions while a scan is running', async () => {
    mockApi.get.mockResolvedValue(status({ queue: { queued: 0, scanning: 1 } }))
    render(<System />)

    expect(await screen.findByRole('button', { name: /Reset scans/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Delete models/ })).toBeDisabled()
  })
})
