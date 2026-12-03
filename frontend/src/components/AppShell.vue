<script setup>
import {
	BottomSheet,
	DesktopShell,
	MobileNav,
	MobileNavItem,
	MobileShell,
	Sidebar,
	SidebarCollapseToggle,
	SidebarHeader,
	SidebarItem,
	formatShortcutLabel,
	useCall,
} from "frappe-ui";
import { computed, h, markRaw, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { THEMES, useTheme } from "@/utils/useTheme";
import { useIsMobile } from "@/composables/useMediaQuery";
import { session } from "@/data/session";
import AgentChatPanel from "@/components/AgentChatPanel.vue";
import { agentPanel } from "@/data/agentPanel";
import AppSettingsDialog from "@/components/AppSettingsDialog.vue";
import CommandPalette from "@/components/CommandPalette.vue";
import { PALETTE_SHORTCUT, paletteOpen } from "@/data/commandPalette";
import { DESTINATIONS } from "@/data/navigation";
import { openSettings, visibleRoute } from "@/data/settingsRoute";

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
	DESK,
	...(apps.data || []).filter((app) => app.name !== "wikify"),
]);

const appLogo = (src) =>
	markRaw({
		render: () => h("img", { src, alt: "", class: "size-4 rounded-sm object-contain" }),
	});
const checkMark = ({ selected }) =>
	selected ? h("span", { class: "lucide-check size-4 shrink-0 text-ink-gray-7" }) : null;

const menuItems = computed(() => [
	{
		label: "Apps",
		icon: "lucide-layout-grid",
		submenu: otherApps.value.map((app) => ({
			label: app.title,
			icon: appLogo(app.logo),
			onClick: () => window.location.assign(app.route),
		})),
	},
	{
		label: "Settings",
		icon: "lucide-settings",
		onClick: () => openSettings(),
	},
	{
		label: "Toggle theme",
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
				onClick: () => session.logout.submit(),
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
	suffix: formatShortcutLabel(PALETTE_SHORTCUT),
	onClick: () => (paletteOpen.value = true),
};

const sections = computed(() => [{ label: "", items: [searchItem, ...destinations.value] }]);

// Full-height, multi-pane routes own their own scroll (graph canvas, split review,
// tabbed import). Everything else scrolls as one page inside the shell's scroll area.
const FIXED_HEIGHT_ROUTES = ["ProjectGraph", "ImportGraph"];
const pageScroll = computed(() => !FIXED_HEIGHT_ROUTES.includes(route.name));

const collapsed = ref(localStorage.getItem("sidebar-collapsed") === "true");
watch(collapsed, (v) => localStorage.setItem("sidebar-collapsed", v));

const pageKey = computed(() => `${String(route.name)}:${route.params.name ?? ""}`);

function runMenuItem(item) {
	mobileMenuOpen.value = false;
	item.onClick();
}

onMounted(initializeTheme);
</script>

<template>
	<div class="h-screen bg-surface-base text-ink-gray-9">
		<!-- Mobile: fixed column with a bottom tab bar; the Sidebar's destinations
		     become tabs and the user menu moves into a bottom sheet. -->
		<MobileShell v-if="isMobile">
			<router-view :key="pageKey" :route="visibleRoute" />

			<template #nav>
				<MobileNav>
					<MobileNavItem
						v-for="d in destinations"
						:key="d.label"
						:label="d.label"
						:icon="d.icon"
						:to="d.to"
						:active="d.isActive"
					/>
					<MobileNavItem
						label="Assistant"
						icon="lucide-sparkles"
						:active="agentPanel.open"
						@click="agentPanel.open = true"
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
					<!-- SidebarHeader owns its 48px row and gutter, so it lines up with the
					     page header; only the list and the footer get the px-2 gutter. -->
					<Sidebar v-model:collapsed="collapsed" class="border-r border-outline-gray-1">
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
								:to="item.to"
								:active="item.isActive"
								:suffix="item.suffix"
								@click="item.onClick"
							/>
							<SidebarItem
								label="Assistant"
								icon="lucide-sparkles"
								@click="agentPanel.open = !agentPanel.open"
							/>
						</nav>
						<div class="mt-auto px-2 pb-2">
							<SidebarCollapseToggle />
						</div>
					</Sidebar>
				</template>

				<router-view :key="pageKey" :route="visibleRoute" />
			</DesktopShell>
			<AgentChatPanel v-model:open="agentPanel.open" docked />
		</div>

		<AppSettingsDialog />
		<CommandPalette
			v-if="!isMobile"
			v-model:open="paletteOpen"
			:menu-items="paletteMenuItems"
			@open-assistant="agentPanel.open = true"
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
							class="flex items-center gap-3 rounded-md px-3 py-3 text-left text-base text-ink-gray-8 active:bg-surface-gray-2"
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
						class="flex items-center gap-3 rounded-md px-3 py-3 text-left text-base text-ink-gray-8 active:bg-surface-gray-2"
						@click="runMenuItem(item)"
					>
						<span :class="[item.icon, 'size-5 text-ink-gray-6']" aria-hidden="true" />
						{{ item.label }}
					</button>
				</template>
			</div>
		</BottomSheet>

		<AgentChatPanel v-if="isMobile" v-model:open="agentPanel.open" />
	</div>
</template>
