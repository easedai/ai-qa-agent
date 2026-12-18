import { test, expect } from './fixtures';
import { expectedFeatures } from './data/test-data';

/**
 * Tags: slice the suite with --grep, e.g.
 *   npx playwright test --grep @smoke
 *   npx playwright test --grep @regression --grep-invert @agent
 * Standards: docs/TESTING_STANDARDS.md (POM, data independence,
 * no hard-coding, environment-driven config).
 */
test.describe('AI QA Agent', () => {
  test('home page loads with generator and agent actions @smoke @ui', async ({ agentPage }) => {
    await agentPage.expectLoaded();
  });

  test('generates test cases from the sample requirement @smoke @regression @functional', async ({ agentPage }) => {
    await agentPage.generateFromSample();
    await expect(agentPage.results).toContainText('TC-001');
  });

  test('runs the QA agent and shows its trace @regression @agent', async ({ agentPage }) => {
    await agentPage.runAgentFromSample();
    await expect(agentPage.agentPanel).toContainText('coverage review');
    await expect(agentPage.agentPanel).toContainText('test code review');
  });

  test('feature toggles are listed with integration states @regression @ui', async ({ agentPage }) => {
    await agentPage.openSettings();
    for (const feature of expectedFeatures) {
      await expect(agentPage.featureToggle(feature)).toBeVisible();
    }
  });
});

test.describe('Feature toggle wiring (ADR-0020)', () => {
  // Toggle state is shared server state: run these serially.
  test.describe.configure({ mode: 'serial' });
  test('enabling Jira shows its source card, disabling hides it @regression @ui', async ({ agentPage, page }) => {
    await agentPage.resetToggles();
    await page.reload();
    // Jira off by default: no card, hint instead.
    await expect(agentPage.sourceCard('jira')).toBeHidden();
    await expect(page.getByTestId('source-none-hint')).toBeVisible();
    await expect(page.getByTestId('push-testrail')).toBeHidden();

    await agentPage.openSettings();
    await agentPage.toggleFeature('jira');
    await agentPage.openGenerate();
    await expect(agentPage.sourceCard('jira')).toBeVisible();
    await expect(page.getByTestId('source-none-hint')).toBeHidden();

    await agentPage.openSettings();
    await agentPage.toggleFeature('jira');
    await agentPage.openGenerate();
    await expect(agentPage.sourceCard('jira')).toBeHidden();
    await agentPage.resetToggles();
  });

  test('disabling OpenAPI hides its nav item, reset restores it @regression @ui', async ({ agentPage, page, isMobile }) => {
    // Mobile side nav is a collapsed drawer; nav-item visibility is
    // asserted on desktop (toggle behaviour itself is covered above).
    test.skip(isMobile, 'nav drawer collapsed on mobile');
    await agentPage.resetToggles();
    await page.reload();
    await agentPage.expandNav();
    await expect(agentPage.navItem('OpenAPI')).toBeVisible();
    await agentPage.openSettings();
    await agentPage.toggleFeature('openapi');
    await expect(agentPage.navItem('OpenAPI')).toBeHidden();
    await page.getByTestId('features-reset').click();
    await expect(agentPage.navItem('OpenAPI')).toBeVisible();
    await agentPage.resetToggles();
  });
});
