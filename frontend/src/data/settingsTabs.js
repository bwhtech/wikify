import { canManageFilters, canManageSettings } from "@/data/permissions";

export const SETTINGS_TABS = [
	{ value: "openrouter", label: "OpenRouter", icon: "lucide-key-round" },
	{ value: "models", label: "Models", icon: "lucide-cpu" },
	{ value: "scoring", label: "Scoring", icon: "lucide-gauge" },
	{ value: "categories", label: "Filters", icon: "lucide-list-filter", adminOnly: true },
];

// A function, because the dev server sets the boot values on `window` after imports run.
export function visibleSettingsTabs() {
	if (!canManageSettings()) return [];
	return SETTINGS_TABS.filter((tab) => !tab.adminOnly || canManageFilters());
}
