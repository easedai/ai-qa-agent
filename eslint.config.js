import js from '@eslint/js';
import globals from 'globals';
import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';
import security from 'eslint-plugin-security';

/**
 * ESLint (flat config) for the whole repo:
 * - frontend/  React + Astryx (JSX, React Hooks rules)
 * - e2e/       Playwright TypeScript (Page Object Model suite)
 * - app/static vanilla JS fallback
 * Security rules from eslint-plugin-security complement CodeQL SAST
 * (.github/workflows/codeql.yml). See docs/TESTING_STANDARDS.md.
 */
export default [
  {
    ignores: [
      '**/node_modules/**',
      'frontend/dist/**',
      'playwright-report/**',
      'test-results/**',
    ],
  },
  js.configs.recommended,
  security.configs.recommended,
  {
    rules: {
      // Noisy false positives on ordinary object lookups; CodeQL SAST
      // covers real injection sinks with data-flow analysis.
      'security/detect-object-injection': 'off',
    },
  },
  {
    files: ['frontend/src/**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'module',
      globals: globals.browser,
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
    },
  },
  ...tseslint.configs.recommended.map((config) => ({
    ...config,
    files: ['e2e/**/*.ts', 'playwright.config.ts'],
  })),
  {
    files: ['e2e/**/*.ts', 'playwright.config.ts'],
    languageOptions: { globals: globals.node },
    rules: {
      // Testing standards: no fixed sleeps, no committed test.only.
      'no-restricted-syntax': [
        'error',
        {
          selector: "CallExpression[callee.property.name='waitForTimeout']",
          message: 'No waitForTimeout - use web-first assertions (docs/TESTING_STANDARDS.md).',
        },
        {
          selector: "MemberExpression[object.name='test'][property.name='only']",
          message: 'No test.only in committed tests.',
        },
      ],
    },
  },
  {
    files: ['app/static/**/*.js'],
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'script',
      globals: globals.browser,
    },
  },
  {
    files: ['eslint.config.js', 'frontend/vite.config.js'],
    languageOptions: { globals: globals.node },
  },
];
