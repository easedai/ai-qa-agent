import { expect, type Locator, type Page } from '@playwright/test';

/**
 * Page Object for the AI QA Agent home page.
 * Locators and page actions live here and only here; specs describe
 * behaviour. Works against both frontends (Astryx and vanilla) because
 * they share the same data-testid hooks. See docs/TESTING_STANDARDS.md.
 */
export class AgentPage {
  readonly heading: Locator;
  readonly generateButton: Locator;
  readonly agentButton: Locator;
  readonly loadSampleButton: Locator;
  readonly summary: Locator;
  readonly agentPanel: Locator;
  readonly featuresPanel: Locator;
  readonly results: Locator;
  readonly dirtyBadge: Locator;
  readonly unsavedDialog: Locator;
  readonly enhancePanel: Locator;
  readonly integrationSettings: Locator;

  constructor(private readonly page: Page) {
    this.heading = page.getByRole('heading', { name: /Generate test cases|AI QA Agent/i }).first();
    this.generateButton = page.getByTestId('generate-btn');
    this.agentButton = page.getByTestId('agent-btn');
    this.loadSampleButton = page.getByRole('button', { name: 'Load sample' });
    this.summary = page.getByTestId('summary');
    this.agentPanel = page.getByTestId('agent-panel');
    this.featuresPanel = page.getByTestId('features-panel');
    this.results = page.getByTestId('results');
    this.dirtyBadge = page.getByTestId('dirty-badge');
    this.unsavedDialog = page.getByTestId('unsaved-dialog');
    this.enhancePanel = page.getByTestId('enhance-panel');
    this.integrationSettings = page.getByTestId('integration-settings');
  }

  async goto(): Promise<void> {
    // Relative path: baseURL is environment-driven (playwright.config.ts).
    await this.page.goto('/');
  }

  async expectLoaded(): Promise<void> {
    await expect(this.heading).toBeVisible();
    await expect(this.generateButton).toBeVisible();
    await expect(this.agentButton).toBeVisible();
  }

  async loadSample(): Promise<void> {
    await this.loadSampleButton.click();
  }

  async generateFromSample(): Promise<void> {
    await this.loadSample();
    await this.generateButton.click();
    await expect(this.summary).toContainText('test cases');
  }

  async runAgentFromSample(): Promise<void> {
    await this.loadSample();
    await this.agentButton.click();
    await expect(this.agentPanel).toBeVisible();
    await expect(this.agentPanel).toContainText('QA agent trace');
  }

  async expandNav(): Promise<void> {
    // Mobile: the Astryx side nav starts collapsed behind a toggle.
    const toggle = this.page.getByRole('button', { name: 'Open navigation' });
    if (await toggle.isVisible().catch(() => false)) {
      await toggle.click();
    }
  }

  async openSettings(): Promise<void> {
    await this.expandNav();
    const settings = this.page.getByRole('button', { name: /settings/i }).first();
    await expect(settings).toBeVisible();
    await settings.click();
    await expect(this.featuresPanel).toBeVisible();
  }

  featureToggle(name: string): Locator {
    return this.page.getByTestId(`feature-${name}`);
  }

  async toggleFeature(name: string): Promise<void> {
    // Click the switch/checkbox itself, not the label/description text.
    await this.featureToggle(name).locator('input').first().click();
  }

  async openGenerate(): Promise<void> {
    await this.expandNav();
    const generate = this.page.getByRole('button', { name: /^generate$/i }).first();
    await expect(generate).toBeVisible();
    await generate.click();
    await expect(this.generateButton).toBeVisible();
  }

  sourceCard(name: string): Locator {
    return this.page.getByTestId(`source-card-${name}`);
  }

  navItem(label: string): Locator {
    return this.page.getByRole('button', { name: label, exact: true }).first();
  }

  /** Visible nav labels in DOM order (first occurrence wins: the
   * Astryx shell may render a mobile drawer copy). */
  async navLabels(): Promise<string[]> {
    await this.expandNav();
    const labels = ['Generate', 'QA Agent', 'OpenAPI', 'Analytics',
      'History', 'Settings', 'Profile'];
    const texts = await this.page.getByRole('button')
      .evaluateAll((buttons) => buttons
        .map((button) => (button.textContent || '').trim()));
    const seen: string[] = [];
    for (const text of texts) {
      if (labels.includes(text) && !seen.includes(text)) seen.push(text);
    }
    return seen;
  }

  async clickNav(label: string): Promise<void> {
    await this.expandNav();
    const item = this.navItem(label);
    await expect(item).toBeVisible();
    await item.click();
  }

  async editFirstCaseTitle(title: string): Promise<void> {
    await this.page.getByTestId('edit-case-TC-001').click();
    const titleInput = this.page.getByTestId('edit-title-TC-001')
      .locator('input');
    await expect(titleInput).toBeVisible();
    await titleInput.fill(title);
    await this.page.getByTestId('edit-save-TC-001').click();
  }

  async resetToggles(): Promise<void> {
    await this.page.request.delete('/api/features/overrides');
  }
}
