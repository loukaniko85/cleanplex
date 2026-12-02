import { describe, it, expect } from 'vitest'
import { en } from '../../i18n/en'

describe('user-facing branding', () => {
  it('has no Hayaa wording in English values', () => {
    for (const value of Object.values(en)) {
      expect(String(value)).not.toMatch(/hayaa|حياء/i)
    }
  })

  it('uses the pinned brand copy', () => {
    expect(en.brand_name).toBe('Cleanplex')
    expect(en.brand_formerly).toBe('for Plex')
    expect(en.about_meaning_title).toBe('What "Cleanplex" means')
    expect(en.about_disclaimer).toBe('Cleanplex is an independent project. It works with Plex but is not made or endorsed by Plex.')
    expect(en.enf_frontdoor_inactive).toBe('Front door not installed: only clients Cleanplex can control are filtered.')
    expect(en.settings_sec_hayaa_sync).toBe('Community Sync')
  })

})
