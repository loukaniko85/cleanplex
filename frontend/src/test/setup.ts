import '@testing-library/jest-dom'

import { afterEach } from 'vitest'
import { FakeEventSource } from './fakeEventSource'
// jsdom has no EventSource; the live-update layer (src/api/events.ts) uses this one.
;(globalThis as any).EventSource = FakeEventSource

// Streams opened by one test must not receive live events pushed by the next one.
afterEach(() => {
  FakeEventSource.instances.length = 0
})
