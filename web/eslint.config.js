import js from '@eslint/js';
import { defineConfig, globalIgnores } from 'eslint/config';
import react from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default defineConfig([
    globalIgnores(['dist', 'coverage']),
    {
        files: ['**/*.{js,jsx,mjs,cjs}'],
        extends: [js.configs.recommended],
        rules: {
            'no-irregular-whitespace': ['error', { skipTemplates: true }],
            'no-unused-vars': ['error', { ignoreRestSiblings: true }],
        },
    },
    {
        files: ['src/**/*.{js,jsx}'],
        languageOptions: { globals: globals.browser, parserOptions: { ecmaFeatures: { jsx: true } } },
        plugins: { react, 'react-hooks': reactHooks, 'react-refresh': reactRefresh },
        rules: {
            'react/jsx-uses-react': 'error',
            'react/jsx-uses-vars': 'error',
            'react/jsx-no-undef': 'error',
            ...reactHooks.configs.recommended.rules,
            'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
        },
    },
    {
        files: ['*.js', '{scripts,tests}/**/*.{js,mjs,cjs}'],
        languageOptions: { globals: globals.node },
    },
    {
        files: ['**/*.{ts,tsx}'],
        extends: [js.configs.recommended, tseslint.configs.recommended],
        languageOptions: { globals: globals.node },
    },
]);
