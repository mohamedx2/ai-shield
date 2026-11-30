import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

/**
 * Flat config, matching the strictness of the Python side. The React rules that
 * matter most here are the ones about effects and state: this dashboard polls on
 * an interval and swaps rendered data, which is exactly where a stale-closure
 * or missing-dependency bug hides.
 */
export default defineConfig([
  ...nextVitals,
  ...nextTs,
  globalIgnores([".next/**", "node_modules/**", "next-env.d.ts"]),
]);
