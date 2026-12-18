import AxeBuilder from '@axe-core/playwright';
import { test, expect } from './fixtures';

/**
 * Accessibility checks for our own app (WCAG 2.1 AA via axe-core).
 * Run: npx playwright test --grep @a11y
 * Toggle: FEATURE_ACCESSIBILITY. Standards: docs/TESTING_STANDARDS.md
 */
test.describe('Accessibility @a11y @regression', () => {
  test('home page has no WCAG 2.1 AA violations @a11y', async ({ agentPage, page }) => {
    await agentPage.expectLoaded();
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
      .analyze();
    expect(results.violations).toEqual([]);
  });
});
