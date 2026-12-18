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

test.describe('Unsaved changes, editing and nav order', () => {
  test('profile is last in the nav, after settings @smoke @ui', async ({ agentPage }) => {
    const labels = await agentPage.navLabels();
    expect(labels.at(-1)).toBe('Profile');
    expect(labels.at(-2)).toBe('Settings');
  });

  test('dirty guard: generate, click Settings, dialog, Stay @smoke @ui', async ({ agentPage }) => {
    await agentPage.generateFromSample();
    await expect(agentPage.dirtyBadge).toBeVisible();
    await agentPage.clickNav('Settings');
    await expect(agentPage.unsavedDialog).toBeVisible();
    await agentPage.unsavedDialog.getByTestId('unsaved-stay').click();
    await expect(agentPage.unsavedDialog).toBeHidden();
    await expect(agentPage.generateButton).toBeVisible();
    await expect(agentPage.results).toContainText('TC-001');
    // Discarding from the dialog navigates and clears the cases.
    await agentPage.clickNav('Settings');
    await expect(agentPage.unsavedDialog).toBeVisible();
    await agentPage.unsavedDialog.getByTestId('unsaved-discard').click();
    await expect(agentPage.featuresPanel).toBeVisible();
    await agentPage.clickNav('Generate');
    await expect(agentPage.dirtyBadge).toBeHidden();
    await expect(agentPage.results).not.toContainText('TC-001');
  });

  test('edits a case inline and stays dirty until draft saved @regression @ui', async ({ agentPage, page }) => {
    // PATCH /api/cases/{id} edit fields may land with the backend;
    // mock it so this UI test is independent of that rollout.
    await page.route('**/api/cases/*', async (route) => {
      if (route.request().method() !== 'PATCH') return route.continue();
      const body = route.request().postDataJSON();
      await route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({ ...body, id: 'TC-001', db_id: 1,
          status: 'draft', version: 2 }),
      });
    });
    await agentPage.generateFromSample();
    const title = `Edited checkout case ${Date.now()}`;
    await agentPage.editFirstCaseTitle(title);
    await expect(agentPage.results).toContainText(title);
    await expect(agentPage.results).toContainText('v2');
    await expect(agentPage.dirtyBadge).toBeVisible();
  });

  test('generate more appends cases via enhance endpoint @regression @ui', async ({ agentPage, page }) => {
    await page.route('**/api/cases/enhance', async (route) => {
      const body = route.request().postDataJSON();
      expect(body.mode).toBe('append');
      await route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          test_cases: body.test_cases,
          added_cases: [{
            id: 'TC-999', title: 'Appended edge case', type: 'boundary',
            priority: 'High', preconditions: 'Cart has items',
            steps: ['Pay with an expired card'], test_data: 'Expired card',
            expected_result: 'Payment is declined clearly', tags: ['edge'],
            status: 'draft', version: 1, origin: 'ai',
            execution_status: 'not_run',
          }],
          engine: 'mock', note: 'Added boundary coverage.',
        }),
      });
    });
    await agentPage.generateFromSample();
    await expect(agentPage.enhancePanel).toBeVisible();
    await page.getByTestId('append-btn').click();
    await expect(agentPage.results).toContainText('Appended edge case');
    await expect(page.getByTestId('enhance-note'))
      .toContainText('Added boundary coverage.');
    await expect(agentPage.dirtyBadge).toBeVisible();
  });

  test('integration settings render and test connection @regression @ui', async ({ agentPage, page }) => {
    // Route-mocked until the backend endpoint lands; entering
    // Settings reloads integration settings in both UIs.
    await page.route('**/api/integration-settings**', async (route) => {
      const url = route.request().url();
      if (url.endsWith('/test')) {
        await route.fulfill({ contentType: 'application/json',
          body: JSON.stringify({ ok: true, detail: 'Jira reachable' }) });
      } else if (route.request().method() === 'PUT') {
        await route.fulfill({ contentType: 'application/json',
          body: JSON.stringify({ ok: true }) });
      } else {
        await route.fulfill({ contentType: 'application/json',
          body: JSON.stringify({ integrations: [{
            name: 'jira', label: 'Jira', enabled: true, configured: true,
            fields: [
              { key: 'JIRA_BASE_URL', label: 'Jira base URL',
                secret: false, configured: true, source: 'saved',
                value: 'https://example.atlassian.net' },
              { key: 'JIRA_API_TOKEN', label: 'Jira API token',
                secret: true, configured: true, source: 'env', value: '' },
            ],
          }] }) });
      }
    });
    await agentPage.openSettings();
    await expect(agentPage.integrationSettings).toBeVisible();
    await expect(page.getByTestId('integration-jira')).toBeVisible();
    const secret = page.getByTestId('integration-field-jira-JIRA_API_TOKEN')
      .locator('input');
    await expect(secret).toHaveAttribute('type', 'password');
    await expect(secret).toHaveAttribute(
      'placeholder', 'Leave blank to keep current');
    await page.getByTestId('integration-test-jira').click();
    await expect(page.getByTestId('integration-result-jira'))
      .toContainText('Jira reachable');
  });
});
