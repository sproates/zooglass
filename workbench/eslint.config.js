import js from "@eslint/js";
import eslintConfigPrettier from "eslint-config-prettier/flat";
import globals from "globals";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

export default defineConfig([
  { ignores: ["dist/**", "node_modules/**", "coverage/**", "test-results/**"] },
  {
    files: ["**/*.{js,ts}"],
    extends: [js.configs.recommended, tseslint.configs.recommended],
    rules: { curly: ["error", "all"] },
    languageOptions: {
      globals: globals.node,
    },
  },
  {
    files: ["browser/*.js", "test/fixtures/browser/*.js"],
    languageOptions: { globals: globals.browser },
  },
  eslintConfigPrettier,
]);
