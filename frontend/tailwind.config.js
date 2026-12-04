import frappeUIPreset from "frappe-ui/tailwind";

/** @type {import('tailwindcss').Config} */
export default {
	presets: [frappeUIPreset],
	// Touch screens fire hover on tap and leave it stuck.
	future: { hoverOnlyWhenSupported: true },
	content: [
		"./index.html",
		"./src/**/*.{vue,js,ts,jsx,tsx}",
		// Tailwind v3 ignores `content` declared in presets, so frappe-ui's source
		// must be scanned here for its components' utilities (string-based lucide-*
		// icon classes, etc.).
		"./node_modules/frappe-ui/src/**/*.{vue,js,ts,jsx,tsx}",
		"./node_modules/frappe-ui/frappe/**/*.{vue,js,ts,jsx,tsx}",
	],
	theme: {
		extend: {
			transitionTimingFunction: {
				"out-strong": "cubic-bezier(0.23, 1, 0.32, 1)",
			},
		},
	},
};
