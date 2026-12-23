import config from "../../workbench/eslint.config.js";
export default config.map((item) =>
  item.files?.includes("**/*.{js,ts}")
    ? { ...item, files: ["**/*.{js,mjs,ts}"] }
    : item,
);
