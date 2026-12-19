export const THEME_IDS = ["afterglow", "party", "birthday", "wedding", "annual"];
export const DEFAULT_THEME = "afterglow";

export const THEME_LABEL_KEYS = {
  afterglow: "theme.afterglow",
  party: "theme.party",
  birthday: "theme.birthday",
  wedding: "theme.wedding",
  annual: "theme.annual",
};

export const THEME_DESC_KEYS = {
  afterglow: "theme.afterglowDesc",
  party: "theme.partyDesc",
  birthday: "theme.birthdayDesc",
  wedding: "theme.weddingDesc",
  annual: "theme.annualDesc",
};

export function normalizeTheme(value) {
  return THEME_IDS.includes(value) ? value : DEFAULT_THEME;
}

export function applyTheme(value) {
  if (typeof document === "undefined") return;
  const theme = normalizeTheme(value);
  document.documentElement.dataset.theme = theme;
}
