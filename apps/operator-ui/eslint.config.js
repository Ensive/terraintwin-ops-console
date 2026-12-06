import tseslint from "typescript-eslint";
export default [
  {
    files: ["src/**/*.{ts,tsx}"],
    languageOptions: { parser: tseslint.parser },
    rules: {
      "no-debugger": "error",
      "no-constant-binary-expression": "error",
      "no-unreachable": "error",
      "no-dupe-else-if": "error",
      "valid-typeof": "error",
    },
  },
];
