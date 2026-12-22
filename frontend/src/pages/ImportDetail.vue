<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Badge, Button, Dropdown, Tabs, dialog, toast, useCall, useDoc } from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import { useSocket } from "@/socket";
import { displayStatus, statusTheme, isActive } from "@/utils/status";
import { confirmDeleteDocument } from "@/utils/deleteDocument";
import { errorText, plural } from "@/utils/format";
import OverviewTab from "@/components/OverviewTab.vue";
import RawLogDialog from "@/components/activity/RawLogDialog.vue";
import ReviewWorkspace from "@/components/workspace/ReviewWorkspace.vue";
import { setDocument, setProject } from "@/data/agentContext";
import { recordRecent } from "@/data/commandPalette";
import { useCurrentView } from "@/data/currentView";
import { canDeleteImport, canWriteImport } from "@/data/permissions";

const canWrite = canWriteImport();
const canDelete = canDeleteImport();

const props = defineProps({
	name: { type: String, required: true },
	tab: { type: String, default: "overview" },
});

const route = useRoute();
const router = useRouter();

const imp = useDoc({ doctype: "Wikify Import", name: props.name });

const tabs = [
	{ label: "Overview", key: "overview" },
	{ label: "Pages", key: "wiki" },
];
const tabKeys = tabs.map((t) => t.key);
// A link without a tab passes "" rather than undefined, so the prop default never applies.
const activeTab = ref(Math.max(0, tabKeys.indexOf(props.tab || "overview")));

// Replace keeps tab switches out of history. Each tab's query (spot, page) is its own.
watch(activeTab, (i) => {
	const key = tabKeys[i] ?? "overview";
	if (route.params.tab !== key) {
		router.replace({ name: "ImportDetail", params: { name: props.name, tab: key } });
	}
});
// Reflect external route changes (back/forward, deep link) back into the tab.
watch(
	() => props.tab,
	(key) => {
		const i = tabKeys.indexOf(key);
		if (i >= 0 && i !== activeTab.value) activeTab.value = i;
	}
);

const status = computed(() => imp.doc?.status);
const shownStatus = computed(() => displayStatus(imp.doc));

// A job that died never reports back, and the scheduled check may be off, so the page asks
// once when it opens.
const stalledCheck = useCall({
	url: "/api/v2/method/wikify.api.imports.check_stalled",
	method: "POST",
	immediate: false,
});
let checkedStalled = false;
watch(
	() => status.value === "Processing",
	async (processing) => {
		if (!processing || checkedStalled || !canWrite) return;
		checkedStalled = true;
		await stalledCheck.submit({ import_name: props.name });
		if (stalledCheck.data) imp.reload();
	},
	{ immediate: true }
);
function confirmDelete() {
	const project = imp.doc?.project;
	confirmDeleteDocument({
		title: imp.doc?.import_title || props.name,
		deleteCall: imp.delete,
		onDeleted: () =>
			router.replace(
				project
					? { name: "ProjectDetail", params: { name: project } }
					: { name: "Projects" }
			),
	});
}

// Attach the document (with its project) as the agent's default context. Keyed on the
// source_document id so reloads (progress ticks) don't reset a page/section selection.
watch(
	() => imp.doc?.source_document,
	(sd) => {
		const projectChip = imp.doc?.project
			? { name: imp.doc.project, label: imp.doc.project_name || imp.doc.project }
			: null;
		if (sd) setDocument({ name: sd, label: imp.doc?.import_title || props.name }, projectChip);
		else if (projectChip) setProject(projectChip);
	},
	{ immediate: true }
);

useCurrentView(() => ({ project: imp.doc?.project, document: imp.doc?.source_document }));

watch(
	() => imp.doc?.import_title,
	(label) =>
		label &&
		recordRecent({
			kind: "import",
			name: props.name,
			label,
			sub: imp.doc.project_name,
			project: imp.doc.project,
		})
);

const wikiTab = ref(null);
const reviewBusy = computed(() => isActive(status.value) || !imp.doc?.source_document);

const review = useCall({
	url: "/api/v2/method/wikify.api.review.get_review",
	params: () => ({ import_name: props.name }),
	immediate: false,
});
function reloadReview() {
	if (!reviewBusy.value) review.reload();
}
watch(reviewBusy, reloadReview, { immediate: true });

const spaceRoute = useCall({
	url: "/api/v2/method/wikify.api.wiki.get_space_route",
	method: "GET",
	params: () => ({ wiki_space: imp.doc?.wiki_space }),
	immediate: false,
});
watch(
	() => imp.doc?.wiki_space,
	(wikiSpace) => wikiSpace && spaceRoute.reload(),
	{ immediate: true }
);
const wikiUrl = computed(() => spaceRoute.data && `/${spaceRoute.data}`);

const publishCall = useCall({
	url: "/api/v2/method/wikify.api.imports.publish",
	method: "POST",
	immediate: false,
});
async function confirmPublish() {
	await review.reload();
	const blocking = review.data?.summary.blocks || 0;
	const spots = plural(blocking, "spot");
	dialog.confirm({
		title: blocking ? `Publish with ${spots} still blocking?` : "Publish the wiki?",
		message: blocking
			? `${spots} would render broken or lose content on the wiki. Readers will see them as they are.`
			: "Readers will see this wiki. After publishing, edits happen in the Wiki app.",
		confirmLabel: blocking ? "Publish anyway" : "Publish",
		theme: blocking ? "red" : undefined,
		async onConfirm() {
			await publishCall.submit({ import_name: props.name });
			if (publishCall.error) {
				throw new Error(errorText(publishCall.error, "Could not publish the wiki"));
			}
			toast.success("Wiki published");
			imp.reload();
			review.reload();
		},
	});
}

const retryCall = useCall({
	url: "/api/v2/method/wikify.api.imports.retry",
	method: "POST",
	immediate: false,
});
async function retry() {
	await retryCall.submit({ import_name: props.name });
	if (retryCall.error) {
		toast.error(errorText(retryCall.error, "Could not retry the import"));
		return;
	}
	imp.reload();
}

const showRaw = ref(false);
const menu = computed(() => [
	{ label: "Raw log", icon: "lucide-terminal", onClick: () => (showRaw.value = true) },
	...(canDelete && !isActive(status.value)
		? [{ label: "Delete document", icon: "lucide-trash-2", onClick: confirmDelete }]
		: []),
]);

// A page with an open spot opens that spot; any other page opens in the PDF pane.
function openPage(pageNo) {
	const spot = review.data?.issues.find(
		(issue) => issue.target.page_no === pageNo && !issue.target.page_end
	);
	router.push({
		name: "ImportDetail",
		params: { name: props.name, tab: "wiki" },
		query: spot ? { spot: spot.id } : { pdf: pageNo },
	});
}

function onReviewChanged() {
	review.reload();
	wikiTab.value?.reload();
}

// Realtime
const socket = useSocket();
function onProgress(payload) {
	if (payload.import !== props.name || !imp.doc) return;
	const statusChanged = payload.status && payload.status !== imp.doc.status;
	imp.doc.stage_progress = payload.percent;
	imp.doc.stage_label = payload.stage_label;
	if (payload.status) imp.doc.status = payload.status;
	// Terminal transitions carry fields set server-side (source_document, wiki_space, error).
	if (statusChanged && !isActive(payload.status)) {
		imp.reload();
		wikiTab.value?.reload();
		reloadReview();
	} else if (statusChanged || !imp.doc.started_at) {
		// The job stamps started_at as it starts, and the Overview tab shows it.
		imp.reload();
	}
}
// The AI agent's write tools change this document's data from the chat panel. Since
// 0.4 slice 25 the loop emits ONE aggregated event per turn (at answer-completion /
// confirm pauses) instead of one per tool — refetch everything the batch touched.
function onAgentMutation(payload) {
	const layers = payload.layers || [];
	const docs =
		payload.source_documents || (payload.source_document ? [payload.source_document] : []);
	const touchesDoc = Boolean(imp.doc && docs.includes(imp.doc.source_document));
	const touchesTags = layers.includes("tags");
	if (!touchesDoc && !touchesTags) return;
	wikiTab.value?.reload();
	if (touchesDoc) reloadReview();
}
function onVisionDone(payload) {
	if (payload.import !== props.name) return;
	if (payload.error) {
		toast.error("The vision pass failed again");
		return;
	}
	toast.success("Pages read again");
	reloadReview();
}
onMounted(() => {
	socket?.on("wikify_import_progress", onProgress);
	socket?.on("wikify_agent_mutation", onAgentMutation);
	socket?.on("wikify_vision_done", onVisionDone);
});
onUnmounted(() => {
	socket?.off("wikify_import_progress", onProgress);
	socket?.off("wikify_agent_mutation", onAgentMutation);
	socket?.off("wikify_vision_done", onVisionDone);
});
</script>

<template>
	<div class="flex h-full min-h-0 flex-col">
		<AppPageHeader>
			<div class="flex min-w-0 items-center gap-2 sm:gap-3">
				<Button
					variant="ghost"
					icon="lucide-arrow-left"
					:route="
						imp.doc?.project
							? { name: 'ProjectDetail', params: { name: imp.doc.project } }
							: { name: 'Projects' }
					"
				/>
				<RouterLink
					v-if="imp.doc?.project"
					:to="{ name: 'ProjectDetail', params: { name: imp.doc.project } }"
					class="hidden shrink-0 text-base text-ink-gray-5 hover:text-ink-gray-7 lg:block"
					>{{ imp.doc.project_name || "Project" }}
					<span class="text-ink-gray-4" aria-hidden="true">/</span></RouterLink
				>
				<h1 class="truncate text-md text-ink-gray-9">
					{{ imp.doc?.import_title || name }}
				</h1>
				<Badge
					v-if="status"
					:label="shownStatus"
					:theme="statusTheme(shownStatus)"
					variant="subtle"
					class="shrink-0"
				/>
			</div>
			<template #actions>
				<div class="flex shrink-0 items-center gap-2 pl-2">
					<Button
						v-if="
							status === 'In Review' && canWrite && review.data?.read_only === false
						"
						variant="solid"
						label="Publish"
						:loading="publishCall.loading"
						@click="confirmPublish"
					/>
					<Button
						v-else-if="status === 'Failed' && canWrite"
						variant="solid"
						label="Retry"
						icon-left="lucide-rotate-ccw"
						:loading="retryCall.loading"
						@click="retry"
					/>
					<Button
						v-else-if="status === 'Published' && wikiUrl"
						variant="solid"
						label="Open wiki"
						icon-right="lucide-arrow-up-right"
						:link="wikiUrl"
					/>
					<Dropdown v-if="imp.doc" :options="menu" placement="right">
						<Button
							variant="ghost"
							icon="lucide-more-horizontal"
							label="More actions"
						/>
					</Dropdown>
				</div>
			</template>
		</AppPageHeader>

		<Tabs
			v-model="activeTab"
			class="[&>[data-state=active]]:min-h-0 [&>[data-state=active]]:flex-1"
			:tabs="tabs"
		>
			<template #tab-panel="{ tab }">
				<ReviewWorkspace
					v-if="tab.key === 'wiki'"
					ref="wikiTab"
					:import-name="name"
					:imp="imp.doc"
					:review="review"
					@changed="onReviewChanged"
					@retry="retry"
					@show-raw="showRaw = true"
				/>
				<OverviewTab
					v-else
					:import-name="name"
					:status="status"
					:open-spots="review.data?.summary.open ?? null"
					@show-raw="showRaw = true"
					@retry="retry"
					@open-page="openPage"
				/>
			</template>
		</Tabs>
		<RawLogDialog v-model:open="showRaw" :import-name="name" :error="imp.doc?.error" />
	</div>
</template>
