import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { PracticeTask } from './PracticeTask'

it.each([
  ['backend', /service demo/, /presenter returns/, /workable alternative/],
  ['data', /latest report/, /monthly forecast/, /its deadline/],
  ['ml', /visiting group/, /Who is attending/, /adapt the demo/],
] as const)('reveals a separate %s exercise and self-check on request', async (role, prompt, answer, check) => {
  render(<PracticeTask role={role} />)
  expect(screen.getByText(prompt)).not.toBeVisible()
  await userEvent.click(screen.getByText(/optional, unscored/))
  expect(screen.getByRole('textbox', { name: prompt })).toHaveAccessibleDescription(/stays on this page/)
  expect(screen.getByText(answer)).not.toBeVisible()
  expect(screen.getByText(check)).not.toBeVisible()
  await userEvent.click(screen.getByText(/Sample answer/))
  expect(screen.getByText(answer)).toBeVisible()
  expect(screen.getByText(check)).toBeVisible()
})

it('keeps the practice draft on the page and discards it on departure', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  const store = vi.spyOn(Storage.prototype, 'setItem')
  const page = render(<PracticeTask role="data" />)
  await userEvent.click(screen.getByText(/optional, unscored/))
  const draft = screen.getByRole('textbox')
  await userEvent.type(draft, 'My practice draft')
  await userEvent.click(screen.getByText(/Sample answer/))
  expect(draft).toHaveValue('My practice draft')
  expect(draft).not.toHaveAttribute('name')
  page.unmount()
  render(<PracticeTask role="data" />)
  await userEvent.click(screen.getByText(/optional, unscored/))
  expect(screen.getByRole('textbox')).toHaveValue('')
  expect(fetch).not.toHaveBeenCalled()
  expect(store).not.toHaveBeenCalled()
})
