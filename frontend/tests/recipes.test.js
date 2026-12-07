import React from 'react'
import { describe, expect, it } from 'vitest'

import { renderReact } from './helpers/renderReact'
import { RecipeCard } from '../src/pages/recipes/RecipeCard'
import { RecipeDetailModal } from '../src/pages/recipes/RecipeDetailModal'
import { RecipeFormModal } from '../src/pages/recipes/RecipeFormModal'
import { buildRecipeFormData, createEmptyRecipeForm } from '../src/pages/recipes/recipeForm'

describe('Recipes React modules', () => {
  it('renders preferred and disliked family feedback chips using member names', async () => {
    await renderReact(React.createElement(RecipeCard, {
      recipe: {
        id: 10,
        title: 'Блины',
        categories: ['напитки'],
        ingredients: 'Мука',
        shopping_list: 'Мука',
        cooking_method: 'boiling',
        servings: 2,
        cooking_time_minutes: 15,
        active_cooking_time_minutes: 5,
        freezer_friendly: true,
        additional_material_path: '/documents/blini.pdf',
        kbju_calculated: true,
        calories: 120,
        proteins: 5,
        fats: 4,
        carbs: 15,
        member_feedback: [
          { member_id: 1, member_name: 'Алиса', member_color: '#4ECDC4', status: 'preferred' },
          { member_id: 2, member_name: 'Борис', member_color: '#FF6B35', status: 'disliked' },
        ],
      },
      onOpen: () => {},
    }))

    expect(document.body.textContent).toContain('Алиса')
    expect(document.body.textContent).toContain('Борис')
    expect(document.body.textContent).toContain('❤️')
    expect(document.body.textContent).toContain('💔')
    expect(document.body.textContent).toContain('напитки')
    expect(document.body.textContent).toContain('15 мин')
    expect(document.body.textContent).toContain('5 мин активно')
    expect(document.body.textContent).toContain('Для морозилки')
    expect(document.body.textContent).toContain('PDF')
  })

  it('saves active cooking time and freezer flag in recipe form data', () => {
    const submitted = buildRecipeFormData({
      id: '',
      title: 'Пельмени',
      cooking_method: '1',
      servings: 4,
      active_cooking_time_minutes: '20',
      cooking_time_minutes: '45',
      ingredients: 'Тесто\nФарш',
      recipe: '',
      shopping_list: 'Тесто\nФарш',
      extra_info: '',
      freezer_friendly: true,
      categories: ['1'],
      imageFile: null,
      materialFile: null,
      imagePreview: '',
      additionalMaterialName: '',
    })

    expect(submitted.get('active_cooking_time_minutes')).toBe('20')
    expect(submitted.get('cooking_time_minutes')).toBe('45')
    expect(submitted.get('freezer_friendly')).toBe('true')
    expect(submitted.getAll('categories')).toEqual(['1'])
    expect(submitted.has('visibility')).toBe(false)
  })

  it('creates a clean default recipe form using the first method and category', () => {
    const form = createEmptyRecipeForm(
      [{ id: 7, emoji: '🫕', name: 'Варка' }],
      [{ id: 4, name: 'закуска' }],
    )

    expect(form.title).toBe('')
    expect(form.cooking_method).toBe('7')
    expect(form.categories).toEqual(['4'])
    expect(form.freezer_friendly).toBe(false)
    expect(form.imagePreview).toBe('')
  })

  it('shows recipe detail data and material actions in the detail modal', async () => {
    await renderReact(React.createElement(RecipeDetailModal, {
      recipe: {
        id: 3,
        title: 'Лазанья',
        categories: ['мясо', 'гарнир'],
        ingredients: 'Листы\nФарш',
        recipe: 'Собрать слои',
        shopping_list: 'Листы\nФарш',
        cooking_method: { id: 1, name: 'Варка', emoji: '🫕' },
        servings: 6,
        cooking_time_minutes: 60,
        active_cooking_time_minutes: 25,
        freezer_friendly: true,
        extra_info: 'Пробный рецепт',
        image_path: '/uploads/lasagna.png',
        kbju_calculated: true,
        calories: 360,
        proteins: 20,
        fats: 12,
        carbs: 33,
        updated_at: '2026-03-15T12:00:00Z',
        additional_material_path: '/documents/lasagna.pdf',
        additional_material_original_name: 'lasagna.pdf',
        member_feedback: [],
      },
      onClose: () => {},
      onEdit: () => {},
      onDelete: () => {},
      onRecalc: () => {},
      onDownloadMaterial: () => {},
      onRemoveMaterial: () => {},
    }))

    expect(document.body.textContent).toContain('Лазанья')
    expect(document.body.textContent).toContain('Подходит для морозильной камеры')
    expect(document.body.textContent).toContain('lasagna.pdf')
    expect(document.body.textContent).toContain('Собрать слои')
    expect(document.body.textContent).toContain('Пробный рецепт')
    expect(document.body.textContent).toContain('Скачать PDF')
  })

  it('shows scoped visibility and owner labels without changing legacy shared recipes', async () => {
    await renderReact(React.createElement(RecipeCard, {
      recipe: {
        id: 21,
        title: 'Family pasta',
        visibility: 'family',
        owner_label: 'Алиса',
        categories: [],
        member_feedback: [],
      },
      onOpen: () => {},
    }))

    expect(document.body.textContent).toContain('Family')
    expect(document.body.textContent).toContain('Алиса')
  })

  it('hides edit and delete controls when the server denies owner capability', async () => {
    await renderReact(React.createElement(RecipeDetailModal, {
      recipe: {
        id: 22,
        title: 'Private soup',
        visibility: 'private',
        owner_label: 'Family member',
        can_edit: false,
        can_delete: false,
        categories: [],
        member_feedback: [],
      },
      onClose: () => {},
      onEdit: () => {},
      onDelete: () => {},
    }))

    expect(document.body.textContent).toContain('Private')
    expect(document.body.textContent).toContain('Family member')
    expect(document.body.textContent).not.toContain('Изменить')
    expect(document.querySelector('.btn-danger')).toBeNull()
  })

  it('offers visibility choice only when editing a scoped recipe', async () => {
    const form = createEmptyRecipeForm([], [])
    form.visibility = 'family'
    form.version = 3
    await renderReact(React.createElement(RecipeFormModal, {
      open: true,
      form,
      methods: [],
      categories: [],
      onClose: () => {},
      onSave: () => {},
      onChange: () => {},
      onImageChange: () => {},
      onDocumentChange: () => {},
      onAddCategory: () => {},
      onImageFromUrl: () => {},
    }))

    expect(document.querySelector('select[aria-label="Recipe visibility"]')).not.toBeNull()
    expect(document.querySelector('input[aria-label="Recipe categories"]')).not.toBeNull()
    expect(document.body.textContent).toContain('Family')
  })

  it('keeps scoped categories separate from the shared category directory', () => {
    const form = createEmptyRecipeForm([], [])
    form.visibility = 'private'
    form.scoped_categories = ['Soup']
    form.categories = []
    const data = buildRecipeFormData(form)

    expect(data.getAll('categories')).toEqual([])
    expect(data.get('scoped_categories')).toBe('["Soup"]')
    expect(data.get('visibility')).toBe('private')
    form.visibility = 'family'
    expect(buildRecipeFormData(form).get('visibility')).toBe('family')
  })
})

