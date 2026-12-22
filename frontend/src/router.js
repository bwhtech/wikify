import { createRouter, createWebHistory } from "vue-router";
import { session } from "@/data/session";
import { canManageSettings } from "@/data/permissions";
import {
	DEFAULT_SETTINGS_TAB,
	SETTINGS_ROUTE_NAME,
	attachSettingsRouter,
	isSettingsTab,
} from "@/data/settingsRoute";

const routes = [
	{
		path: "/",
		redirect: "/home",
	},
	{
		path: "/home",
		name: "Home",
		component: () => import("@/pages/Home.vue"),
	},
	{
		path: "/projects",
		name: "Projects",
		component: () => import("@/pages/ProjectList.vue"),
	},
	{
		path: "/project/:name/settings",
		redirect: (to) => ({
			name: "ProjectDetail",
			params: { name: to.params.name },
			query: { settings: 1 },
		}),
	},
	{
		path: "/project/:name/graph",
		name: "ProjectGraph",
		component: () => import("@/pages/ProjectGraph.vue"),
		props: true,
	},
	{
		path: "/project/:name",
		name: "ProjectDetail",
		component: () => import("@/pages/ProjectDetail.vue"),
		props: true,
	},
	{
		// Static segment outranks the :tab? param below, so /graph never lands there.
		path: "/import/:name/graph",
		name: "ImportGraph",
		component: () => import("@/pages/ImportGraph.vue"),
		props: true,
	},
	...Object.entries({
		review: "wiki",
		pdf: "wiki",
		pages: "wiki",
		tree: "wiki",
		activity: "overview",
		logs: "overview",
	}).map(([old, tab]) => ({
		path: `/import/:name/${old}`,
		redirect: (to) => ({
			name: "ImportDetail",
			params: { name: to.params.name, tab },
			query: spotQuery(to.query),
		}),
	})),
	{
		path: "/import/:name/:tab?",
		name: "ImportDetail",
		component: () => import("@/pages/ImportDetail.vue"),
		props: true,
		beforeEnter: (to) => {
			const spotLink = to.query.spot || to.query.item;
			if (spotLink && (!to.params.tab || to.params.tab === "overview")) {
				return {
					...to,
					params: { ...to.params, tab: "wiki" },
					query: spotQuery(to.query),
					replace: true,
				};
			}
			return to.query.item ? { ...to, query: spotQuery(to.query), replace: true } : true;
		},
	},
	// No component: the page the dialog was opened over stays mounted behind it.
	{
		path: "/settings",
		redirect: () => (canManageSettings() ? `/settings/${DEFAULT_SETTINGS_TAB}` : "/home"),
	},
	{
		path: "/settings/:tab",
		name: SETTINGS_ROUTE_NAME,
		beforeEnter: (to) => {
			if (!canManageSettings()) return { path: "/home", replace: true };
			return (
				isSettingsTab(to.params.tab) || {
					path: `/settings/${DEFAULT_SETTINGS_TAB}`,
					replace: true,
				}
			);
		},
	},
	{
		path: "/:pathMatch(.*)*",
		name: "NotFound",
		component: () => import("@/pages/NotFound.vue"),
	},
];

// ponytail: ?item= is the 0.7 name for ?spot=; drop the alias after 0.8.
function spotQuery({ item, ...query }) {
	return item ? { ...query, spot: item } : query;
}

// __FRONTEND_ROUTE__ is injected by the frappe-ui vite plugin (= '/wikify').
const router = createRouter({
	history: createWebHistory(__FRONTEND_ROUTE__ + "/"),
	routes,
});

router.beforeEach((to, from, next) => {
	if (!session.isLoggedIn) {
		// Not authenticated — hand off to the Frappe login screen.
		window.location.href = "/login?redirect-to=/wikify";
		return;
	}
	next();
});

attachSettingsRouter(router);

export default router;
