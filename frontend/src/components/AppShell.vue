<script setup>
import {
	BottomSheet,
	DesktopShell,
	KeyboardShortcut,
	MobileNav,
	MobileNavItem,
	MobileShell,
	Sidebar,
	SidebarHeader,
	SidebarItem,
	useCall,
	useKeyboardShortcut,
} from "frappe-ui";
import { computed, h, markRaw, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { THEMES, useTheme } from "@/utils/useTheme";
import { useIsMobile } from "@/composables/useMediaQuery";
import { session } from "@/data/session";
import AppSettingsDialog from "@/components/AppSettingsDialog.vue";
import CommandPalette from "@/components/CommandPalette.vue";
import ShortcutTooltip from "@/components/ShortcutTooltip.vue";
import { useAgentChanges } from "@/data/agentChanges";
import { PALETTE_SHORTCUT, paletteOpen } from "@/data/commandPalette";
import { useCategoryFilters } from "@/data/categoryFilters";
import { DESTINATIONS } from "@/data/navigation";
import { canManageSettings, canOpenAssistant, hasDeskAccess } from "@/data/permissions";
import { openSettings, visibleRoute } from "@/data/settingsRoute";
import { send } from "@/utils/send";

const route = useRoute();
const { currentTheme, resolvedTheme, setTheme, initializeTheme } = useTheme();
const isMobile = useIsMobile();

const mobileMenuOpen = ref(false);

const DESK = {
	name: "frappe",
	title: "Desk",
	route: "/desk",
	logo: "/assets/frappe/images/frappe-framework-logo.svg",
};

// The other Frappe apps this user can open, like the switcher in Helpdesk and Builder.
const apps = useCall({ url: "/api/v2/method/frappe.apps.get_apps", method: "GET" });
const otherApps = computed(() => [
	...(hasDeskAccess() ? [DESK] : []),
	...(apps.data || []).filter((app) => app.name !== "wikify"),
]);

const appLogo = (src) =>
	markRaw({
		render: () => h("img", { src, alt: "", class: "size-4 rounded-1 object-contain" }),
	});
const checkMark = ({ selected }) =>
	selected ? h("span", { class: "lucide-check size-4 shrink-0 text-ink-gray-7" }) : null;

const menuItems = computed(() => [
	...(otherApps.value.length
		? [
				{
					label: "Apps",
					icon: "lucide-layout-grid",
					submenu: otherApps.value.map((app) => ({
						label: app.title,
						icon: appLogo(app.logo),
						onClick: () => window.location.assign(app.route),
					})),
				},
		  ]
		: []),
	...(canManageSettings()
		? [
				{
					label: "Settings",
					icon: "lucide-settings",
					onClick: () => openSettings(),
				},
		  ]
		: []),
	{
		label: "Theme",
		icon: resolvedTheme.value === "dark" ? "lucide-moon" : "lucide-sun",
		submenu: THEMES.map((theme) => ({
			label: theme.label,
			icon: theme.icon,
			selected: currentTheme.value === theme.value,
			slots: { suffix: checkMark },
			onClick: () => setTheme(theme.value),
		})),
	},
	{
		group: "Account",
		hideLabel: true,
		options: [
			{
				label: "Log out",
				icon: "lucide-log-out",
				onClick: () => send(session.logout),
			},
		],
	},
]);

// The palette lists themes itself; it takes the plain actions.
const flatItems = computed(() =>
	menuItems.value.flatMap((item) => (item.group ? item.options : [item]))
);
const paletteMenuItems = computed(() => flatItems.value.filter((item) => item.onClick));

const header = computed(() => ({
	title: "Wikify",
	subtitle: session.user,
	menuItems: menuItems.value,
}));

// One list of destinations drives the desktop sidebar AND the mobile navigation, so a
// screen can never be reachable on one and unreachable on the other.
const destinations = computed(() =>
	DESTINATIONS.map((d) => ({
		label: d.label,
		icon: d.icon,
		to: { name: d.route },
		isActive: d.activeOn.includes(route.name),
	}))
);

const searchItem = {
	label: "Search",
	icon: "lucide-search",
	shortcut: PALETTE_SHORTCUT,
	onClick: () => (paletteOpen.value = true),
};

// Flow's own panel and shortcut. Its script is on the page for everyone who may open it.
const assistantItem = {
	label: "Assistant",
	icon: "lucide-sparkles",
	shortcut: "Mod+I",
	onClick: () => window.flow.toggle(),
};

function openAssistant() {
	window.flow.open();
}

const sections = computed(() => [
	{
		label: "",
		items: [searchItem, ...destinations.value, ...(canOpenAssistant() ? [assistantItem] : [])],
	},
]);

// Full-height, multi-pane routes own their own scroll (graph canvas, split review,
// tabbed import). Everything else scrolls as one page inside the shell's scroll area.
const FIXED_HEIGHT_ROUTES = ["ProjectGraph", "ImportGraph", "ImportDetail"];
const pageScroll = computed(() => !FIXED_HEIGHT_ROUTES.includes(route.name));

const collapsed = ref(localStorage.getItem("sidebar-collapsed") === "true");
watch(collapsed, (v) => localStorage.setItem("sidebar-collapsed", v));
// Desk's shortcut for the same thing.
const SIDEBAR_SHORTCUT = "Mod+Slash";
const sidebarToggleLabel = computed(() => `${collapsed.value ? "Expand" : "Collapse"} sidebar`);
useKeyboardShortcut({
	combo: SIDEBAR_SHORTCUT,
	description: "Toggle sidebar",
	enabled: () => !isMobile.value,
	handler: () => (collapsed.value = !collapsed.value),
});

const pageKey = computed(() => `${String(route.name)}:${route.params.name ?? ""}`);

function runMenuItem(item) {
	mobileMenuOpen.value = false;
	item.onClick();
}

const categoryFilters = useCategoryFilters();
useAgentChanges(() => categoryFilters.reload());

onMounted(initializeTheme);
</script>

<template>
	<div class="isolate h-[100dvh] bg-surface-base text-ink-gray-9">
		<!-- Mobile: fixed column with a bottom tab bar; the Sidebar's destinations
		     become tabs and the user menu moves into a bottom sheet. -->
		<MobileShell v-if="isMobile">
			<router-view :key="pageKey" :route="visibleRoute" />

			<template #nav>
				<MobileNav
					class="pb-[env(safe-area-inset-bottom,0px)] [@media(display-mode:standalone)]:!pb-[max(1rem,env(safe-area-inset-bottom,0px))]"
				>
					<MobileNavItem
						v-for="d in destinations"
						:key="d.label"
						:label="d.label"
						:icon="d.icon"
						:route="d.to"
						:active="d.isActive"
					/>
					<MobileNavItem
						v-if="canOpenAssistant()"
						:label="assistantItem.label"
						:icon="assistantItem.icon"
						@click="assistantItem.onClick"
					/>
					<MobileNavItem
						label="Menu"
						icon="lucide-menu"
						:active="mobileMenuOpen"
						@click="mobileMenuOpen = true"
					/>
				</MobileNav>
			</template>
		</MobileShell>

		<!-- Desktop: icon-optional Sidebar + a scroll region that pins each page's
		     PageHeader above it. -->
		<div v-else class="flex h-full">
			<DesktopShell class="min-w-0 flex-1" :scroll="pageScroll">
				<template #sidebar>
					<!-- Desk's edge handle: the border folds the sidebar to its rail and back,
					     and a round arrow shows at the foot while the pointer is on the border.
					     Both overhang the page, so they sit beside the Sidebar, which clips. -->
					<div class="relative z-20 flex h-full">
						<!-- SidebarHeader owns its 48px row and gutter, so it lines up with the
					     page header; only the list and the footer get the px-2 gutter. -->
						<Sidebar
							v-model:collapsed="collapsed"
							class="border-r border-outline-gray-1"
						>
							<SidebarHeader
								:title="header.title"
								:subtitle="header.subtitle"
								:menu-items="header.menuItems"
								logo="/assets/wikify/images/logo.svg"
							/>
							<nav
								v-for="section in sections"
								:key="section.label"
								class="mt-1 flex flex-col gap-0.5 px-2"
							>
								<SidebarItem
									v-for="item in section.items"
									:key="item.label"
									:label="item.label"
									:icon="item.icon"
									:route="item.to"
									:active="item.isActive"
									@click="item.onClick"
								>
									<template v-if="item.shortcut" #suffix>
										<KeyboardShortcut
											:combo="item.shortcut"
											class="me-2 !text-ink-gray-4"
										/>
									</template>
								</SidebarItem>
							</nav>
						</Sidebar>
						<div
							class="peer absolute inset-y-0 -right-1 w-2 after:absolute after:inset-y-0 after:left-1/2 after:w-0.5 after:-translate-x-1/2 after:transition-colors hover:after:bg-outline-gray-3"
							:class="collapsed ? 'cursor-e-resize' : 'cursor-w-resize'"
							aria-hidden="true"
							@click="collapsed = !collapsed"
						/>
						<ShortcutTooltip
							:text="sidebarToggleLabel"
							:combo="SIDEBAR_SHORTCUT"
							side="right"
						>
							<button
								type="button"
								class="pointer-events-none absolute -right-3 bottom-4 grid size-6 place-items-center rounded-full border border-outline-gray-2 bg-surface-base text-ink-gray-6 opacity-0 shadow-sm transition-opacity hover:pointer-events-auto hover:bg-surface-gray-2 hover:text-ink-gray-8 hover:opacity-100 focus-visible:pointer-events-auto focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 peer-hover:pointer-events-auto peer-hover:opacity-100"
								:aria-label="sidebarToggleLabel"
								@click="collapsed = !collapsed"
							>
								<span
									class="lucide-chevron-left size-3 transition-transform duration-300"
									:class="collapsed && 'rotate-180'"
									aria-hidden="true"
								/>
							</button>
						</ShortcutTooltip>
					</div>
				</template>

				<router-view :key="pageKey" :route="visibleRoute" />
			</DesktopShell>
		</div>

		<AppSettingsDialog v-if="canManageSettings()" />
		<CommandPalette
			v-if="!isMobile"
			v-model:open="paletteOpen"
			:menu-items="paletteMenuItems"
			@open-assistant="openAssistant"
		/>

		<!-- Mobile overflow menu (settings / theme / logout). -->
		<BottomSheet v-model:open="mobileMenuOpen" title="Wikify">
			<div class="flex flex-col px-2 pb-6">
				<template v-for="item in flatItems" :key="item.label">
					<template v-if="item.submenu">
						<p class="px-3 pt-3 pb-1 text-sm text-ink-gray-5">{{ item.label }}</p>
						<button
							v-for="option in item.submenu"
							:key="option.label"
							class="flex items-center gap-3 rounded-5 px-3 py-3 text-left text-base text-ink-gray-8 active:bg-surface-gray-2"
							@click="runMenuItem(option)"
						>
							<component
								:is="option.icon"
								v-if="typeof option.icon === 'object'"
								class="size-5"
							/>
							<span
								v-else
								:class="[option.icon, 'size-5 text-ink-gray-6']"
								aria-hidden="true"
							/>
							<span class="flex-1">{{ option.label }}</span>
							<span
								v-if="option.selected"
								class="lucide-check size-5 text-ink-gray-7"
								aria-hidden="true"
							/>
						</button>
					</template>
					<button
						v-else
						class="flex items-center gap-3 rounded-5 px-3 py-3 text-left text-base text-ink-gray-8 active:bg-surface-gray-2"
						@click="runMenuItem(item)"
					>
						<span :class="[item.icon, 'size-5 text-ink-gray-6']" aria-hidden="true" />
						{{ item.label }}
					</button>
				</template>
			</div>
		</BottomSheet>
	</div>
</template>
