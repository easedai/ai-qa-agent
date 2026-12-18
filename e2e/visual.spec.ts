import { test, expect } from './fixtures';

/**
 * Visual regression for our own app. Excluded from @smoke on purpose:
 * baselines are per-project and environment-sensitive (fonts/OS).
 * First run creates baselines (review before committing):
 *   npx playwright test --grep @visual --update-snapshots
 * Toggle: FEATURE_VISUAL_REGRESSION. Standards: docs/TESTING_STANDARDS.md
 */
test.describe('Visual regression @visual @regression', () => {
  test('home page matches baseline @visual', async ({ agentPage, page }) => {
    await agentPage.expectLoaded();
    await expect(page).toHaveScreenshot('home.png', {
      fullPage: true,
      mask: [agentPage.summary, agentPage.results, agentPage.featuresPanel],
      maxDiffPixelRatio: 0.01,
      animations: 'disabled',
    });
  });
});
