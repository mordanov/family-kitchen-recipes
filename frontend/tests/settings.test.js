import React from 'react'
import { expect, it, vi } from 'vitest'

import { flushMicrotasks, renderReact } from './helpers/renderReact'

it('loads recipe directories without warehouse settings', async () => {
  vi.resetModules()
  vi.doMock('../src/api.js', () => ({
    api: {
      getRecipeCategories: vi.fn().mockResolvedValue([{ id: 1, name: 'Супы' }]),
      getCookingMethods: vi.fn().mockResolvedValue([{ id: 1, name: 'Варка' }]),
    },
  }))
  const { SettingsPage } = await import('../src/pages/SettingsPage.jsx')
  await renderReact(React.createElement(SettingsPage, {
    active: true,
    toast: vi.fn(),
    quickConfirmDisabled: false,
    setQuickConfirmDisabled: vi.fn(),
  }))
  await flushMicrotasks()

  expect(document.body.textContent).toContain('Категории блюд')
  expect(document.body.textContent).toContain('Способы приготовления')
  expect(document.body.textContent).not.toContain('Синонимы продуктов')
})
