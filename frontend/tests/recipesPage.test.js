import React from 'react'
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { click, flushMicrotasks, renderReact } from './helpers/renderReact'

describe('RecipesPage', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.doUnmock('../src/api.js')
    vi.resetModules()
  })

  it('uses the returned version when saving after attaching an image', async () => {
    const recipe = {
      id: 7,
      version: 1,
      visibility: 'family',
      title: 'Family soup',
      ingredients: 'Water',
      recipe: 'Boil',
      shopping_list: '',
      servings: 4,
      categories: ['Dinner'],
      updated_at: '2026-12-07T10:00:00Z',
      kbju_calculated: true,
    }
    const api = {
      getRecipeCategories: vi.fn().mockResolvedValue([]),
      getCookingMethods: vi.fn().mockResolvedValue([]),
      listRecipes: vi.fn().mockResolvedValue([recipe]),
      searchRecipeImages: vi.fn().mockResolvedValue([
        { url: 'https://images.example/soup.jpg', thumbnail: 'https://images.example/soup-small.jpg' },
      ]),
      setImageFromUrl: vi.fn().mockResolvedValue({
        ...recipe,
        version: 2,
        image_path: '/api/recipes/7/assets/image',
      }),
      getRecipeAsset: vi.fn().mockResolvedValue(new Blob()),
      updateRecipe: vi.fn().mockResolvedValue({ ...recipe, version: 3 }),
    }

    vi.resetModules()
    vi.doMock('../src/api.js', () => ({ api }))
    const { RecipesPage } = await import('../src/pages/RecipesPage.jsx')
    const rendered = await renderReact(React.createElement(RecipesPage, { active: true, toast: vi.fn() }))
    await flushMicrotasks()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300)
    })
    await flushMicrotasks()

    await click(document.querySelector('.recipe-card'))
    await click(Array.from(document.querySelectorAll('button')).find((button) => button.textContent.includes('Изменить')))
    await click(Array.from(document.querySelectorAll('button')).find((button) => button.textContent.includes('Найти фото')))
    await flushMicrotasks()
    await click(document.querySelector('.image-search-thumb'))
    await flushMicrotasks()
    await click(Array.from(document.querySelectorAll('button')).find((button) => button.textContent.trim() === 'Обновить'))

    expect(api.setImageFromUrl).toHaveBeenCalledWith('7', 'https://images.example/soup.jpg', 1)
    expect(api.updateRecipe.mock.calls[0][2]).toBe(2)

    await act(async () => rendered.root.unmount())
  })
})
