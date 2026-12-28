import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import globals from "globals";
import tseslint from "typescript-eslint";

export default defineConfig([
  globalIgnores(["dist", "test-results", "playwright-report"]),
  {
    files: ["**/*.{js,ts}"],
    extends: [js.configs.recommended, tseslint.configs.recommended],
    languageOptions: { globals: globals.browser },
  },
  {
    files: ["src/**"],
    ignores: ["src/profile.ts"],
    rules: {
      "no-restricted-syntax": ["error", {
        selector: "MemberExpression[property.name='setItem']"
          + ":matches([object.name='localStorage'], [object.property.name='localStorage'])",
        message: "健檢填的個人資料只由 src/profile.ts 存進瀏覽器（ADR 0005），其他地方不要用 localStorage.setItem："
          + "它以明文存在瀏覽器的設定檔裡，關掉瀏覽器也不會清掉。要存的不是個人資料時，在那一行上面加 "
          + "`// eslint-disable-next-line no-restricted-syntax -- <存什麼>`，列入允許清單。",
      }],
    },
  },
  {
    files: ["*.config.{js,ts}", "e2e/**", "recordings/**"],
    languageOptions: { globals: globals.node },
  },
]);
