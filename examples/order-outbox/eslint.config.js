import config from "../../workbench/eslint.config.js";
export default config.map((entry) =>
  entry.files ? { ...entry, files: ["**/*.{js,mjs}"] } : entry,
);
