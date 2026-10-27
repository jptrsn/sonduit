import reactHooks from 'eslint-plugin-react-hooks'
import tseslint from 'typescript-eslint'

// Deterministic for unattended builds: exactly typescript-eslint
// recommended + react-hooks recommended, no stylistic rules beyond those
// (the unit spec's eslint requirement).
export default tseslint.config(
  { ignores: ['dist', 'node_modules', '.e2e-data'] },
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
    },
  },
)
